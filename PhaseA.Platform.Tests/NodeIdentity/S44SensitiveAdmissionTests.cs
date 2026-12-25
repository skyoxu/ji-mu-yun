using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Runs;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD20: admit an ordinary owned queue callback only under current fixture authority.
public sealed class S44SensitiveAdmissionTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OrdinaryAdmissionRequiresCurrentAccountAndProjection()
    {
        const string projectId = "s44-current-admission";
        var rows = new List<object>();
        foreach (var scenario in new[] { "inactive", "expired", "revoked", "derived-home", "derived-revision" })
        {
            var fixture = await S206QueueFixture.CreateAsync(projectId);
            using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
            var project = await fixture.Store.GetProjectSnapshotAsync(projectId)
                ?? throw new InvalidOperationException("Owned queue fixture is missing.");
            var workspace = Path.GetDirectoryName(Path.GetDirectoryName(project.WorkspaceRootPath))!;
            var database = Path.Combine(Path.GetDirectoryName(workspace)!, "metadata.sqlite3");
            Assert.True(File.Exists(database), "Owned queue fixture database is missing.");
            var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
            await using var observer = new SqliteConnection(connection);
            await observer.OpenAsync();
            var queue = new HeavyRunnerQueueService(null, 1, fixture.Store);
            var checks = 0;
            var effects = 0;
            Task<int> Admit(string id) => queue.ExecuteAuthorizedAsync(id, fixture.AccountId, projectId,
                "fixture-work", fixture.Context, (_, _) =>
                {
                    checks++;
                    return Task.FromResult(true);
                }, _ => Task.FromResult(++effects));

            var admitted = await Admit("current-control");
            var controlChecks = checks;
            var controlEffects = effects;
            await using var state = observer.CreateCommand();
            state.CommandText = """
                SELECT a.home_node_id = p.home_node_id, a.authority_revision = p.authority_revision
                FROM accounts a JOIN account_node_projections p ON a.id=p.account_id
                WHERE a.id=$id;
                """;
            state.Parameters.AddWithValue("$id", fixture.AccountId);
            var before = await ReadLocalView();
            Assert.Equal((true, true), before);

            if (scenario is "inactive" or "revoked")
            {
                using var central = S206TestSupport.EnterCurrentContext(fixture.ControlContext);
                if (scenario == "inactive")
                    Assert.True(await fixture.Store.SetUserDisabledAsync(fixture.AccountId, true));
                else
                    Assert.NotNull(await fixture.Store.RotateUserTokenAsync(fixture.AccountId));
            }
            else
            {
                await using var perturbation = observer.CreateCommand();
                perturbation.CommandText = scenario switch
                {
                    "expired" => "UPDATE accounts SET valid_until_utc=$past WHERE id=$id",
                    "derived-home" => "UPDATE account_node_projections SET home_node_id='another-fixture-home' WHERE account_id=$id",
                    "derived-revision" => "UPDATE account_node_projections SET authority_revision=authority_revision+1 WHERE account_id=$id",
                    _ => throw new InvalidOperationException("Unrecognized local fixture case."),
                };
                perturbation.Parameters.AddWithValue("$id", fixture.AccountId);
                if (scenario == "expired")
                    perturbation.Parameters.AddWithValue("$past", DateTimeOffset.UtcNow.AddHours(-1).ToString("O"));
                Assert.Equal(1, await perturbation.ExecuteNonQueryAsync());
            }

            var observed = await ReadLocalView();
            var verifierAdmitsPriorCredential =
                await fixture.Store.ResolveAccountByTokenHashAsync(fixture.Context.CredentialId) is not null;
            var denied = false;
            try
            {
                await Admit("followup");
            }
            catch (UnauthorizedAccessException)
            {
                denied = true;
            }
            using var controlScope = S206TestSupport.EnterCurrentContext(fixture.ControlContext);
            var readback = queue.GetReadback(fixture.ControlContext.AccountId, includeAll: true);
            rows.Add(new
            {
                scenario,
                admitted,
                controlChecks,
                controlEffects,
                verifierAdmitsPriorCredential,
                homeMatches = observed.Home,
                revisionMatches = observed.Revision,
                denied,
                additionalChecks = checks - controlChecks,
                additionalEffects = effects - controlEffects,
                queueEmpty = !readback.Running && readback.QueuedCount == 0,
            });

            async Task<(bool Home, bool Revision)> ReadLocalView()
            {
                await using var reader = await state.ExecuteReaderAsync();
                Assert.True(await reader.ReadAsync());
                return (reader.GetBoolean(0), reader.GetBoolean(1));
            }
        }
        output.WriteLine("S206_S44_SENSITIVE_ADMISSION:" + JsonSerializer.Serialize(rows));
    }
}
