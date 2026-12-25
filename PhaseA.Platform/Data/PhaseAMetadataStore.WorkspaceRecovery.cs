using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Security;
using PhaseA.Platform.Workspaces;

namespace PhaseA.Platform.Data;

public sealed partial class PhaseAMetadataStore
{
    // ADR-0035/0061: a preflight snapshot cannot authorize work after another
    // request has activated a generation. Check it while owning the run lock.
    public async Task<bool> IsCurrentWorkspaceGenerationAsync(ProjectSnapshot project, string runId,
        CancellationToken token = default)
    {
        await using var connection = await OpenConnectionAsync(token);
        using var command = connection.CreateCommand();
        command.CommandText = """
            SELECT COUNT(*) FROM workspaces w JOIN projects p ON p.id=w.project_id
            WHERE w.id=$workspace AND p.id=$project AND p.account_id=$account
              AND w.root_path=$root AND w.repo_path=$repo AND w.runtime_path=$runtime AND w.meta_path=$meta
              AND EXISTS (SELECT 1 FROM runner_locks WHERE project_id=$project AND run_id=$run);
            """;
        command.Parameters.AddWithValue("$workspace", project.WorkspaceId);
        command.Parameters.AddWithValue("$project", project.ProjectId);
        command.Parameters.AddWithValue("$account", project.AccountId);
        command.Parameters.AddWithValue("$root", project.WorkspaceRootPath);
        command.Parameters.AddWithValue("$repo", project.RepoPath);
        command.Parameters.AddWithValue("$runtime", project.RuntimePath);
        command.Parameters.AddWithValue("$meta", project.MetaPath);
        command.Parameters.AddWithValue("$run", runId);
        return Convert.ToInt64(await command.ExecuteScalarAsync(token)) == 1;
    }

    public async Task<string?> GetRunnerLockOwnerAsync(string projectId, CancellationToken token = default)
    {
        await using var connection = await OpenConnectionAsync(token);
        using var command = connection.CreateCommand();
        command.CommandText = "SELECT run_id FROM runner_locks WHERE project_id=$project LIMIT 1";
        command.Parameters.AddWithValue("$project", projectId);
        return await command.ExecuteScalarAsync(token) as string;
    }

