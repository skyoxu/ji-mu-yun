using System.Globalization;
using System.Reflection;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD18: observe durable attachment state independently from native process recovery.
public sealed class S30RunnerAttachmentRecordTests(ITestOutputHelper output)
{
    private const string Project = "attachment-project";
    private const string Run = "attachment-run";
    private const long Fence = 7;
    private const string Attachment = "attachment-identity";
    private const string OtherRun = "independent-run";

    [Fact]
    public Task PersistsPreparationWithoutConfirmingAttachment() => ObserveAsync(async fixture =>
    {
        var prepared = await fixture.PrepareAsync();
        var persisted = await fixture.RecordsAsync();
        return prepared && persisted.SequenceEqual(new[] { "attachment-node|attachment-project|attachment-run|7|attachment-identity|0" })
            && !await fixture.HasConfirmationAsync();
    });

    [Fact]
    public Task ConfirmsOnlyMatchingPlatformAttachment() => ObserveAsync(async fixture =>
    {
        if (!await fixture.PrepareAsync()) return false;
        var before = await fixture.RecordsAsync();
        var rejected = !await fixture.ConfirmAsync(reported: false)
            && !await fixture.ConfirmAsync(fence: Fence - 1)
            && !await fixture.ConfirmAsync(attachment: "different-attachment")
            && !await fixture.ConfirmAsync(run: OtherRun);
        return rejected && before.SequenceEqual(await fixture.RecordsAsync())
            && !await fixture.HasConfirmationAsync() && await fixture.ConfirmAsync()
            && await fixture.HasConfirmationAsync();
    });

    [Fact]
    public Task RetainsConfirmedAttachmentAndExactBindingAfterReopen() => ObserveAsync(async fixture =>
    {
        if (!await fixture.PrepareAsync() || !await fixture.ConfirmAsync()) return false;
        return (await fixture.RecordsAsync()).SequenceEqual(new[] { "attachment-node|attachment-project|attachment-run|7|attachment-identity|1" })
            && await fixture.HasConfirmationAsync()
            && !await fixture.HasConfirmationAsync(run: OtherRun)
            && !await fixture.HasConfirmationAsync(fence: Fence + 1)
            && !await fixture.HasConfirmationAsync(attachment: "different-attachment");
    });

    [Fact]
    public Task RepeatsExactAttachmentTransitionsIdempotently() => ObserveAsync(async fixture =>
    {
        if (!await fixture.PrepareAsync()) return false;
        var prepared = await fixture.RecordsAsync();
        if (!await fixture.PrepareAsync() || !prepared.SequenceEqual(await fixture.RecordsAsync())
            || !await fixture.ConfirmAsync()) return false;
        var confirmed = await fixture.RecordsAsync();
        return await fixture.ConfirmAsync() && await fixture.PrepareAsync() && confirmed.Count == 1
            && confirmed.SequenceEqual(await fixture.RecordsAsync()) && await fixture.HasConfirmationAsync();
    });

    [Fact]
    public Task PreservesCommitmentsOnInvalidAttachmentInput() => ObserveAsync(async fixture =>
    {
        if (!await fixture.PrepareAsync()) return false;
        var previousCommitments = await fixture.CommitmentsAsync();
        var previousRecords = await fixture.RecordsAsync();
        var rejected = !await fixture.PrepareAsync(fence: Fence - 1)
            && !await fixture.PrepareAsync(attachment: "different-attachment")
            && !await fixture.PrepareAsync(run: OtherRun)
            && !await fixture.ConfirmAsync(reported: false);
        return rejected && previousCommitments.SequenceEqual(await fixture.CommitmentsAsync())
            && previousRecords.SequenceEqual(await fixture.RecordsAsync());
    });

    [Fact]
    public Task PreservesLegacyRowsWithoutInferredAttachment() => ObserveAsync(async fixture =>
    {
        // Recreate the prior schema for this disposable database only.
        await fixture.ExecuteAsync("DROP TABLE runner_native_attachments;");
        var original = await fixture.CommitmentsAsync();
        await SqliteMetadataSchema.InitializeAsync(fixture.ConnectionString);
        await SqliteMetadataSchema.InitializeAsync(fixture.ConnectionString);
        return await fixture.SchemaPresentAsync() && original.SequenceEqual(await fixture.CommitmentsAsync())
            && (await fixture.RecordsAsync()).Count == 0 && !await fixture.HasConfirmationAsync();
    });

    private async Task ObserveAsync(Func<Fixture, Task<bool>> check)
    {
        using var fixture = new Fixture();
        await fixture.InitializeAsync();
        var schema = await fixture.SchemaPresentAsync();
        var satisfied = schema && Fixture.ApiAvailable && await check(fixture);
        output.WriteLine("S206_S30_ATTACHMENT_RECORD:" + JsonSerializer.Serialize(new
        {
            schema, apiAvailable = Fixture.ApiAvailable, satisfied,
        }));
    }

    private sealed class Fixture : IDisposable
    {
        private static readonly Type[] RecordParameters = [typeof(string), typeof(string), typeof(long), typeof(string), typeof(CancellationToken)];
        private static readonly MethodInfo? Prepare = Find("TryPrepareOwnedRunnerAttachmentAsync", RecordParameters);
        private static readonly MethodInfo? Confirm = Find("TryConfirmOwnedRunnerAttachmentAsync",
            [typeof(string), typeof(string), typeof(long), typeof(string), typeof(bool), typeof(CancellationToken)]);
        private static readonly MethodInfo? HasConfirmation = Find("HasConfirmedOwnedRunnerAttachmentAsync", RecordParameters);
        private readonly DirectoryInfo _folder = Directory.CreateTempSubdirectory("s206-s30-attachment-");

