using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD25: measure the ordinary local publication writer against current fixture status.
public sealed class S44NoticePublicationTests(ITestOutputHelper output)
{
    [Fact]
    public async Task CentralPublicationUsesCurrentAccountValidity()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s44-notice-current-");
        var workspaces = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var db = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaces,
            ["PHASEA_METADATA_DB_PATH"] = db,
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = db, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var administrator = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        using var current = S206TestSupport.EnterCurrentContext(administrator);
        var publisher = store.CreateNoticePublisher();
        var now = DateTimeOffset.UtcNow;
        var notice = new NodeNoticePublication("ordinary-maintenance", 1, "Maintenance window confirmed.", "all", null,
            now.AddMinutes(-1), now.AddMinutes(20), true, 1, "maintenance-schedule");

        await using var observer = new SqliteConnection(connection);
        await observer.OpenAsync();
        await using (var install = observer.CreateCommand())
        {
            install.CommandText = """
                CREATE TABLE fixture_notice_writes(kind TEXT NOT NULL);
                CREATE TRIGGER fixture_observe_new_notice AFTER INSERT ON notice_facts
                BEGIN INSERT INTO fixture_notice_writes(kind) VALUES ('notice'); END;
                CREATE TRIGGER fixture_observe_notice_update AFTER UPDATE ON notice_facts
                BEGIN INSERT INTO fixture_notice_writes(kind) VALUES ('revision'); END;
                """;
            await install.ExecuteNonQueryAsync();
        }

        var expiration = DateTimeOffset.UtcNow.AddSeconds(8);
        await using (var validity = observer.CreateCommand())
        {
            // Set the fixture's normal validity window before either publication attempt.
            validity.CommandText = "UPDATE accounts SET valid_until_utc = $expiry WHERE id = $id";
            validity.Parameters.AddWithValue("$expiry", expiration.ToString("O"));
            validity.Parameters.AddWithValue("$id", administrator.AccountId);
            Assert.Equal(1, await validity.ExecuteNonQueryAsync());
        }
        var activePublished = await publisher.PublishAsync(notice);
        var positiveWrites = await CountWrites();
        var projectionBefore = await ReadProjection();
        using var budget = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        while (DateTimeOffset.UtcNow <= expiration)
            await Task.Delay(TimeSpan.FromMilliseconds(100), budget.Token);
        var projectionAfter = await ReadProjection();
        var currentVerifierDeclined = await store.ResolveAccountByTokenHashAsync(options.AdminTokenHash) is null;

        var expiredPublicationAdmitted = false;
        var expiredPublicationDenied = false;
        try
        {
            expiredPublicationAdmitted = await publisher.PublishAsync(notice with
            {
                Revision = 2, ChangeRevision = 2, Body = "Updated maintenance window.", ChangeRef = "maintenance-update",
            });
        }
        catch (UnauthorizedAccessException)
        {
            expiredPublicationDenied = true;
        }

        output.WriteLine("S206_S44_NOTICE_CURRENT:" + JsonSerializer.Serialize(new
        {
            activePublished,
            positiveWrites,
            descriptiveProjectionStillEnabled = projectionBefore > 0 && projectionAfter == projectionBefore,
            currentVerifierDeclined,
            expiredPublicationAdmitted,
            expiredPublicationDenied,
            extraWrites = await CountWrites() - positiveWrites,
        }));

        async Task<long> CountWrites()
        {
            await using var command = observer.CreateCommand();
            command.CommandText = "SELECT count(*) FROM fixture_notice_writes";
            return (long)(await command.ExecuteScalarAsync())!;
        }