    // ADR-0033/0061: publish the three active paths and activation receipt together.
    // Old generations and run history remain available; no live database repair.
    public async Task ActivateWorkspaceGenerationAsync(ProjectSnapshot project, string runId,
        string snapshotId, string attemptId, string generationRoot, string credentialHash, CancellationToken token = default)
    {
        if (!WorkspacePathPolicy.IsUnderRoot(WorkspaceGenerationPaths.StorageRoot(project), generationRoot))
            throw new UnauthorizedAccessException("Workspace generation escaped the project root.");
        await using var connection = await OpenConnectionAsync(token);
        using var transaction = connection.BeginTransaction();
        var now = DateTimeOffset.UtcNow.ToString("O");
        var actor = RequestContext.Current ?? throw new UnauthorizedAccessException("current_context_required");
        await DemandWorkspaceActivationAuthorityAsync(connection, transaction, actor, project.ProjectId,
            project.AccountId, credentialHash, now, token);
        using var command = connection.CreateCommand();
        command.Transaction = transaction;
        command.CommandText = """
            UPDATE workspaces SET root_path=$generation, repo_path=$repo, runtime_path=$runtime, meta_path=$meta
            WHERE id=$workspace AND project_id=$project
              AND root_path=$previousRoot AND repo_path=$previousRepo
              AND runtime_path=$previousRuntime AND meta_path=$previousMeta
              AND EXISTS (SELECT 1 FROM runner_locks WHERE project_id=$project AND run_id=$run)
              AND EXISTS (SELECT 1 FROM runs WHERE id=$run AND project_id=$project
                  AND workspace_id=$workspace AND status='running');
            """;
        command.Parameters.AddWithValue("$repo", Path.Combine(generationRoot, "repo"));
        command.Parameters.AddWithValue("$generation", generationRoot);
        command.Parameters.AddWithValue("$runtime", Path.Combine(generationRoot, "runtime"));
        command.Parameters.AddWithValue("$meta", Path.Combine(generationRoot, "meta"));
        command.Parameters.AddWithValue("$workspace", project.WorkspaceId);
        command.Parameters.AddWithValue("$project", project.ProjectId);
        command.Parameters.AddWithValue("$account", project.AccountId);
        command.Parameters.AddWithValue("$run", runId);
        command.Parameters.AddWithValue("$previousRoot", project.WorkspaceRootPath);
        command.Parameters.AddWithValue("$previousRepo", project.RepoPath);
        command.Parameters.AddWithValue("$previousRuntime", project.RuntimePath);
        command.Parameters.AddWithValue("$previousMeta", project.MetaPath);
        command.Parameters.AddWithValue("$now", now);
        if (await command.ExecuteNonQueryAsync(token) != 1)
            throw new InvalidOperationException("Workspace activation no longer owns the project.");
        command.CommandText = """
            INSERT INTO project_workspace_activations
              (run_id, account_id, project_id, snapshot_id, attempt_id, generation_root, activated_utc)
            VALUES ($run, $account, $project, $snapshot, $attempt, $generation, $now);
            UPDATE project_ui_states SET state_json='{}', updated_utc=$now
              WHERE project_id=$project AND account_id=$account;
            UPDATE project_iteration_sessions SET status='paused_for_review', updated_utc=$now
              WHERE id=(SELECT id FROM project_iteration_sessions WHERE project_id=$project
                AND account_id=$account ORDER BY created_utc DESC LIMIT 1);
            UPDATE runs SET status='succeeded', finished_utc=$now, exit_code=0,
              stdout_text='Project version restored and activated.', stderr_text='', evidence_json=$evidence
              WHERE id=$run AND project_id=$project AND workspace_id=$workspace AND status='running';
            """;
        command.Parameters.AddWithValue("$snapshot", snapshotId);
        command.Parameters.AddWithValue("$attempt", attemptId);
        command.Parameters.AddWithValue("$evidence", JsonSerializer.Serialize(new
        {
            snapshotId, attemptId, activated = true, revalidationRequired = true,
            producerRunId = runId, activatedUtc = now
        }));
        await command.ExecuteNonQueryAsync(token);
        await UpsertRunDurationMetricAsync(connection, transaction, runId, now, token);
        await PruneRunDurationMetricsAsync(connection, transaction, token);
        await ReleaseRunnerLockForRunAsync(connection, transaction, project.ProjectId, runId, token);
        token.ThrowIfCancellationRequested();
        DemandWorkspaceProductionRole();
        transaction.Commit();
    }