        internal static bool ApiAvailable => Prepare is not null && Confirm is not null && HasConfirmation is not null;
        internal string ConnectionString => new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(_folder.FullName, "metadata.sqlite3"), Pooling = false,
        }.ToString();

        internal async Task InitializeAsync()
        {
            await SqliteMetadataSchema.InitializeAsync(ConnectionString);
            await ExecuteAsync("""
                INSERT INTO node_binding (singleton_key, node_id, binding_version, initialization_scope, scheduler_clean_shutdown)
                VALUES (1, 'attachment-node', 1, 'single_node_test', 0);
                INSERT INTO accounts (id, username, created_utc, home_node_id)
                VALUES ('attachment-account', 'attachment-fixture', '2026-12-05', 'attachment-node');
                INSERT INTO projects (id, account_id, name, game_name, game_type_source, template_rule_id, created_utc, node_id)
                VALUES ('attachment-project', 'attachment-account', 'Fixture', 'Fixture', 'manual', 'fixture', '2026-12-05', 'attachment-node'),
                       ('independent-project', 'attachment-account', 'Control', 'Control', 'manual', 'fixture', '2026-12-05', 'attachment-node');
                INSERT INTO runs (id, project_id, run_type, status, created_utc)
                VALUES ('attachment-run', 'attachment-project', 'fixture', 'running', '2026-12-05'),
                       ('independent-run', 'independent-project', 'fixture', 'running', '2026-12-05');
                INSERT INTO runner_locks (project_id, run_id, acquired_utc)
                VALUES ('attachment-project', 'attachment-run', '2026-12-05'),
                       ('independent-project', 'independent-run', '2026-12-05');
                INSERT INTO runner_leases (lease_id, account_id, project_id, fence)
                VALUES ('attachment-run', 'attachment-account', 'attachment-project', 7),
                       ('independent-run', 'attachment-account', 'independent-project', 9);
                """);
        }

        internal Task<bool> PrepareAsync(string run = Run, long fence = Fence, string attachment = Attachment) =>
            InvokeAsync(Prepare!, [Project, run, fence, attachment, CancellationToken.None]);

        internal Task<bool> ConfirmAsync(string run = Run, long fence = Fence, string attachment = Attachment, bool reported = true) =>
            InvokeAsync(Confirm!, [Project, run, fence, attachment, reported, CancellationToken.None]);

        internal Task<bool> HasConfirmationAsync(string run = Run, long fence = Fence, string attachment = Attachment) =>
            InvokeAsync(HasConfirmation!, [Project, run, fence, attachment, CancellationToken.None]);

        private Task<bool> InvokeAsync(MethodInfo method, object[] arguments)
        {
            var options = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(_folder.FullName, "workspaces"),
                ["PHASEA_NODE_ID"] = "attachment-node",
                ["PHASEA_NODE_SCOPE"] = "single_node_test",
                ["PHASEA_NODE_TOPOLOGY"] = "single_service",
                ["PHASEA_ENABLED_ROLES"] = "production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
                ["PHASEA_SERVICE_STATE"] = "test",
                ["PHASEA_METADATA_DB_PATH"] = Path.Combine(_folder.FullName, "metadata.sqlite3"),
            });
            var reopened = new PhaseAMetadataStore(ConnectionString, options);
            return Assert.IsAssignableFrom<Task<bool>>(method.Invoke(reopened, arguments));
        }

        private static MethodInfo? Find(string method, Type[] parameters) =>
            typeof(PhaseAMetadataStore).GetMethod(method, BindingFlags.Instance | BindingFlags.NonPublic, parameters);

        internal async Task<bool> SchemaPresentAsync() =>
            (await ReadAsync("SELECT name FROM sqlite_master WHERE type='table' AND name='runner_native_attachments';")).Count == 1;

        internal Task<List<string>> RecordsAsync() => ReadAsync("""
            SELECT node_id, project_id, run_id, fence, attachment_id, confirmed
            FROM runner_native_attachments ORDER BY run_id;
            """);

        internal Task<List<string>> CommitmentsAsync() => ReadAsync("""
            SELECT r.id, r.status, l.project_id, l.run_id, le.lease_id, le.fence
            FROM runs r JOIN runner_locks l ON r.id=l.run_id
            JOIN runner_leases le ON le.lease_id=r.id ORDER BY r.id;
            """);

        internal async Task ExecuteAsync(string sql)
        {
            await using var connection = new SqliteConnection(ConnectionString);
            await connection.OpenAsync();
            await using var command = connection.CreateCommand();
            command.CommandText = sql;
            await command.ExecuteNonQueryAsync();
        }

        private async Task<List<string>> ReadAsync(string sql)
        {
            await using var connection = new SqliteConnection(ConnectionString);
            await connection.OpenAsync();
            await using var command = connection.CreateCommand();
            command.CommandText = sql;
            await using var reader = await command.ExecuteReaderAsync();
            var records = new List<string>();
            while (await reader.ReadAsync())
            {
                records.Add(string.Join('|', Enumerable.Range(0, reader.FieldCount)
                    .Select(index => Convert.ToString(reader.GetValue(index), CultureInfo.InvariantCulture))));
            }
            return records;
        }

        public void Dispose()
        {
            foreach (var item in _folder.GetFiles()) item.Delete();
            _folder.Delete();
        }
    }
}
