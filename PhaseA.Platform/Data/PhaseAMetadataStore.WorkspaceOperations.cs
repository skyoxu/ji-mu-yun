using Microsoft.Data.Sqlite;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;

namespace PhaseA.Platform.Data;

// ADR-0061 AD18/19. Only the durable workspace handler registers these in-process
// operations. A run type, a missing Job, or a missing lock alone is never proof.
public sealed partial class PhaseAMetadataStore
{
    private static async Task RegisterLocalOperationAsync(SqliteConnection connection,
        SqliteTransaction transaction, string runId, string operation, string node, CancellationToken token)
    {
        if (operation is not ("workspace-snapshot" or "workspace-restore" or "workspace-acl-repair"))
            throw new InvalidOperationException("Unknown workspace operation.");
        await using var cmd = connection.CreateCommand();
        cmd.Transaction = transaction;
        cmd.CommandText = """
            INSERT INTO local_workspace_operations
                (run_id, project_id, workspace_id, account_id, node_id, run_type, created_utc, generation_root)
            SELECT r.id, p.id, w.id, p.account_id, p.node_id, r.run_type, r.created_utc, w.root_path
            FROM runs r JOIN projects p ON p.id = r.project_id
            JOIN workspaces w ON w.id = r.workspace_id AND w.project_id = p.id
            JOIN accounts a ON a.id = p.account_id AND a.home_node_id = p.node_id
            JOIN node_binding b ON b.singleton_key = 1 AND b.node_id = p.node_id
            WHERE r.id = $run AND r.status = 'queued' AND p.node_id = $node
              AND instr(r.run_type, $operation || ':') = 1;
            """;
        cmd.Parameters.AddWithValue("$run", runId);
        cmd.Parameters.AddWithValue("$operation", operation);
        cmd.Parameters.AddWithValue("$node", node);
        if (await cmd.ExecuteNonQueryAsync(token) != 1)
            throw new InvalidOperationException("Local workspace operation registration failed.");
    }

    internal async Task<bool> TryMarkRunStartedAsync(string runId, int? position, string operation,
        CancellationToken token)
    {
        await using var connection = await OpenConnectionAsync(token);
        await using var tx = connection.BeginTransaction(deferred: false);
        await using var cmd = connection.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = """
            UPDATE runs SET status = 'running', started_utc = $now, queue_position_at_start = $position
            WHERE id = $run AND status = 'queued';
            """;
        cmd.Parameters.AddWithValue("$run", runId);
        cmd.Parameters.AddWithValue("$now", DateTimeOffset.UtcNow.ToString("O"));
        cmd.Parameters.AddWithValue("$position", (object?)position ?? DBNull.Value);
        if (await cmd.ExecuteNonQueryAsync(token) != 1) return false;
        cmd.CommandText = """
            UPDATE local_workspace_operations SET started_utc = $now
            WHERE run_id = $run AND started_utc IS NULL AND node_id = $node
              AND instr(run_type, $operation || ':') = 1
              AND EXISTS (SELECT 1 FROM runs r WHERE r.id = $run
                AND r.project_id = local_workspace_operations.project_id
                AND r.workspace_id = local_workspace_operations.workspace_id
                AND r.run_type = local_workspace_operations.run_type
                AND r.created_utc = local_workspace_operations.created_utc);
            """;
        cmd.Parameters.AddWithValue("$node", _options.NodeId!);
        cmd.Parameters.AddWithValue("$operation", operation);
        if (await cmd.ExecuteNonQueryAsync(token) != 1)
            throw new InvalidOperationException("Local workspace operation start was not registered.");
        await tx.CommitAsync(token);
        return true;
    }

    // Before resolving maintenance authority, establish that this is not an
    // unresolved native set. The write transaction rechecks every row.
    internal async Task<bool> HasOnlyLocalRunningOperationsAsync(CancellationToken token)
    {
        if (!UsesOwnedRunnerAttachmentStore) return false;
        var settings = new SqliteConnectionStringBuilder(_connectionString)
            { Mode = SqliteOpenMode.ReadOnly, Pooling = false };
        await using var connection = new SqliteConnection(settings.ToString());
        await connection.OpenAsync(token);
        await using var cmd = connection.CreateCommand();
        cmd.CommandText = """
            SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN
                ('local_workspace_operations','runner_native_attachments','runner_retired_native_attachments',
                 'runner_locks','runner_leases');
            """;
        if (await cmd.ExecuteScalarAsync(token) is not 5L) return false;
        cmd.CommandText = """
            SELECT NOT EXISTS (SELECT 1 FROM runner_locks)
              AND NOT EXISTS (SELECT 1 FROM runner_native_attachments)
              AND EXISTS (SELECT 1 FROM runs WHERE status='running')
              AND NOT EXISTS (
                  SELECT 1 FROM runs r LEFT JOIN local_workspace_operations o ON r.id=o.run_id
                  WHERE r.status='running' AND (o.run_id IS NULL OR o.node_id<>$node OR
                    o.started_utc IS NULL OR o.started_utc IS NOT r.started_utc OR o.project_id<>r.project_id
                    OR o.workspace_id<>r.workspace_id OR o.run_type<>r.run_type
                    OR EXISTS (SELECT 1 FROM runner_leases WHERE lease_id=r.id)
                    OR EXISTS (SELECT 1 FROM runner_retired_native_attachments WHERE run_id=r.id)));
            """;
        cmd.Parameters.AddWithValue("$node", _options.NodeId!);
        return await cmd.ExecuteScalarAsync(token) is 1L;
    }

