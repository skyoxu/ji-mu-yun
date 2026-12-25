using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

public sealed class S57OrdinaryNoticeFreshnessTests(ITestOutputHelper output)
{
    [Fact]
    public async Task CurrentNoticeSurfacesAgree()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s57-current-");
        var fixture = await OpenFixtureAsync(root, "s57-local");
        var store = fixture.Store;
        var reader = store.CreateNoticeReader();
        var publisher = store.CreateNoticePublisher();
        var first = await CreateReaderAsync(store, "s57-first");
        var second = await CreateReaderAsync(store, "s57-second");
        var now = DateTimeOffset.UtcNow;
        var current = new NodeNoticePublication("current", 1, "Planned maintenance", "all", null,
            now.AddMinutes(-5), now.AddMinutes(30), true, 1, "current-1");
        var withdrawn = current with { NoticeId = "withdrawn", ChangeRef = "withdrawn-1" };
        var expired = current with
        {
            NoticeId = "expired", ChangeRef = "expired-1", ValidUntilUtc = now.AddMinutes(-1),
        };
        var revised = current with { Revision = 2, ChangeRevision = 2, ChangeRef = "current-2" };
        int beforeWithdrawal;
        int afterWithdrawal;
        using (S206TestSupport.EnterCurrentContext(fixture.Admin))
        {
            Assert.True(await publisher.PublishAsync(current));
            Assert.True(await publisher.PublishAsync(withdrawn));
            Assert.True(await publisher.PublishAsync(expired));
        }

        using (S206TestSupport.EnterCurrentContext(first))
        {
            Assert.True(await reader.MarkReadAsync("current", 1));
            Assert.Equal(2, (await reader.ListAsync()).Count);
            beforeWithdrawal = await reader.UnreadCountAsync();
            Assert.Equal(1, beforeWithdrawal);
            Assert.False((await reader.DetailAsync("withdrawn"))!.Read);
            Assert.Null(await reader.DetailAsync("expired"));
            Assert.False(await reader.MarkReadAsync("expired", 1));
        }
        using (S206TestSupport.EnterCurrentContext(second))
            Assert.True(await reader.MarkReadAsync("current", 1));

