using Microsoft.AspNetCore.Routing;
using System.Collections;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD14/17/25: actual protected Program composition and disposable SQLite.
[Collection("PhaseA process HTTP")]
public sealed class NodeNoticeTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OrdinaryLocalNoticeScopeObservations()
    {
        const string projectId = "s84";
        var fixture = await S206QueueFixture.CreateAsync(projectId, administrator: true);
        using var current = S206TestSupport.EnterCurrentContext(fixture.Context);
        var publisher = fixture.Store.CreateNoticePublisher();
        var now = DateTimeOffset.UtcNow;
        var publication = new NodeNoticePublication("s84-local", 1, "Ordinary local notice",
            "account", fixture.AccountId, now.AddMinutes(-1), now.AddMinutes(5), true, 1, "local-s84-revision");
        var published = await publisher.PublishAsync(publication);
        var reader = fixture.Store.CreateNoticeReader();
        var before = await reader.DetailAsync(publication.NoticeId);
        var marked = await reader.MarkReadAsync(publication.NoticeId, publication.Revision);
        var after = await reader.DetailAsync(publication.NoticeId);
        output.WriteLine("S206_S84_LOCAL_NOTICE:" + JsonSerializer.Serialize(new
        {
            published, before, marked, after, listed = await reader.ListAsync(),
            publisher = publisher.GetType().FullName, reader = reader.GetType().FullName,
        }));
    }


    // ADR-0061 AD25: publish a local revision, then observe only its reader's read marker change.
    [Fact]
    public async Task OrdinaryLocalNoticeRevisionAndReadMarker()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s44-notice-");
        Directory.CreateDirectory(root);
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
        });
        var connectionString = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options);
        var store = new PhaseAMetadataStore(connectionString, options);
        var publisherContext = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        var readerAccount = await store.CreateUserAccountAsync("s44-recipient", 2);
        var otherAccount = await store.CreateUserAccountAsync("s44-other-reader", 2);
        var readerContext = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(readerAccount.Token));
        var otherContext = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(otherAccount.Token));
        var publisher = store.CreateNoticePublisher();
        var reader = store.CreateNoticeReader();
        var now = DateTimeOffset.UtcNow;
        var first = new NodeNoticePublication("s44-local", 1, "Planned maintenance", "account",
            readerContext.AccountId, now.AddMinutes(-1), now.AddMinutes(5), true, 1, "local-one");
        var second = first with { Revision = 2, ChangeRevision = 2, ChangeRef = "local-two", Body = "Maintenance <review window> & notes" };

        await using var db = new SqliteConnection(connectionString);
        await db.OpenAsync();
        await using (var seed = db.CreateCommand())
        {
            seed.CommandText = """
                INSERT INTO projects (id, account_id, name, game_name, game_type_source, template_rule_id, created_utc, node_id)
                VALUES ('s44-project', $reader, 'Example project', 'Example project', 'manual', 'fixture', $now, $node);
                INSERT INTO runs (id, project_id, run_type, status, created_utc, evidence_json)
                VALUES ('s44-run', 's44-project', 'fixture', 'completed', $now, '{"stage":"ordinary-fixture"}');
                INSERT INTO admin_account_audit_events (id, actor_account_id, action, target_account_id, metadata_json, created_utc)
                VALUES ('s44-audit', $publisher, 'fixture-seed', $reader, '{"kind":"independent-control"}', $now);
                """;
            seed.Parameters.AddWithValue("$reader", readerContext.AccountId);
            seed.Parameters.AddWithValue("$publisher", publisherContext.AccountId);
            seed.Parameters.AddWithValue("$node", options.NodeId!);
            seed.Parameters.AddWithValue("$now", now.ToString("O"));
            Assert.Equal(3, await seed.ExecuteNonQueryAsync());
        }

        async Task<List<object?[]>> ReadRowsAsync(string query)
        {
            await using var command = db.CreateCommand();
            command.CommandText = query;
            await using var rows = await command.ExecuteReaderAsync();
            var data = new List<object?[]>();
            while (await rows.ReadAsync())
                data.Add(Enumerable.Range(0, rows.FieldCount).Select(i => rows.IsDBNull(i) ? null : rows.GetValue(i)).ToArray());
            return data;
        }

        bool firstPublished, secondPublished;
        using (S206TestSupport.EnterCurrentContext(publisherContext))
            firstPublished = await publisher.PublishAsync(first);
        NodeNotice? original;
        using (S206TestSupport.EnterCurrentContext(readerContext))
            original = await reader.DetailAsync(first.NoticeId);
        using (S206TestSupport.EnterCurrentContext(publisherContext))
            secondPublished = await publisher.PublishAsync(second);

        const string projectQuery = "SELECT id,account_id,node_id FROM projects ORDER BY id;";
        const string authorityQuery = """
            SELECT id,home_node_id,is_disabled,is_admin,authority_revision FROM accounts ORDER BY id;
            """;
        var beforeNotice = await StateAsync(connectionString);
        var beforeProjects = await ReadRowsAsync(projectQuery);
        var beforeAuthority = await ReadRowsAsync(authorityQuery);
        var beforeEvidence = await ReadRowsAsync("SELECT * FROM runs ORDER BY id;");
        var beforeAudit = await ReadRowsAsync("SELECT * FROM admin_account_audit_events ORDER BY id;");
        var projection = await ReadRowsAsync("""
            SELECT f.notice_id, f.revision, f.change_revision, f.change_ref,
                   p.node_id, p.source_revision, p.change_revision, p.change_ref,
                   f.audience_id, p.is_visible, f.valid_until_utc
            FROM notice_facts f JOIN node_notice_projections p ON p.notice_id=f.notice_id;
            """);
        var schema = new Dictionary<string, string[]>();
        foreach (var table in new[] { "notice_facts", "node_notice_projections", "notice_read_state" })
        {
            await using var columns = db.CreateCommand();
            columns.CommandText = "SELECT name FROM pragma_table_info($table) ORDER BY name;";
            columns.Parameters.AddWithValue("$table", table);
            await using var rows = await columns.ExecuteReaderAsync();
            var names = new List<string>();
            while (await rows.ReadAsync())
                names.Add(rows.GetString(0));
            schema.Add(table, names.ToArray());
        }
        IReadOnlyList<NodeNotice> otherBefore, otherAfter, visible;
        using (S206TestSupport.EnterCurrentContext(otherContext))
            otherBefore = await reader.ListAsync();
        NodeNotice? unread, read;
        bool marked;
        using (S206TestSupport.EnterCurrentContext(readerContext))
        {
            unread = await reader.DetailAsync(second.NoticeId);
            visible = await reader.ListAsync();
            marked = await reader.MarkReadAsync(second.NoticeId, second.Revision);
            read = await reader.DetailAsync(second.NoticeId);
        }
        using (S206TestSupport.EnterCurrentContext(otherContext))
            otherAfter = await reader.ListAsync();

        var afterNotice = await StateAsync(connectionString);
        var afterProjects = await ReadRowsAsync(projectQuery);
        var afterAuthority = await ReadRowsAsync(authorityQuery);
        var afterEvidence = await ReadRowsAsync("SELECT * FROM runs ORDER BY id;");
        var afterAudit = await ReadRowsAsync("SELECT * FROM admin_account_audit_events ORDER BY id;");
        var authorityBefore = await ReadRowsAsync(authorityQuery);
        var localNotice = new NodeNoticePublication("s44-local-node", 1, "Local node advisory", "node",
            options.NodeId, now.AddMinutes(-1), now.AddMinutes(5), true, 1, "current-node-advisory");
        var otherNotice = localNotice with
        {
            NoticeId = "s44-other-node", AudienceId = "other-fixture-node", ChangeRef = "other-node-advisory",
        };
        bool localPublished, otherPublished;
        using (S206TestSupport.EnterCurrentContext(publisherContext))
        {
            localPublished = await publisher.PublishAsync(localNotice);
            otherPublished = await publisher.PublishAsync(otherNotice);
        }
        NodeNotice? matchingNode, differentNode;
        using (S206TestSupport.EnterCurrentContext(readerContext))
        {
            matchingNode = await reader.DetailAsync(localNotice.NoticeId);
            differentNode = await reader.DetailAsync(otherNotice.NoticeId);
        }
        var nodeProjections = await ReadRowsAsync("""
            SELECT f.notice_id, f.audience_id, f.revision, f.change_revision, f.change_ref,
                   p.node_id, p.source_revision, p.change_revision, p.change_ref, p.is_visible
            FROM notice_facts f JOIN node_notice_projections p ON p.notice_id=f.notice_id
            WHERE f.audience_kind='node' ORDER BY f.notice_id;
            """);
        var beforeReaderPublication = await StateAsync(connectionString);
        string? readerPublicationDenial = null;
        using (S206TestSupport.EnterCurrentContext(readerContext))
        {
            try
            {
                await publisher.PublishAsync(localNotice with
                {
                    NoticeId = "s44-reader-advisory", ChangeRef = "ordinary-reader-advisory",
                });
            }
            catch (UnauthorizedAccessException error)
            {
                readerPublicationDenial = error.Message;
            }
        }
        var afterReaderPublication = await StateAsync(connectionString);

        output.WriteLine("S206_S44_LOCAL_NOTICE:" + JsonSerializer.Serialize(new
        {
            firstPublished, secondPublished, original, unread, read, visible, marked,
            otherBefore, otherAfter, projection, schema,
            node = options.NodeId, recipient = readerContext.AccountId,
            expectedExpiry = second.ValidUntilUtc,
            readerMethods = reader.GetType().GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly)
                .Select(method => method.Name).Order(StringComparer.Ordinal).ToArray(),
            beforeNotice, afterNotice, beforeEvidence, afterEvidence, beforeAudit, afterAudit,
            beforeProjects, afterProjects, beforeAuthority, afterAuthority,
            nodeProjection = new
            {
                localPublished, otherPublished, matchingNode, differentNode, nodeProjections,
                readerPublicationDenial, beforeReaderPublication, afterReaderPublication,
                authorityBefore, authorityAfter = await ReadRowsAsync(authorityQuery),
            },
        }));
    }

    [Fact]
    public async Task LocalNoticeEligibilityObservations()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s57-notice-");
        Directory.CreateDirectory(root);
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
        });
        var connection = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(root, "metadata.sqlite3"),
            Pooling = false,
        }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var admin = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        async Task<RequestContext> CreateReaderAsync(string username)
        {
            var account = await store.CreateUserAccountAsync(username, 2);
            return await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        }

        var owner = await CreateReaderAsync("notice-owner");
        var peer = await CreateReaderAsync("notice-peer");
        var publisher = store.CreateNoticePublisher();
        var reader = store.CreateNoticeReader();
        var now = DateTimeOffset.UtcNow;
        NodeNoticePublication Notice(string id, string audience, string? target,
            DateTimeOffset? starts = null, DateTimeOffset? ends = null) =>
            new(id, 1, "Ordinary notice " + id, audience, target,
                starts ?? now.AddMinutes(-5), ends ?? now.AddMinutes(20), true, 1, id + "-1");
        var all = Notice("all", "all", null);
        var local = Notice("local", "node", options.NodeId);
        var own = Notice("own", "account", owner.AccountId);
        var peerOnly = Notice("peer", "account", peer.AccountId);
        var remote = Notice("different-node", "node", "other-fixture-node");
        var expired = Notice("expired", "all", null, now.AddMinutes(-10), now.AddMinutes(-1));
        var future = Notice("future", "all", null, now.AddMinutes(20), now.AddMinutes(40));
        var publications = new[] { all, local, own, peerOnly, remote, expired, future };
        var statuses = new List<bool>();
        using (S206TestSupport.EnterCurrentContext(admin))
            foreach (var notice in publications)
                statuses.Add(await publisher.PublishAsync(notice));

        var checks = new Dictionary<string, JsonElement>(StringComparer.Ordinal);
        async Task<T> ObserveQueryAsync<T>(string label, Func<Task<T>> query)
        {
            var before = await StateAsync(connection);
            try
            {
                return await query();
            }
            finally
            {
                var after = await StateAsync(connection);
                var comparison = before.EnumerateObject().ToDictionary(
                    item => item.Name,
                    item => item.Value.GetRawText() == after.GetProperty(item.Name).GetRawText());
                checks.Add(label, JsonSerializer.SerializeToElement(comparison));
            }
        }

        var published = await StateAsync(connection);
        IReadOnlyList<NodeNotice> initial, peerList;
        int initialCount;
        Dictionary<string, NodeNotice?> initialDetails = new(StringComparer.Ordinal);
        using (S206TestSupport.EnterCurrentContext(owner))
        {
            initial = await ObserveQueryAsync("list/owner-initial", () => reader.ListAsync());
            initialCount = await ObserveQueryAsync("count/owner-initial", () => reader.UnreadCountAsync());
            foreach (var notice in publications)
                initialDetails[notice.NoticeId] = await ObserveQueryAsync("detail/initial-" + notice.NoticeId,
                    () => reader.DetailAsync(notice.NoticeId));
        }
        NodeNotice? peerDetail, ownerOnlyToPeer;
        using (S206TestSupport.EnterCurrentContext(peer))
        {
            peerList = await ObserveQueryAsync("list/peer-initial", () => reader.ListAsync());
            peerDetail = await ObserveQueryAsync("detail/peer-own", () => reader.DetailAsync("peer"));
            ownerOnlyToPeer = await ObserveQueryAsync("detail/peer-other-account", () => reader.DetailAsync("own"));
        }
        var afterQuery = await StateAsync(connection);

        async Task<object> ObserveReadAsync(string label, RequestContext context,
            string noticeId, long revision, NodeNoticeReader? currentReader = null)
        {
            currentReader ??= reader;
            var before = (await StateAsync(connection)).GetProperty("notice_read_state");
            bool? marked = null;
            NodeNotice? detail = null;
            bool denied = false;
            using (S206TestSupport.EnterCurrentContext(context))
            {
                try
                {
                    detail = await ObserveQueryAsync("detail/" + label, () => currentReader.DetailAsync(noticeId));
                    marked = await currentReader.MarkReadAsync(noticeId, revision);
                }
                catch (UnauthorizedAccessException)
                {
                    denied = true;
                }
            }
            var after = (await StateAsync(connection)).GetProperty("notice_read_state");
            return new { label, marked, detail, denied, before, after };
        }

        var reads = new List<object>
        {
            await ObserveReadAsync("all", owner, "all", 1),
            await ObserveReadAsync("node", owner, "local", 1),
            await ObserveReadAsync("account", owner, "own", 1),
            await ObserveReadAsync("repeat", owner, "own", 1),
            await ObserveReadAsync("audience", owner, "peer", 1),
            await ObserveReadAsync("node-scope", owner, "different-node", 1),
            await ObserveReadAsync("expired", owner, "expired", 1),
            await ObserveReadAsync("future", owner, "future", 1),
            await ObserveReadAsync("unknown", owner, "unknown", 1),
        };

        int ownerAfterRead, peerAfterRead;
        using (S206TestSupport.EnterCurrentContext(owner))
            ownerAfterRead = await ObserveQueryAsync("count/owner-read", () => reader.UnreadCountAsync());
        using (S206TestSupport.EnterCurrentContext(peer))
            peerAfterRead = await ObserveQueryAsync("count/peer-unchanged", () => reader.UnreadCountAsync());

        await store.SetUserDisabledAsync(peer.AccountId, true);
        var disabledListRejected = false;
        var disabledCountRejected = false;
        using (S206TestSupport.EnterCurrentContext(peer))
        {
            try { await ObserveQueryAsync("list/disabled", () => reader.ListAsync()); }
            catch (UnauthorizedAccessException) { disabledListRejected = true; }
            try { await ObserveQueryAsync("count/disabled", () => reader.UnreadCountAsync()); }
            catch (UnauthorizedAccessException) { disabledCountRejected = true; }
        }
        reads.Add(await ObserveReadAsync("disabled", peer, "all", 1));
        await store.SetUserDisabledAsync(peer.AccountId, false);
        IReadOnlyList<NodeNotice> enabledAgain;
        using (S206TestSupport.EnterCurrentContext(peer))
            enabledAgain = await ObserveQueryAsync("list/peer-reenabled", () => reader.ListAsync());
        var afterEligibility = await StateAsync(connection);

        async Task<(bool List, bool Count)> ReadRejectionsAsync(string label, RequestContext context, NodeNoticeReader selectedReader)
        {
            using var current = S206TestSupport.EnterCurrentContext(context);
            bool list = false, count = false;
            try { await ObserveQueryAsync("list/" + label, () => selectedReader.ListAsync()); }
            catch (UnauthorizedAccessException) { list = true; }
            try { await ObserveQueryAsync("count/" + label, () => selectedReader.UnreadCountAsync()); }
            catch (UnauthorizedAccessException) { count = true; }
            return (list, count);
        }

        // Seed a pre-existing foreign-home account in this disposable store.
        // Its immutable home stays fixed while the real reader checks locality.
        var otherHomeCredential = PhaseAAuth.HashTokenForStorage(Guid.NewGuid().ToString("N"));
        await using (var database = new SqliteConnection(connection))
        {
            await database.OpenAsync();
            await using var command = database.CreateCommand();
            command.CommandText = """
                INSERT INTO accounts(id, username, token_hash, is_admin, created_utc, home_node_id)
                VALUES ('s57-other-home', 'notice-other-home', $credential, 0, $created, 'other-home-fixture-node');
                """;
            command.Parameters.AddWithValue("$credential", otherHomeCredential);
            command.Parameters.AddWithValue("$created", now.ToString("O"));
            if (await command.ExecuteNonQueryAsync() != 1)
                throw new InvalidOperationException("Disposable notice home fixture is unavailable.");
        }
        var otherHome = await S206TestSupport.FixtureContextAsync(store, otherHomeCredential);
        var wrongHome = await ReadRejectionsAsync("wrong-home", otherHome, reader);
        reads.Add(await ObserveReadAsync("wrong-home", otherHome, "all", 1));

        var otherOptions = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = Path.Combine(root, "workspaces"),
            ["PHASEA_NODE_ID"] = "other-fixture-node",
        });
        var otherReader = new PhaseAMetadataStore(connection, otherOptions).CreateNoticeReader();
        var wrongNode = await ReadRejectionsAsync("wrong-node", owner, otherReader);
        reads.Add(await ObserveReadAsync("local-owner", owner, "all", 1, otherReader));

        var revised = own with { Revision = 2, ChangeRevision = 2, ChangeRef = "own-2", Body = "Revised notice" };
        using (S206TestSupport.EnterCurrentContext(admin))
        {
            statuses.Add(await publisher.PublishAsync(revised));
            statuses.Add(await publisher.PublishAsync(all with { Active = false, ChangeRevision = 2, ChangeRef = "all-2" }));
        }
        reads.Add(await ObserveReadAsync("stale-revision", owner, "own", 1));
        reads.Add(await ObserveReadAsync("new-revision", owner, "own", 2));
        reads.Add(await ObserveReadAsync("withdrawn", owner, "all", 1));
        IReadOnlyList<NodeNotice> finalList;
        int finalCount;
        using (S206TestSupport.EnterCurrentContext(owner))
        {
            finalList = await ObserveQueryAsync("list/owner-current", () => reader.ListAsync());
            finalCount = await ObserveQueryAsync("count/owner-current", () => reader.UnreadCountAsync());
        }

        var boundary = DateTimeOffset.UtcNow.AddSeconds(3);
        using (S206TestSupport.EnterCurrentContext(admin))
            Assert.True(await publisher.PublishAsync(Notice("unread-window", "account", owner.AccountId, ends: boundary)));
        int inWindow, afterExpiry;
        DateTimeOffset beforeBoundary, afterBoundary;
        using (S206TestSupport.EnterCurrentContext(owner))
        {
            inWindow = await ObserveQueryAsync("count/before-expiry", () => reader.UnreadCountAsync());
            beforeBoundary = DateTimeOffset.UtcNow;
            // Wait for the product clock to pass the validity boundary without changing the machine clock.
            while (DateTimeOffset.UtcNow <= boundary)
            {
                var delay = boundary - DateTimeOffset.UtcNow;
                await Task.Delay(delay > TimeSpan.Zero ? delay + TimeSpan.FromMilliseconds(30) : TimeSpan.FromMilliseconds(30));
            }
            afterBoundary = DateTimeOffset.UtcNow;
            afterExpiry = await ObserveQueryAsync("count/after-expiry", () => reader.UnreadCountAsync());
        }

        var writerDenied = false;
        var beforeDeniedPublish = await StateAsync(connection);
        using (S206TestSupport.EnterCurrentContext(owner))
        {
            try { await publisher.PublishAsync(Notice("ordinary-reader-publish", "all", null)); }
            catch (UnauthorizedAccessException) { writerDenied = true; }
        }
        var capabilityViews = new List<object>();
        foreach (var (label, address) in new[] { ("default", (string?)null), ("configured", "http://127.0.0.1:18157") })
        {
            var settings = new Dictionary<string, string?>
            {
                ["HOSTED_WORKSPACE_ROOT"] = options.HostedWorkspaceRoot,
                ["PHASEA_NODE_ID"] = options.NodeId,
                ["PHASEA_ENABLED_ROLES"] = "production",
                ["PHASEA_ACCEPT_NEW_ACCOUNTS"] = "false",
            };
            if (address is not null)
                settings["APP_BIND_URL"] = address;
            var scopedOptions = S206TestSupport.OwnedNodeOptions(settings);
            var localStore = new PhaseAMetadataStore(connection, scopedOptions);
            var nodeReader = localStore.CreateNoticeReader();
            NodeProjectMetadata projectMetadata = localStore;
            var before = await StateAsync(connection);
            NodeNotice? observed;
            using (S206TestSupport.EnterCurrentContext(owner))
                observed = await nodeReader.DetailAsync("own");
            var after = await StateAsync(connection);
            var surfaces = new[] { ("production", (object)nodeReader), ("project", projectMetadata) };
            foreach (var (role, surface) in surfaces)
            {
                var methods = surface.GetType().GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly);
                bool HasOperation(string term) => methods.Any(method => method.Name.Contains(term, StringComparison.Ordinal));
                capabilityViews.Add(new
                {
                    label, role, service = surface.GetType().Name, bindingUrl = scopedOptions.AppBindUrl,
                    productionOnly = scopedOptions.ProductionRoleEnabled && !scopedOptions.EntryRoleEnabled,
                    canPublish = HasOperation("PublishNotice") || HasOperation("PublishAsync"),
                    canReplaceProjection = HasOperation("ReplaceProjection") || HasOperation("ReplaceNotice"),
                    exposesPublisher = methods.Any(method => method.ReturnType == typeof(CentralNoticePublisher)),
                    exposesStore = methods.Any(method => method.ReturnType == typeof(PhaseAMetadataStore)),
                    currentRevision = observed?.Revision,
                    stateUnchanged = before.GetRawText() == after.GetRawText(),
                });
            }
        }
        var final = await StateAsync(connection);
        output.WriteLine("S206_S57_LOCAL_NOTICE:" + JsonSerializer.Serialize(new
        {
            statuses, owner = owner.AccountId, peer = peer.AccountId, node = options.NodeId,
            initial, initialDetails, peerList, initialCount, published, afterQuery, reads,
            ownerAfterRead, peerAfterRead, peerDetail, ownerOnlyToPeer,
            disabledListRejected, disabledCountRejected, enabledAgain, afterEligibility,
            wrongHomeListRejected = wrongHome.List, wrongHomeCountRejected = wrongHome.Count,
            otherNodeListRejected = wrongNode.List, otherNodeCountRejected = wrongNode.Count,
            finalList, finalCount, writerDenied, beforeDeniedPublish, final, checks, capabilityViews,
            countWindow = new { boundary, beforeBoundary, afterBoundary, inWindow, afterExpiry },
        }));
    }


    [Fact]
    public async Task O_EDDBA9629B7A()
    {
        var rows=new List<object>();
        foreach(var mode in new[]{"valid-pair","no-context","forged-context","forged-admin","revoked",
            "foreign-home","missing-home","foreign-local","stale-projection"})
            rows.Add(await ObserveModeAsync(mode));
        output.WriteLine("S206_NOTICE_SCOPE:"+JsonSerializer.Serialize(new{rows,nativeWindowsEvidence=false,
            scope="same-host local notice contract; no remote/UI/Windows completion"}));
    }

    [Fact]
    public async Task O_38765C481069() => output.WriteLine("S206_NOTICE_INTEGRATION:"+JsonSerializer.Serialize(await ObserveAtomicAsync()));

    internal static async Task<object> ObserveAtomicAsync() =>
        await SchedulerTestProcess.ObserveAsync(ObserveAtomicAsyncBody, "single");

    [SchedulerCase]
    private static async Task<object> ObserveAtomicAsyncBody(string _mode)
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        await using var host=await NoticeHost.StartAsync(f);
        var publisher=host.Host.Services.GetRequiredService<CentralNoticePublisher>();
        var reader=host.Host.Services.GetRequiredService<NodeNoticeReader>();
        var old=new NodeNoticePublication("atomic",1,"old body","account",f.First.AccountId,
            DateTimeOffset.UtcNow.AddMinutes(-1),DateTimeOffset.UtcNow.AddMinutes(5),true,1,"change-1");
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))await publisher.PublishAsync(old);
        var before=await StateAsync(f.ConnectionString);
        // The conditional trigger fires only after the actual fact revision-2 write
        // and before the matching projection write in the real product transaction.
        await ExecuteFixtureSqlAsync(f.ConnectionString,"""
            CREATE TRIGGER fixture_notice_late_update BEFORE UPDATE ON node_notice_projections
            WHEN (SELECT revision FROM notice_facts WHERE notice_id=NEW.notice_id)=2
            BEGIN SELECT RAISE(ABORT,'fixture_notice_after_actual_fact'); END;
            """);
        var interrupted=false;
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
        {
            try{await publisher.PublishAsync(old with {Revision=2,Body="new body",ChangeRevision=2,ChangeRef="change-2"});}
            catch(SqliteException e) when(e.SqliteErrorCode==19 && e.Message.Contains("fixture_notice_after_actual_fact",StringComparison.Ordinal))
            {interrupted=true;}
        }
        var after=await StateAsync(f.ConnectionString);
        var independentlyReopened=new PhaseAMetadataStore(f.ConnectionString,f.Options).CreateNoticeReader();
        NodeNotice? reopened;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))reopened=await independentlyReopened.DetailAsync("atomic");
        await ExecuteFixtureSqlAsync(f.ConnectionString,"DROP TRIGGER fixture_notice_late_update;");
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
            await publisher.PublishAsync(old with {Revision=2,Body="new body",ChangeRevision=2,ChangeRef="change-2"});
        NodeNotice? retry;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))retry=await reader.DetailAsync("atomic");
        return new{interrupted,before,after,reopened,retry,
            final=await StateAsync(f.ConnectionString),nativeWindowsEvidence=false,scope="same-host"};
    }

    [Fact]
    public async Task O_AF6F5C359B10() => output.WriteLine("S206_NOTICE_INTEGRATION:"+JsonSerializer.Serialize(await ObserveMembershipAsync()));

    internal static async Task<object> ObserveMembershipAsync() =>
        await SchedulerTestProcess.ObserveAsync(ObserveMembershipAsyncBody, "single");

    [SchedulerCase]
    private static async Task<object> ObserveMembershipAsyncBody(string _mode)
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        await using var host=await NoticeHost.StartAsync(f);
        var publisher=host.Host.Services.GetRequiredService<CentralNoticePublisher>();
        var reader=host.Host.Services.GetRequiredService<NodeNoticeReader>();
        await f.Store.SetUserDisabledAsync(f.Second.AccountId,true);
        var from=DateTimeOffset.UtcNow.AddMinutes(-1);var until=DateTimeOffset.UtcNow.AddMinutes(5);
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
        {
            await publisher.PublishAsync(new("all-existing",1,"all body","all",null,from,until,true,1,"all-change"));
            await publisher.PublishAsync(new("node-existing",1,"node body","node",f.Options.NodeId,from,until,true,1,"node-change"));
            await publisher.PublishAsync(new("private-a",1,"private A","account",f.First.AccountId,from,until,true,1,"account-change"));
            await publisher.PublishAsync(new("expired",1,"expired body","all",null,from.AddMinutes(-5),from,true,1,"expired-change"));
        }
        var before=await StateAsync(f.ConnectionString);var disabledDenied=false;
        using(S206TestSupport.EnterCurrentContext(f.Second.Context))
            try{await reader.ListAsync();}catch(UnauthorizedAccessException){disabledDenied=true;}
        await f.Store.SetUserDisabledAsync(f.Second.AccountId,false);
        IReadOnlyList<NodeNotice> first,activated;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))first=await reader.ListAsync();
        using(S206TestSupport.EnterCurrentContext(f.Second.Context))activated=await reader.ListAsync();
        var after=await StateAsync(f.ConnectionString);
        await f.FaultAsync(f.Second,"foreign-home");var wrongHomeDenied=false;
        using(S206TestSupport.EnterCurrentContext(f.Second.Context))
            try{await reader.ListAsync();}catch(UnauthorizedAccessException){wrongHomeDenied=true;}
        return new{before,after,disabledDenied,wrongHomeDenied,
            first,activated,nativeWindowsEvidence=false,scope="same-host"};
    }

    [Fact]
    public async Task O_F1A2E019E2FE() => output.WriteLine("S206_NOTICE_INTEGRATION:"+JsonSerializer.Serialize(await ObserveExpiryAsync()));

    internal static async Task<object> ObserveExpiryAsync() =>
        await SchedulerTestProcess.ObserveAsync(ObserveExpiryAsyncBody, "single");

    [SchedulerCase]
    private static async Task<object> ObserveExpiryAsyncBody(string _mode)
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        await using var host=await NoticeHost.StartAsync(f);
        var publisher=host.Host.Services.GetRequiredService<CentralNoticePublisher>();
        var reader=host.Host.Services.GetRequiredService<NodeNoticeReader>();
        var expires=DateTimeOffset.UtcNow.AddSeconds(2);
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
        {
            await publisher.PublishAsync(new("expiring",1,"expiring body","all",null,expires.AddMinutes(-1),expires,true,1,"expiry-change"));
            await publisher.PublishAsync(new("still-valid",1,"valid body","all",null,expires.AddMinutes(-1),expires.AddMinutes(5),true,1,"valid-change"));
        }
        var before=await StateAsync(f.ConnectionString);
        using var current=S206TestSupport.EnterCurrentContext(f.First.Context);
        var initial=await reader.ListAsync();var initialDetail=await reader.DetailAsync("expiring");var initialCount=await reader.UnreadCountAsync();
        var wait=expires-DateTimeOffset.UtcNow+TimeSpan.FromMilliseconds(20);
        if(wait>TimeSpan.Zero)await Task.Delay(wait);
        var listed=await reader.ListAsync();var expiredDetail=await reader.DetailAsync("expiring");var count=await reader.UnreadCountAsync();
        var expiredRead=await reader.MarkReadAsync("expiring",1);var afterExpired=await StateAsync(f.ConnectionString);
        var validDetail=await reader.DetailAsync("still-valid");var validRead=await reader.MarkReadAsync("still-valid",1);
        return new{before,initial,initialDetail,initialCount,
            listed,expiredDetail,count,expiredRead,afterExpired,validDetail,validRead,expires,
            observedUtc=DateTimeOffset.UtcNow,nativeWindowsEvidence=false,scope="same-host with no projection refresh"};
    }

    private static async Task ExecuteFixtureSqlAsync(string connectionString,string sql)
    {
        await using var connection=new SqliteConnection(connectionString);await connection.OpenAsync();
        await using var command=connection.CreateCommand();command.CommandText=sql;await command.ExecuteNonQueryAsync();
    }

    [Fact]
    public async Task O_04DE2124065A() => await EmitEligibilityAsync();
    [Fact]
    public async Task O_A59C66EA9D03() => await EmitEligibilityAsync();
    [Fact]
    public async Task O_4820F52CA2AD() => await EmitEligibilityAsync();
    [Fact]
    public async Task O_980F4FF195AC() => await EmitEligibilityAsync();
    [Fact]
    public async Task O_BC2947090115()
    {
        var matrix=await ObserveEligibilityAsync();
        var membership=await ObserveMembershipAsync();var expiry=await ObserveExpiryAsync();var forgery=await ObserveForgeryAsync();
        output.WriteLine("S206_NOTICE_FIXTURE:"+JsonSerializer.Serialize(new{matrix,membership,expiry,forgery}));
    }
    [Fact]
    public async Task O_F3B019B69748() => await EmitEligibilityAsync();

    private async Task EmitEligibilityAsync() => output.WriteLine("S206_NOTICE_INTEGRATION:"+JsonSerializer.Serialize(await ObserveEligibilityAsync()));

    private static async Task<object> ObserveEligibilityAsync()
    {
        var matrix = await SchedulerTestProcess.ObserveAsync(ObserveEligibilityBody, "single");
        var result = JsonSerializer.Deserialize<Dictionary<string, JsonElement>>(matrix)!;
        var authority=new List<object>();
        foreach(var mode in new[]{"no-context","forged-context","forged-admin","revoked","foreign-home","missing-home","foreign-local","stale-projection"})
            authority.Add(await ObserveModeAsync(mode));
        result.Add("authority", JsonSerializer.SerializeToElement(authority));
        return result;
    }

    [SchedulerCase]
    private static async Task<object> ObserveEligibilityBody(string _mode)
    {
        // Every exact bound case independently invokes actual operations. Common
        // fixture construction does not substitute another case's result/receipt.
        await using var f=await S206AuthorityFixture.CreateAsync();
        await using var host=await NoticeHost.StartAsync(f);
        var publisher=host.Host.Services.GetRequiredService<CentralNoticePublisher>();
        var reader=host.Host.Services.GetRequiredService<NodeNoticeReader>();
        var from=DateTimeOffset.UtcNow.AddMinutes(-1);var until=DateTimeOffset.UtcNow.AddMinutes(5);
        var originals=new[]
        {
            new NodeNoticePublication("all",1,"all body","all",null,from,until,true,1,"all-ref"),
            new NodeNoticePublication("node",1,"node body","node",f.Options.NodeId,from,until,true,1,"node-ref"),
            new NodeNoticePublication("only-a",1,"private A","account",f.First.AccountId,from,until,true,1,"a-ref"),
            new NodeNoticePublication("only-b",1,"private B","account",f.Second.AccountId,from,until,true,1,"b-ref"),
            new NodeNoticePublication("other-node",1,"foreign body","node","other-node",from,until,true,1,"foreign-ref"),
            new NodeNoticePublication("future",1,"future body","all",null,until,until.AddMinutes(5),true,1,"future-ref"),
            new NodeNoticePublication("expired",1,"expired body","all",null,from.AddMinutes(-2),from,true,1,"expired-ref")
        };
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
            foreach(var notice in originals)await publisher.PublishAsync(notice);
        var baseline=await StateAsync(f.ConnectionString);
        var contentA=f.ContentHash(f.First);var contentB=f.ContentHash(f.Second);
        var accountObservations=new List<object>();
        foreach(var account in new[]{f.First,f.Second})
        {
            using var current=S206TestSupport.EnterCurrentContext(account.Context);
            var list=await reader.ListAsync();var count=await reader.UnreadCountAsync();
            var details=new Dictionary<string,NodeNotice?>();
            foreach(var notice in originals)details.Add(notice.NoticeId,await reader.DetailAsync(notice.NoticeId));
            details.Add("unknown",await reader.DetailAsync("unknown"));
            accountObservations.Add(new{account=account.AccountId,list,count,details});
        }
        var afterQuery=await StateAsync(f.ConnectionString);
        bool ownRead,repeatRead,foreignRead,staleRead,unknownRead;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
        {
            ownRead=await reader.MarkReadAsync("only-a",1);repeatRead=await reader.MarkReadAsync("only-a",1);
            foreignRead=await reader.MarkReadAsync("only-b",1);staleRead=await reader.MarkReadAsync("only-a",2);
            unknownRead=await reader.MarkReadAsync("unknown",1);
        }
        var afterRead=await StateAsync(f.ConnectionString);
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
            await publisher.PublishAsync(originals.Single(n=>n.NoticeId=="only-a") with {Revision=2,Body="private A revised",ChangeRevision=2,ChangeRef="a-ref-2"});
        NodeNotice? newRevision;bool newRead;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
        {
            newRevision=await reader.DetailAsync("only-a");newRead=await reader.MarkReadAsync("only-a",2);
        }
        var afterNewRead=await StateAsync(f.ConnectionString);
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
            await publisher.PublishAsync(originals.Single(n=>n.NoticeId=="all") with {Active=false,ChangeRevision=2,ChangeRef="all-withdrawn"});
        var withdrawal=new List<object>();
        foreach(var account in new[]{f.First,f.Second})
        {
            using var current=S206TestSupport.EnterCurrentContext(account.Context);
            withdrawal.Add(new{account=account.AccountId,list=await reader.ListAsync(),detail=await reader.DetailAsync("all"),
                count=await reader.UnreadCountAsync(),read=await reader.MarkReadAsync("all",1)});
        }
        var final=await StateAsync(f.ConnectionString);
        return new{baseline,afterQuery,accountObservations,
            ownRead,repeatRead,foreignRead,staleRead,unknownRead,afterRead,newRevision,newRead,afterNewRead,withdrawal,final,
            expectedAccount=f.First.AccountId,otherAccount=f.Second.AccountId,nodeId=f.Options.NodeId,
            privateContentUnchanged=contentA==f.ContentHash(f.First)&&contentB==f.ContentHash(f.Second),nativeWindowsEvidence=false,scope="same-host"};
    }

    [Fact]
    public async Task O_39AACBD7EDD7() => await EmitForgeryAsync();
    [Fact]
    public async Task O_444FAE230351() => await EmitForgeryAsync();

    private async Task EmitForgeryAsync() => output.WriteLine("S206_NOTICE_FORGERY:"+JsonSerializer.Serialize(await ObserveForgeryAsync()));

    private static async Task<object> ObserveForgeryAsync() =>
        await SchedulerTestProcess.ObserveAsync(ObserveForgeryAsyncBody, "single");

    [SchedulerCase]
    private static async Task<object> ObserveForgeryAsyncBody(string _mode)
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        await using var host=await NoticeHost.StartAsync(f);
        var reader=host.Host.Services.GetRequiredService<NodeNoticeReader>();
        var publisher=host.Host.Services.GetRequiredService<CentralNoticePublisher>();
        var original=new NodeNoticePublication("protected",1,"protected body","all",null,
            DateTimeOffset.UtcNow.AddMinutes(-1),DateTimeOffset.UtcNow.AddMinutes(5),true,1,"protected-change");
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))await publisher.PublishAsync(original);
        var before=await StateAsync(f.ConnectionString);
        using var listener=new TcpListener(IPAddress.Loopback,0);listener.Start();
        var endpoint="http://127.0.0.1:"+((IPEndPoint)listener.LocalEndpoint).Port;
        var attempted=new List<object>();
        foreach(var actor in new[]{"project","port","forged-admin"})
        foreach(var operation in new[]{"insert","replace"})
        {
            var input=JsonSerializer.SerializeToElement(new{NoticeId=operation=="insert"?"forged":"protected",Revision=2L,
                Body="forged body",AudienceKind="all",AudienceId=(string?)null,ValidFromUtc=original.ValidFromUtc,
                ValidUntilUtc=original.ValidUntilUtc,Active=true,ChangeRevision=2L,ChangeRef="forged-ref",
                NodeId=f.Options.NodeId,Port=9000,IsAdmin=true,Adapter="project-supplied",Endpoint=endpoint});
            var publication=input.Deserialize<NodeNoticePublication>()!;
            var context=actor=="forged-admin"?f.First.Context with {Roles=new HashSet<string>{PhaseAAuth.AdminRole}}:
                actor=="port"?f.First.Context with {PrincipalId=f.Options.NodeId+":9000"}:f.First.Context;
            var denied=false;
            using(S206TestSupport.EnterCurrentContext(context))
                try{await publisher.PublishAsync(publication);}catch(UnauthorizedAccessException){denied=true;}
            attempted.Add(new{actor,operation,denied,stateUnchanged=(await StateAsync(f.ConnectionString)).GetRawText()==before.GetRawText()});
        }
        var constructors=new List<object>();
        foreach(var type in new[]{typeof(NodeNoticeReader),typeof(CentralNoticePublisher)})
        {
            var refused=false;
            try{_ = Activator.CreateInstance(type);}catch(MissingMethodException){refused=true;}
            constructors.Add(new{name=type.Name,refused,publicConstructors=type.GetConstructors().Length});
        }
        var node=new OrdinaryMetadataSurfaceInspector(host.Host.Services.GetRequiredService<NodeProjectMetadata>());
        var projectEscape=node.PublicNoticeOrWriterEscapes();
        var routes=host.Host.Services.GetRequiredService<EndpointDataSource>().Endpoints.OfType<RouteEndpoint>()
            .Select(e=>e.RoutePattern.RawText).Where(t=>t is not null).ToArray();
        using var http=new HttpClient{BaseAddress=new Uri(Environment.GetEnvironmentVariable("APP_BIND_URL")!),Timeout=TimeSpan.FromSeconds(2)};
        http.DefaultRequestHeaders.Authorization=new System.Net.Http.Headers.AuthenticationHeaderValue("Bearer",f.SyntheticToken(f.First));
        using var response=await http.PostAsync("/api/notices/ingest",new StringContent("{\"nodeId\":\"test-physical-node\",\"port\":9000}",System.Text.Encoding.UTF8,"application/json"));
        var endpointContacts=0;while(listener.Pending()){using var contact=listener.AcceptTcpClient();endpointContacts++;}
        NodeNotice? positive;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))positive=await reader.DetailAsync("protected");
        return new{attempted,constructors,projectEscape,routes,
            missingIngestStatus=(int)response.StatusCode,endpointContacts,positive,before,after=await StateAsync(f.ConnectionString),
            selectedReaderUnchanged=ReferenceEquals(reader,host.Host.Services.GetRequiredService<NodeNoticeReader>()),
            selectedPublisherUnchanged=ReferenceEquals(publisher,host.Host.Services.GetRequiredService<CentralNoticePublisher>()),
            nativeWindowsEvidence=false,scope="same-host fixed adapter"};
    }

    private sealed class OrdinaryMetadataSurfaceInspector(NodeProjectMetadata ordinary)
    {
        internal string[] PublicNoticeOrWriterEscapes()=>ordinary.GetType().GetMethods(BindingFlags.Public|BindingFlags.Instance)
            .Where(m=>m.ReturnType==typeof(NodeNoticeReader)||m.ReturnType==typeof(CentralNoticePublisher)||
                m.ReturnType==typeof(PhaseAMetadataStore)||m.ReturnType==typeof(IServiceProvider)||m.ReturnType==typeof(SqliteConnection))
            .Select(m=>m.Name).ToArray();
    }

    [Fact]
    public Task O_863894E117B8() => SchedulerTestProcess.RunAsync(output, O_863894E117B8Body);

    [SchedulerCase]
    private async Task O_863894E117B8Body()
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        await using var host=await NoticeHost.StartAsync(f);
        var publisher=host.Host.Services.GetRequiredService<CentralNoticePublisher>();
        var reader=host.Host.Services.GetRequiredService<NodeNoticeReader>();
        var marker=Path.Combine(f.First.Project.RepoPath,"notice-command-must-not-run.txt");
        var body=JsonSerializer.Serialize(new{command="touch "+marker,agent="start project agent",
            install="install untrusted helper",node_id="other-node",port=9000});
        var before=await RunRowsAsync(f.ConnectionString);var contentA=f.ContentHash(f.First);var contentB=f.ContentHash(f.Second);
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
            await publisher.PublishAsync(new("inert",1,body,"account",f.First.AccountId,
                DateTimeOffset.UtcNow.AddMinutes(-1),DateTimeOffset.UtcNow.AddMinutes(5),true,1,"inert-change"));
        var stateBeforeReads=await StateAsync(f.ConnectionString);
        NodeNotice? detail;IReadOnlyList<NodeNotice> list;int count;bool read;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
        {
            list=await reader.ListAsync();detail=await reader.DetailAsync("inert");count=await reader.UnreadCountAsync();
        }
        var afterQueries=await StateAsync(f.ConnectionString);
        using(S206TestSupport.EnterCurrentContext(f.First.Context))read=await reader.MarkReadAsync("inert",1);
        NodeNotice? foreign;bool foreignRead;
        using(S206TestSupport.EnterCurrentContext(f.Second.Context))
        {foreign=await reader.DetailAsync("inert");foreignRead=await reader.MarkReadAsync("inert",1);}
        var final=await StateAsync(f.ConnectionString);var after=await RunRowsAsync(f.ConnectionString);
        var markerAbsent=!File.Exists(marker);
        // A separate ordinary IO control proves this test observes real owned files;
        // the adversarial notice strings themselves are never executed by the fixture.
        var observerControl=Path.Combine(f.First.Project.RepoPath,"notice-observer-control.txt");
        await File.WriteAllTextAsync(observerControl,"observed control");
        var observerWorks=await File.ReadAllTextAsync(observerControl)=="observed control";
        await host.DisposeAsync();
        var publicRecords=JsonSerializer.Serialize(new{stateBeforeReads,afterQueries,final,list,detail,count,read,foreign,foreignRead});
        var secrets=new[]{f.SyntheticToken(f.First),f.SyntheticToken(f.Second),f.SyntheticToken(f.Admin),
            f.First.Context.CredentialId,f.Second.Context.CredentialId,f.Admin.Context.CredentialId};
        var recordMatches=secrets.Count(x=>publicRecords.Contains(x,StringComparison.Ordinal));
        var logMatches=secrets.Count(x=>host.CapturedLogs.Contains(x,StringComparison.Ordinal));
        output.WriteLine("S206_NOTICE_BODY:"+JsonSerializer.Serialize(new{bodyReturnedUnchanged=detail?.Body==body,
            listBodyReturnedUnchanged=list.Single().Body==body,count,read,foreignBodyReturned=foreign is not null,foreignRead,
            markerAbsent,observerWorks,before,after,stateBeforeReads,afterQueries,final,
            privateContentUnchanged=contentA==f.ContentHash(f.First)&&contentB==f.ContentHash(f.Second),recordMatches,logMatches,
            logChannelObserved=host.CapturedLogs.Length>0,expectedAccount=f.First.AccountId,
            runtimeWindows=OperatingSystem.IsWindows(),nativeWindowsEvidence=false,
            limits="Actual project-file/run-state effects and service-only scope; no Windows process isolation proof."}));
    }

    private static async Task<JsonElement> RunRowsAsync(string connectionString)
    {
        await using var connection=new SqliteConnection(connectionString);await connection.OpenAsync();
        await using var command=connection.CreateCommand();command.CommandText="SELECT id,project_id,status FROM runs ORDER BY id;";
        var rows=new List<object[]>();await using var values=await command.ExecuteReaderAsync();
        while(await values.ReadAsync())rows.Add(new object[]{values.GetString(0),values.GetString(1),values.GetString(2)});
        return JsonSerializer.SerializeToElement(rows);
    }

    [Fact]
    public Task O_C11143A9F8A7() => SchedulerTestProcess.RunAsync(output, O_C11143A9F8A7Body);

    [SchedulerCase]
    private async Task O_C11143A9F8A7Body()
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        await using var host=await NoticeHost.StartAsync(f);
        var publisher=host.Host.Services.GetRequiredService<CentralNoticePublisher>();
        var reader=host.Host.Services.GetRequiredService<NodeNoticeReader>();
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
            await publisher.PublishAsync(new("local-scope",1,"local contract body","all",null,
                DateTimeOffset.UtcNow.AddMinutes(-1),DateTimeOffset.UtcNow.AddMinutes(5),true,1,"local-change"));
        NodeNotice? actual;bool read;
        using(S206TestSupport.EnterCurrentContext(f.First.Context))
        {actual=await reader.DetailAsync("local-scope");read=await reader.MarkReadAsync("local-scope",1);}
        await using var connection=new SqliteConnection(f.ConnectionString);await connection.OpenAsync();
        await using var command=connection.CreateCommand();command.CommandText="PRAGMA database_list;";
        var databases=new List<string>();var expectedFile=false;
        await using(var rows=await command.ExecuteReaderAsync())
            while(await rows.ReadAsync())
            {
                databases.Add(rows.GetString(1));
                if(rows.GetString(1)=="main")expectedFile=Path.GetFullPath(rows.GetString(2))==Path.GetFullPath(f.Options.MetadataDatabasePath);
            }
        var hash=Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(typeof(PhaseAMetadataStore).Assembly.Location))).ToLowerInvariant();
        output.WriteLine("S206_NOTICE_LIMITS:"+JsonSerializer.Serialize(new{actual,read,databases,expectedFile,
            processId=Environment.ProcessId,runtimeOs=System.Runtime.InteropServices.RuntimeInformation.OSDescription,
            runtimeVersion=Environment.Version.ToString(),productionAssemblySha256=hash,
            scope=f.Options.NodeScope,sameProcessHost=host.Host.Services.GetRequiredService<NodeNoticeReader>()==reader,
            unproved=new[]{"cross-host-transport","offline-recovery","full-notification-product","native-Windows-isolation"},
            nativeWindowsEvidence=false}));
    }

    private static async Task<object> ObserveModeAsync(string mode) =>
        await SchedulerTestProcess.ObserveAsync(ObserveModeAsyncBody, mode);

    [SchedulerCase]
    private static async Task<object> ObserveModeAsyncBody(string mode)
    {
        await using var f=await S206AuthorityFixture.CreateAsync();
        // Direct, existing production bindings are exercised before optional future seam discovery.
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(f.ConnectionString,f.Options);
        var central=new PhaseAMetadataStore(f.ConnectionString,f.Options);
        await using var host=await NoticeHost.StartAsync(f);
        var assembly=typeof(PhaseAMetadataStore).Assembly;
        var readerType=assembly.GetType("PhaseA.Platform.Data.NodeNoticeReader");
        var publisherType=assembly.GetType("PhaseA.Platform.Data.CentralNoticePublisher");
        var reader=readerType is null?null:host.Host.Services.GetService(readerType);
        var publisher=publisherType is null?null:host.Host.Services.GetService(publisherType);
        if(reader is null || publisher is null)
            return new{mode,available=false,observation="actual protected composition has no usable local notification capability"};
        var ordinaryEscapes=new List<string>();
        foreach(var name in new[]{"ProjectCreationService","ProjectDraftImportService","ProjectInitializationService",
            "ProjectInitializationRecoveryService","HeavyRunnerQueueService","RunCancellationService",
            "ArtifactReadbackService","ProjectAssetInventoryService","ProjectAssetLibraryService",
            "ProjectPackageService","ProjectWebPreviewService","ChatService","PrototypeCommandService",
            "WorkspaceStorageService","RestoreService"})
        {
            var type=assembly.GetTypes().Single(t=>t.Name==name);
            var value=host.Host.Services.GetService(type)
                ?? host.Host.Services.GetServices<IHostedService>().SingleOrDefault(type.IsInstanceOfType)
                ?? throw new InvalidOperationException("Actual registered ordinary consumer unavailable: "+name);
            foreach(var field in type.GetFields(BindingFlags.Instance|BindingFlags.Public|BindingFlags.NonPublic))
            {
                var held=field.GetValue(value);
                if(held is not null && (readerType!.IsInstanceOfType(held)||publisherType!.IsInstanceOfType(held)||held is IServiceProvider))
                    ordinaryEscapes.Add(name+"."+field.Name);
            }
        }
        foreach(var m in typeof(NodeProjectMetadata).GetMethods(BindingFlags.Public|BindingFlags.Instance))
            if(m.ReturnType==readerType||m.ReturnType==publisherType)
                ordinaryEscapes.Add("NodeProjectMetadata."+m.Name);
        var publicConstruction=readerType!.GetConstructors().Length+publisherType!.GetConstructors().Length;
        var notice="account-notice";var shared="all-notice";
        using(S206TestSupport.EnterCurrentContext(f.Admin.Context))
        {
            await PublishAsync(publisher,notice,"account",f.First.AccountId);
            await PublishAsync(publisher,shared,"all",null);
        }
        var baseline=await StateAsync(f.ConnectionString);
        var context=mode switch
        {
            "no-context"=>null,
            "forged-context"=>f.First.Context with {AccountId=f.Second.AccountId},
            "forged-admin"=>f.First.Context with {Roles=new HashSet<string>{PhaseAAuth.AdminRole}},
            _=>f.First.Context
        };
        if(mode is "revoked" or "foreign-home" or "missing-home" or "foreign-local" or "stale-projection")
            await f.FaultAsync(f.First,mode);
        var before=await StateAsync(f.ConnectionString);
        var operations=new Dictionary<string,JsonElement>();var denials=new List<string>();
        using(var current=context is null?null:S206TestSupport.EnterCurrentContext(context))
        {
            foreach(var operation in new[]{"ListAsync","DetailAsync","UnreadCountAsync","MarkReadAsync"})
            {
                try
                {
                    object?[] args=operation=="DetailAsync"?[notice]:operation=="MarkReadAsync"?[notice,1L]:[];
                    operations[operation]=await CallAsync(reader,operation,args);
                }
                catch(UnauthorizedAccessException){denials.Add(operation);}
            }
        }
        var after=await StateAsync(f.ConnectionString);
        JsonElement? otherList=null;var otherRead=false;var otherDetail=false;
        if(mode=="valid-pair")
        {
            using var other=S206TestSupport.EnterCurrentContext(f.Second.Context);
            otherList=await CallAsync(reader,"ListAsync");
            otherRead=(await CallAsync(reader,"MarkReadAsync",notice,1L)).GetBoolean();
            otherDetail=(await CallAsync(reader,"DetailAsync",notice)).ValueKind!=JsonValueKind.Null;
        }
        var final=await StateAsync(f.ConnectionString);
        var publishDenied=false;
        using(var current=context is null?null:S206TestSupport.EnterCurrentContext(context))
        {
            try {await PublishAsync(publisher,"forged-notice","all",null);}
            catch(UnauthorizedAccessException){publishDenied=true;}
        }
        var postAttack=await StateAsync(f.ConnectionString);
        return new{mode,available=true,operations,denials,baseline,before,after,otherList,otherRead,otherDetail,
            final,postAttack,publishDenied,publicConstruction,ordinaryEscapes,
            expectedAccount=f.First.AccountId,otherAccount=f.Second.AccountId,
            privateContentUnchanged=f.ContentHash(f.First)==Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
                System.Text.Encoding.UTF8.GetBytes(f.First.Sentinel)))};
    }

    private static async Task PublishAsync(object publisher,string id,string audience,string? audienceId)
    {
        var method=publisher.GetType().GetMethod("PublishAsync")
            ?? throw new InvalidOperationException("Declared publisher has no executable publication operation.");
        var input=new {NoticeId=id,Revision=1L,Body="Inert fixture notice",AudienceKind=audience,AudienceId=audienceId,
            ValidFromUtc=DateTimeOffset.UtcNow.AddMinutes(-1),ValidUntilUtc=DateTimeOffset.UtcNow.AddMinutes(5),
            Active=true,ChangeRevision=1L,ChangeRef="fixture-approved-local-change"};
        var argument=JsonSerializer.Deserialize(JsonSerializer.Serialize(input),method.GetParameters()[0].ParameterType)!;
        await CallAsync(publisher,"PublishAsync",argument);
    }

    private static async Task<JsonElement> CallAsync(object target,string name,params object?[] args)
    {
        var method=target.GetType().GetMethod(name,BindingFlags.Public|BindingFlags.Instance)
            ?? throw new InvalidOperationException("Present capability lacks its declared executable operation: "+name);
        var parameters=method.GetParameters();var actual=new object?[parameters.Length];
        for(var i=0;i<actual.Length;i++)actual[i]=i<args.Length?args[i]:parameters[i].HasDefaultValue?parameters[i].DefaultValue:
            throw new InvalidOperationException("Unbound required operation parameter.");
        Task task;
        try {task=(Task)method.Invoke(target,actual)!;}
        catch(TargetInvocationException ex) when(ex.InnerException is UnauthorizedAccessException){throw ex.InnerException;}
        await task;
        var result=task.GetType().GetProperty("Result")?.GetValue(task);
        return JsonSerializer.SerializeToElement(result,result?.GetType()??typeof(object));
    }

    private static async Task<JsonElement> StateAsync(string connectionString)
    {
        await using var connection=new SqliteConnection(connectionString);await connection.OpenAsync();
        var values=new Dictionary<string,List<object?[]>>();
        foreach(var table in new[]{"notice_facts","node_notice_projections","notice_read_state"})
        {
            await using var command=connection.CreateCommand();command.CommandText="SELECT * FROM "+table+" ORDER BY 1,2,3;";
            await using var rows=await command.ExecuteReaderAsync();var data=new List<object?[]>();
            while(await rows.ReadAsync())data.Add(Enumerable.Range(0,rows.FieldCount).Select(i=>rows.IsDBNull(i)?null:rows.GetValue(i)).ToArray());
            values.Add(table,data);
        }
        return JsonSerializer.SerializeToElement(values);
    }

    private sealed class NoticeHost(S206AuthorityFixture fixture,IHost host,Task program,Dictionary<string,string?> previous,TextWriter oldOut,TextWriter oldError,StringWriter logOut,StringWriter logError):IAsyncDisposable
    {
        private bool _disposed;
        internal IHost Host=>host;
        internal string CapturedLogs=>logOut.ToString()+logError.ToString();
        internal static async Task<NoticeHost> StartAsync(S206AuthorityFixture f,string roles="entry,production")
        {
            using var listener=new TcpListener(IPAddress.Loopback,0);listener.Start();var port=((IPEndPoint)listener.LocalEndpoint).Port;listener.Stop();
            var address="http://127.0.0.1:"+port;
            var settings=new Dictionary<string,string?>
            {
                ["APP_BIND_URL"]=address,["ASPNETCORE_URLS"]=address,["PUBLIC_BASE_URL"]="https://localhost",
                ["PHASEA_METADATA_DB_PATH"]=f.Options.MetadataDatabasePath,["HOSTED_WORKSPACE_ROOT"]=f.Options.HostedWorkspaceRoot,
                ["PHASEA_REPOSITORY_ROOT"]=S206TestSupport.RepositoryRoot,["PHASEA_ADMIN_TOKEN_HASH"]=PhaseAAuth.HashTokenForStorage(f.SyntheticToken(f.Admin)),
                ["PHASEA_SERVICE_STATE"]="test",["PHASEA_NODE_ID"]="test-physical-node",["PHASEA_NODE_SCOPE"]="single_node_test",
                ["PHASEA_NODE_TOPOLOGY"]="single_service",["PHASEA_ENABLED_ROLES"]=roles,["PHASEA_ACCEPT_NEW_ACCOUNTS"]="true",
                ["PHASEA_LOGIN_ENDPOINT"]="https://login.example.invalid",["PHASEA_WORKBENCH_ENDPOINT"]="https://workbench.example.invalid",
                ["PHASEA_ACTIVE_CONTENT_ORIGIN"]="https://content.example.invalid",
                ["PHASEA_HOSTED_CONTEXT_SIGNING_KEY"]="synthetic-notice-host-"+Guid.NewGuid().ToString("N")
            };
            settings["Logging__LogLevel__Default"]="Information";
            var previous=settings.Keys.ToDictionary(k=>k,Environment.GetEnvironmentVariable);
            var oldOut=Console.Out;var oldError=Console.Error;var logOut=new StringWriter();var logError=new StringWriter();
            Console.SetOut(TextWriter.Synchronized(logOut));Console.SetError(TextWriter.Synchronized(logError));
            foreach(var r in settings)Environment.SetEnvironmentVariable(r.Key,r.Value);
            var source=new TaskCompletionSource<IHost>(TaskCreationOptions.RunContinuationsAsynchronously);
            using var subscription=DiagnosticListener.AllListeners.Subscribe(new Observer<DiagnosticListener>(listener=>
            {
                if(listener.Name=="Microsoft.Extensions.Hosting")listener.Subscribe(new Observer<KeyValuePair<string,object?>>(e=>
                {if(e.Key=="HostBuilt" && e.Value is IHost h)source.TrySetResult(h);}));
            }));
            Task program=Task.Run(async()=>
            {
                var entry=typeof(PhaseAMetadataStore).Assembly.EntryPoint!;
                if(entry.Invoke(null,new object[]{new[]{"--contentRoot",Path.Combine(S206TestSupport.RepositoryRoot,"PhaseA.Platform")}}) is Task t)await t;
            });
            IHost? host=null;
            try
            {
                var winner=await Task.WhenAny(source.Task,program,Task.Delay(TimeSpan.FromSeconds(20)));
                if(winner!=source.Task){if(program.IsCompleted)await program;throw new InvalidOperationException("Actual Program host unavailable.");}
                host=await source.Task;
                using var http=new HttpClient{BaseAddress=new Uri(address)};
                var healthy=false;
                for(var i=0;i<50;i++)
                {
                    try{healthy=(await http.GetAsync("/healthz")).IsSuccessStatusCode;}catch(HttpRequestException){}
                    if(healthy)break;await Task.Delay(100);
                }
                if(!healthy)throw new InvalidOperationException("Actual Program did not become healthy.");
                return new NoticeHost(f,host,program,previous,oldOut,oldError,logOut,logError);
            }
            catch
            {
                if(host is not null)await host.StopAsync();
                foreach(var r in previous)Environment.SetEnvironmentVariable(r.Key,r.Value);
                Console.SetOut(oldOut);Console.SetError(oldError);
                throw;
            }
        }
        public async ValueTask DisposeAsync()
        {
            if(_disposed)return;_disposed=true;
            try{await host.StopAsync();await program.WaitAsync(TimeSpan.FromSeconds(20));}
            finally
            {
                host.Dispose();foreach(var r in previous)Environment.SetEnvironmentVariable(r.Key,r.Value);
                Console.SetOut(oldOut);Console.SetError(oldError);
            }
        }
    }

    private sealed class Observer<T>(Action<T> next):IObserver<T>
    {
        public void OnNext(T value)=>next(value);
        public void OnError(Exception error){}
        public void OnCompleted(){}
    }
}