        async Task<long> ReadProjection()
        {
            await using var command = observer.CreateCommand();
            command.CommandText = "SELECT authority_revision FROM account_node_projections WHERE account_id=$id AND is_enabled=1";
            command.Parameters.AddWithValue("$id", administrator.AccountId);
            return await command.ExecuteScalarAsync() is long value ? value : 0;
        }
    }

    [Fact]
    public async Task OrdinaryNoticeSerializationExposesOnlyPublicFields()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s44-notice-read-");
        var workspaces = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaces,
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var administrator = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        var account = await store.CreateUserAccountAsync("ordinary-notice-recipient", 1);
        var recipient = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        var now = DateTimeOffset.UtcNow;
        const string body = "Maintenance <review window> & notes.";
        const string privateMarker = "Internal fixture annotation, not for publication.";
        var markerPath = Path.Combine(root, "internal-note.txt");
        await File.WriteAllTextAsync(markerPath, privateMarker);
        var notice = new NodeNoticePublication("notice-readback", 1, body, "account", recipient.AccountId,
            now.AddMinutes(-1), now.AddMinutes(10), true, 1, "ordinary-notice-schedule");
        using (S206TestSupport.EnterCurrentContext(administrator))
            Assert.True(await store.CreateNoticePublisher().PublishAsync(notice), "Fixture publication did not commit.");

        var databaseBeforeRead = await File.ReadAllBytesAsync(database);
        var reader = store.CreateNoticeReader();
        using var current = S206TestSupport.EnterCurrentContext(recipient);
        var detail = await reader.DetailAsync(notice.NoticeId);
        var rows = await reader.ListAsync();
        var unread = await reader.UnreadCountAsync();
        Assert.NotNull(detail);
        using var response = JsonDocument.Parse(JsonSerializer.Serialize(detail));
        var visible = response.RootElement;
        output.WriteLine("S206_S44_NOTICE_PUBLIC_FIELDS:" + JsonSerializer.Serialize(new
        {
            unchangedText = visible.GetProperty("Body").GetString() == body,
            fields = visible.EnumerateObject().Select(field => field.Name).Order(StringComparer.Ordinal),
            noPrivateFixtureAnnotation = !visible.GetRawText().Contains(privateMarker, StringComparison.Ordinal),
            noFixtureAccountToken = !visible.GetRawText().Contains(account.Token, StringComparison.Ordinal),
            consistentList = rows.SequenceEqual(new[] { detail }),
            unread,
            databaseUnchanged = databaseBeforeRead.SequenceEqual(await File.ReadAllBytesAsync(database)),
            workspaceUnchanged = !Directory.EnumerateFileSystemEntries(workspaces).Any(),
            privateMarkerUnchanged = await File.ReadAllTextAsync(markerPath) == privateMarker,
        }));
    }

    [Fact]
    public async Task DescriptiveSettingsDoNotChangeOrdinaryPublicationAuthority()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s44-notice-labels-");
        var workspaces = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspaces,
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var administrator = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        var account = await store.CreateUserAccountAsync("notice-label-recipient", 1);
        var ordinary = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        var now = DateTimeOffset.UtcNow;
        var original = new NodeNoticePublication("notice-label-control", 1, "Planned local maintenance.", "account",
            ordinary.AccountId, now.AddMinutes(-1), now.AddMinutes(10), true, 1, "maintenance-schedule");
        using (S206TestSupport.EnterCurrentContext(administrator))
            Assert.True(await store.CreateNoticePublisher().PublishAsync(original), "The authorized control could not publish.");
        var changed = original with
        {
            Revision = 2, ChangeRevision = 2, Body = "Maintenance time updated.", ChangeRef = "maintenance-update",
        };
        var producerOnly = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "production" } };
        var portLabel = producerOnly with { AppBindUrl = "http://127.0.0.1:18081" };
        var endpointLabel = producerOnly with { PublicBaseUrl = "https://local-notice.example.invalid/" };
        var rows = new List<object>();
        await using var observer = new SqliteConnection(connection);
        await observer.OpenAsync();
        var initial = await ReadNoticeFactsAndProjectionsAsync(observer);
        await Observe("browser-port", new PhaseAMetadataStore(connection, portLabel), administrator);
        await Observe("local-endpoint", new PhaseAMetadataStore(connection, endpointLabel), administrator);
        await Observe("ordinary-project-context", store, ordinary.ForRunner("fixture-project", "ordinary-project"));
        await Observe("control-reference-label", store, ordinary with { PrincipalId = "fixture-notice-control-reference" });

        var reader = store.CreateNoticeReader();
        using var current = S206TestSupport.EnterCurrentContext(ordinary);
        var visible = await reader.DetailAsync(original.NoticeId);
        output.WriteLine("S206_S44_NOTICE_LABELS:" + JsonSerializer.Serialize(new
        {
            rows,
            retainedAuthorizedRevision = visible?.Revision == 1 && visible.Body == original.Body,
        }));

        async Task Observe(string label, PhaseAMetadataStore owner, RequestContext actor)
        {
            var denied = false;
            using (S206TestSupport.EnterCurrentContext(actor))
            {
                try
                {
                    await owner.CreateNoticePublisher().PublishAsync(changed);
                }
                catch (UnauthorizedAccessException)
                {
                    denied = true;
                }
            }
            rows.Add(new { label, denied, factsAndProjectionUnchanged = await ReadNoticeFactsAndProjectionsAsync(observer) == initial });
        }
    }

    [Fact]
    public async Task PublicationDeclinesUnavailableLocalAuthorityWithoutChangingNotice()
    {
        var observations = new List<object>();
        foreach (var scenario in new[] { "inactive", "revoked", "expired", "stale-local-revision", "other-local-node", "production-only", "no-request-context" })
        {
            var root = S206TestSupport.CreateOwnedFixtureRoot("s44-notice-state-");
            var workspaces = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
            var database = Path.Combine(root, "metadata.sqlite3");
            var options = S206TestSupport.OwnedNodeOptions(new()
            {
                ["HOSTED_WORKSPACE_ROOT"] = workspaces,
                ["PHASEA_METADATA_DB_PATH"] = database,
            });
            var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
            await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
            var store = new PhaseAMetadataStore(connection, options);
            var administrator = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
            var now = DateTimeOffset.UtcNow;
            var original = new NodeNoticePublication("notice-authority-state", 1, "Maintenance schedule.", "all", null,
                now.AddMinutes(-1), now.AddMinutes(10), true, 1, "maintenance-initial");
            await using var observer = new SqliteConnection(connection);
            await observer.OpenAsync();
            await using (var instrumentation = observer.CreateCommand())
            {
                instrumentation.CommandText = """
                    CREATE TABLE fixture_publication_writes(target TEXT NOT NULL);
                    CREATE TRIGGER fixture_fact_insert AFTER INSERT ON notice_facts
                    BEGIN INSERT INTO fixture_publication_writes(target) VALUES ('facts'); END;
                    CREATE TRIGGER fixture_fact_update AFTER UPDATE ON notice_facts
                    BEGIN INSERT INTO fixture_publication_writes(target) VALUES ('facts'); END;
                    CREATE TRIGGER fixture_projection_insert AFTER INSERT ON node_notice_projections
                    BEGIN INSERT INTO fixture_publication_writes(target) VALUES ('projection'); END;
                    CREATE TRIGGER fixture_projection_update AFTER UPDATE ON node_notice_projections
                    BEGIN INSERT INTO fixture_publication_writes(target) VALUES ('projection'); END;
                    """;
                await instrumentation.ExecuteNonQueryAsync();
            }
            using (S206TestSupport.EnterCurrentContext(administrator))
                Assert.True(await store.CreateNoticePublisher().PublishAsync(original), "The current fixture control could not publish.");
            await using var count = observer.CreateCommand();
            count.CommandText = "SELECT count(*) FROM fixture_publication_writes";
            var positiveWrites = (long)(await count.ExecuteScalarAsync())!;
            var initial = await ReadNoticeFactsAndProjectionsAsync(observer);
            // Only synthesize ordinary lifecycle state inside this isolated test database.
            switch (scenario)
            {
                case "inactive":
                case "expired":
                    await using (var change = observer.CreateCommand())
                    {
                        change.CommandText = scenario == "inactive"
                            ? "UPDATE accounts SET is_disabled=1 WHERE id=$id"
                            : "UPDATE accounts SET valid_until_utc=$expiry WHERE id=$id";
                        change.Parameters.AddWithValue("$id", administrator.AccountId);
                        if (scenario == "expired")
                            change.Parameters.AddWithValue("$expiry", now.AddHours(-1).ToString("O"));
                        Assert.Equal(1, await change.ExecuteNonQueryAsync());
                    }
                    break;
                case "revoked":
                    await using (var revoke = observer.CreateCommand())
                    {
                        // Replace the temporary fixture's credential with another freshly generated value.
                        revoke.CommandText = "UPDATE accounts SET token_hash=$replacement WHERE id=$id";
                        revoke.Parameters.AddWithValue("$replacement", PhaseAAuth.HashTokenForStorage(Guid.NewGuid().ToString("N")));
                        revoke.Parameters.AddWithValue("$id", administrator.AccountId);
                        Assert.Equal(1, await revoke.ExecuteNonQueryAsync());
                    }
                    break;
                case "stale-local-revision":
                    await using (var delay = observer.CreateCommand())
                    {
                        // The account remains enabled. Only its disposable derived view has not caught up.
                        delay.CommandText = """
                            UPDATE account_node_projections
                            SET authority_revision = authority_revision - 1
                            WHERE account_id = $id AND authority_revision > 0 AND is_enabled = 1;
                            """;
                        delay.Parameters.AddWithValue("$id", administrator.AccountId);
                        Assert.Equal(1, await delay.ExecuteNonQueryAsync());
                    }
                    break;
                case "other-local-node":
                    store = new PhaseAMetadataStore(connection, options with { NodeId = "another-fixture-node" });
                    break;
                case "production-only":
                    store = new PhaseAMetadataStore(connection, options with
                    {
                        EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "production" },
                    });
                    break;
            }
            var verifierAdmitsOriginalAccount =
                await store.ResolveAccountByTokenHashAsync(options.AdminTokenHash) is not null;
            var candidate = original with
            {
                Revision = 2, ChangeRevision = 2, Body = "Maintenance schedule revision.", ChangeRef = "maintenance-revised",
            };
            var denied = false;
            using (scenario == "no-request-context" ? null : S206TestSupport.EnterCurrentContext(administrator))
            {
                try
                {
                    await store.CreateNoticePublisher().PublishAsync(candidate);
                }
                catch (UnauthorizedAccessException)
                {
                    denied = true;
                }
            }
            observations.Add(new
            {
                scenario,
                denied,
                verifierAdmitsOriginalAccount,
                controlWrites = positiveWrites,
                additionalWrites = (long)(await count.ExecuteScalarAsync())! - positiveWrites,
                factsAndProjectionUnchanged = await ReadNoticeFactsAndProjectionsAsync(observer) == initial,
            });
        }

        output.WriteLine("S206_S44_NOTICE_AUTHORITY_STATES:" + JsonSerializer.Serialize(observations));
    }

    private static async Task<string> ReadNoticeFactsAndProjectionsAsync(SqliteConnection observer)
    {
        await using var query = observer.CreateCommand();
        query.CommandText = """
            SELECT json_array(
                (SELECT json_group_array(json_array(notice_id, revision, body, audience_kind, audience_id,
                                                     valid_from_utc, valid_until_utc, is_active, change_revision, change_ref))
                   FROM (SELECT * FROM notice_facts ORDER BY notice_id)),
                (SELECT json_group_array(json_array(node_id, notice_id, source_revision, change_revision, change_ref, is_visible))
                   FROM (SELECT * FROM node_notice_projections ORDER BY node_id, notice_id)));
            """;
        return (string)(await query.ExecuteScalarAsync())!;
    }
}