    // Startup owns the exclusive scheduler handle before entering this transaction.
    // Mixed or unknown running sets stay pending for native recovery.
    internal async Task<int> ReconcileLocalWorkspaceOperationsAsync(string failureMessage,
        bool requireRunning, CancellationToken token = default)
    {
        if (RequestContext.Current?.IsStartupMaintenance != true || SchedulerOwnedWork.HasProductionHost ||
            GetInterruptedRunRecoveryOwnerDenial() is not null)
            throw new UnauthorizedAccessException("startup_recovery_owner_required");
        if (!UsesOwnedRunnerAttachmentStore) return 0;

        await using var connection = await OpenConnectionAsync(token);
        await using var tx = connection.BeginTransaction(deferred: false);
        await using var cmd = connection.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = """
            SELECT EXISTS (SELECT 1 FROM sqlite_master WHERE type='table' AND name='local_workspace_operations')
              AND NOT EXISTS (SELECT 1 FROM runner_locks)
              AND NOT EXISTS (SELECT 1 FROM runner_native_attachments)
              AND EXISTS (SELECT 1 FROM node_binding WHERE singleton_key=1 AND node_id=$node
                  AND initialization_scope='single_node_test' AND binding_version=1 AND scheduler_clean_shutdown=0);
            """;
        cmd.Parameters.AddWithValue("$node", _options.NodeId!);
        if (await cmd.ExecuteScalarAsync(token) is not 1L) return 0;

        var pending = await ReadInterruptedRunsAsync(connection, tx, token);
        if (pending.Any(r => r.Status == "running") != requireRunning) return 0;
        var selected = new List<InterruptedRunSnapshot>();
        cmd.CommandText = """
            SELECT EXISTS (
              SELECT 1 FROM local_workspace_operations o JOIN runs r ON r.id=o.run_id
              JOIN projects p ON p.id=r.project_id AND p.node_id=o.node_id AND p.account_id=o.account_id
              JOIN workspaces w ON w.id=r.workspace_id AND w.project_id=p.id AND w.root_path=o.generation_root
              WHERE o.run_id=$run AND o.node_id=$node AND o.project_id=p.id AND o.workspace_id=w.id
                AND o.run_type=r.run_type AND o.created_utc=r.created_utc AND o.started_utc IS r.started_utc
                AND ((r.status='running' AND o.started_utc IS NOT NULL) OR
                     (r.status='queued' AND o.started_utc IS NULL))
                AND (r.run_type GLOB 'workspace-snapshot:*' OR r.run_type GLOB 'workspace-restore:*'
                     OR r.run_type GLOB 'workspace-acl-repair:*')
                AND NOT EXISTS (SELECT 1 FROM runner_leases WHERE lease_id=r.id)
                AND NOT EXISTS (SELECT 1 FROM runner_retired_native_attachments WHERE run_id=r.id));
            """;
        var id = cmd.Parameters.Add("$run", SqliteType.Text);
        foreach (var run in pending)
        {
            id.Value = run.RunId;
            if (await cmd.ExecuteScalarAsync(token) is not 1L)
            {
                if (run.Status == "running") return 0;
                continue;
            }
            if (RunCancellationService.HasCleanupHold(run.RunId) ||
                await ReadInterruptedRunRecoveryRecordsAsync(connection, tx, run.RunId, token,
                    verifiedLocalOperation: true) != InterruptedRunRecoveryEligible) return 0;
            selected.Add(run);
        }

        var finished = DateTimeOffset.UtcNow.ToString("O");
        foreach (var run in selected)
            if (RunCancellationService.HasCleanupHold(run.RunId) ||
                !await WriteInterruptedRunRecoveryAsync(connection, tx, run, finished, failureMessage,
                    requireExactLock: false, token)) return 0;
        if (selected.Any(run => RunCancellationService.HasCleanupHold(run.RunId))) return 0;
        await tx.CommitAsync(token);
        return selected.Count;
    }
}