        await store.SetUserDisabledAsync(second.AccountId, true);
        using (S206TestSupport.EnterCurrentContext(second))
        {
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => reader.ListAsync());
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => reader.UnreadCountAsync());
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => reader.DetailAsync("current"));
            await Assert.ThrowsAsync<UnauthorizedAccessException>(() => reader.MarkReadAsync("current", 1));
        }
        using (S206TestSupport.EnterCurrentContext(fixture.Admin))
        {
            Assert.True(await publisher.PublishAsync(withdrawn with
            {
                Active = false, ChangeRevision = 2, ChangeRef = "withdrawn-2",
            }));
        }
        using (S206TestSupport.EnterCurrentContext(first))
        {
            Assert.Equal("current", Assert.Single(await reader.ListAsync()).NoticeId);
            Assert.Null(await reader.DetailAsync("withdrawn"));
            afterWithdrawal = await reader.UnreadCountAsync();
            Assert.Equal(0, afterWithdrawal);
            Assert.False(await reader.MarkReadAsync("withdrawn", 1));
        }
        using (S206TestSupport.EnterCurrentContext(fixture.Admin))
            Assert.True(await publisher.PublishAsync(revised));

        await store.SetUserDisabledAsync(second.AccountId, false);
        foreach (var context in new[] { first, second })
        {
            using var active = S206TestSupport.EnterCurrentContext(context);
            var listed = Assert.Single(await reader.ListAsync());
            Assert.Equal(("current", 2L, false), (listed.NoticeId, listed.Revision, listed.Read));
            Assert.Equal(listed, await reader.DetailAsync("current"));
            Assert.Equal(1, await reader.UnreadCountAsync());
            Assert.False(await reader.MarkReadAsync("current", 1));
            Assert.Null(await reader.DetailAsync("expired"));
            Assert.False(await reader.MarkReadAsync("expired", 1));
        }

        var before = await SnapshotAsync(fixture.Connection);
        using (S206TestSupport.EnterCurrentContext(first))
        {
            Assert.True(await reader.MarkReadAsync("current", 2));
            Assert.Equal(0, await reader.UnreadCountAsync());
            Assert.True((await reader.DetailAsync("current"))!.Read);
        }
        var after = await SnapshotAsync(fixture.Connection);
        using (S206TestSupport.EnterCurrentContext(first))
            Assert.True(await reader.MarkReadAsync("current", 2));
        var repeated = await SnapshotAsync(fixture.Connection);
        using (S206TestSupport.EnterCurrentContext(second))
        {
            Assert.Equal(1, await reader.UnreadCountAsync());
            Assert.False((await reader.DetailAsync("current"))!.Read);
        }

        output.WriteLine("S206_S57_FRESH_NOTICE:" + JsonSerializer.Serialize(new
        {
            account = first.AccountId, controlAccount = second.AccountId, beforeWithdrawal, afterWithdrawal,
            before, after, repeated,
        }));
    }

    [Fact]
    public async Task LocalProjectionKeepsCentralIdentityAndNodeAudience()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s57-audience-");
        var now = DateTimeOffset.UtcNow;
        var publication = new NodeNoticePublication("maintenance", 1, "Planned maintenance", "node", "s57-target",
            now.AddMinutes(-5), now.AddMinutes(30), true, 1, "maintenance-1");
        var nodes = new[] { "s57-target", "s57-control" };
        var states = new Dictionary<string, JsonElement>();
        // Each local single-node fixture consumes the same legitimate publication input independently.
        foreach (var node in nodes)
        {
            var fixture = await OpenFixtureAsync(root, node);
            using (S206TestSupport.EnterCurrentContext(fixture.Admin))
                Assert.True(await fixture.Store.CreateNoticePublisher().PublishAsync(publication));
            var context = await CreateReaderAsync(fixture.Store, "s57-reader");
            using (S206TestSupport.EnterCurrentContext(context))
            {
                var notices = await fixture.Store.CreateNoticeReader().ListAsync();
                if (node == publication.AudienceId)
                    Assert.Equal((publication.NoticeId, publication.Revision), (Assert.Single(notices).NoticeId, notices[0].Revision));
                else
                    Assert.Empty(notices);
            }
            states.Add(node, await SnapshotAsync(fixture.Connection));
        }
        output.WriteLine("S206_S57_LOCAL_AUDIENCE:" + JsonSerializer.Serialize(states));
    }

    private static async Task<RequestContext> CreateReaderAsync(PhaseAMetadataStore store, string username)
    {
        var account = await store.CreateUserAccountAsync(username, 2);
        return await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
    }

    private static async Task<(PhaseAMetadataStore Store, RequestContext Admin, string Connection)> OpenFixtureAsync(
        string root, string node)
    {
        var directory = Path.Combine(root, node);
        Directory.CreateDirectory(directory);
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["PHASEA_NODE_ID"] = node,
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(directory, "workspaces"),
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(directory, "metadata.sqlite3"), Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        return (store, await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash), connection);
    }

    private static async Task<JsonElement> SnapshotAsync(string connectionString)
    {
        await using var connection = new SqliteConnection(connectionString);
        await connection.OpenAsync();
        var queries = new Dictionary<string, string>
        {
            ["facts"] = "SELECT * FROM notice_facts ORDER BY notice_id;",
            ["projections"] = "SELECT * FROM node_notice_projections ORDER BY node_id, notice_id;",
            ["reads"] = "SELECT account_id, notice_id, revision, is_read FROM notice_read_state ORDER BY account_id, notice_id, revision;",
        };
        var snapshot = new Dictionary<string, List<object?[]>>();
        foreach (var (name, query) in queries)
        {
            await using var command = connection.CreateCommand();
            command.CommandText = query;
            await using var reader = await command.ExecuteReaderAsync();
            var rows = new List<object?[]>();
            while (await reader.ReadAsync())
                rows.Add(Enumerable.Range(0, reader.FieldCount).Select(index => reader.IsDBNull(index) ? null : reader.GetValue(index)).ToArray());
            snapshot.Add(name, rows);
        }
        return JsonSerializer.SerializeToElement(snapshot);
    }
}