    // ADR-0061 AD17/19: hold the write reservation while re-reading the actor, current
    // project owner and local node. Earlier staging admission cannot authorize publication.
    private async Task DemandWorkspaceActivationAuthorityAsync(SqliteConnection connection, SqliteTransaction transaction,
        RequestContext actor, string projectId, string accountId, string credentialHash, string now, CancellationToken token)
    {
        _options.ValidateServiceIdentity();
        DemandWorkspaceProductionRole();
        if (actor.TicketProjectId is not null)
            throw new UnauthorizedAccessException("ticket_scope_mismatch");

        await using var command = connection.CreateCommand();
        command.Transaction = transaction;
        command.CommandText = """
            SELECT actor.is_admin
            FROM projects p
            JOIN accounts owner ON owner.id = p.account_id
            JOIN account_node_projections owner_projection ON owner_projection.account_id = owner.id
            JOIN accounts actor ON actor.id = $actor
            JOIN account_node_projections actor_projection ON actor_projection.account_id = actor.id
            JOIN node_binding binding ON binding.singleton_key = 1
            WHERE p.id = $project AND p.account_id = $account AND p.node_id = $node
              AND binding.node_id = $node AND binding.binding_version = 1
              AND binding.initialization_scope = 'single_node_test'
              AND owner.home_node_id = $node AND owner.is_disabled = 0
              AND owner.token_hash = $ownerCredential AND (owner.valid_until_utc IS NULL OR owner.valid_until_utc > $now)
              AND owner_projection.home_node_id = $node AND owner_projection.is_enabled = 1
              AND owner_projection.authority_revision = owner.authority_revision
              AND actor.home_node_id = $node AND actor.is_disabled = 0
              AND actor.token_hash = $actorCredential AND (actor.valid_until_utc IS NULL OR actor.valid_until_utc > $now)
              AND actor_projection.home_node_id = $node AND actor_projection.is_enabled = 1
              AND actor_projection.authority_revision = actor.authority_revision;
            """;
        command.Parameters.AddWithValue("$project", projectId);
        command.Parameters.AddWithValue("$account", accountId);
        command.Parameters.AddWithValue("$node", _options.NodeId!);
        command.Parameters.AddWithValue("$actor", actor.AccountId);
        command.Parameters.AddWithValue("$actorCredential", actor.CredentialId);
        command.Parameters.AddWithValue("$ownerCredential", credentialHash);
        command.Parameters.AddWithValue("$now", now);
        if (await command.ExecuteScalarAsync(token) is not long isAdmin)
            throw new UnauthorizedAccessException("current_node_authority_required");

        if (!actor.Roles.SetEquals(new[] { isAdmin == 1 ? PhaseAAuth.AdminRole : PhaseAAuth.UserRole }))
            throw new UnauthorizedAccessException("current_account_required");
        var maintenance = actor.IsStartupMaintenance && isAdmin == 1;
        if (actor.IsStartupMaintenance && !maintenance)
            throw new UnauthorizedAccessException("current_admin_required");
        if (actor.AccountId != accountId && !maintenance)
            throw new UnauthorizedAccessException("account_ownership_mismatch");
        DemandWorkspaceProductionRole();
    }

    private void DemandWorkspaceProductionRole()
    {
        if (!_options.ProductionRoleEnabled)
            throw new UnauthorizedAccessException("production_role_disabled");
        if (_options.NodeProductionStopping)
            throw new UnauthorizedAccessException("production_admission_closed");
    }

    public async Task<DateTimeOffset?> GetLastWorkspaceActivationUtcAsync(string accountId,
        string projectId, CancellationToken token = default)
    {
        await using var connection = await OpenConnectionAsync(token);
        using var command = connection.CreateCommand();
        command.CommandText = """
            SELECT activated_utc FROM project_workspace_activations
            WHERE project_id=$project AND account_id=$account ORDER BY activated_utc DESC LIMIT 1;
            """;
        command.Parameters.AddWithValue("$project", projectId);
        command.Parameters.AddWithValue("$account", accountId);
        var value = await command.ExecuteScalarAsync(token);
        return value is string text && DateTimeOffset.TryParse(text, out var parsed) ? parsed : null;
    }

    public async Task<bool> RequiresRestoreValidationAsync(string accountId, string projectId,
        CancellationToken token = default)
    {
        var activation = await GetLastWorkspaceActivationUtcAsync(accountId, projectId, token);
        if (activation is null) return false;
        var project = await GetProjectSnapshotAsync(projectId, token);
        if (project is null || project.AccountId != accountId) return true;
        var generationId = WorkspaceGenerationPaths.SourceGenerationId(project);
        var runs = await ListRunsForProjectAsync(projectId, token);
        foreach (var run in runs.Where(run => run.RunType == "prototype-7day-playable"))
        {
            if (!DateTimeOffset.TryParse(run.CreatedUtc, out var created) || created <= activation) continue;
            try
            {
                using var doc = JsonDocument.Parse(run.EvidenceJson ?? "{}");
                if (!doc.RootElement.TryGetProperty("validation_only", out var validation) || validation.ValueKind != JsonValueKind.True)
                    continue;
                if (doc.RootElement.TryGetProperty("skeleton_validation_only", out var skeleton) && skeleton.ValueKind == JsonValueKind.True)
                    continue;
                return run.Status != "succeeded" ||
                    !doc.RootElement.TryGetProperty("workspace_generation_id", out var generation) ||
                    generation.ValueKind != JsonValueKind.String || generation.GetString() != generationId;
            }
            catch (JsonException) { }
        }
        return true;
    }
}
