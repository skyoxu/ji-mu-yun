using System.Text;
using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Security;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

// ADR-0061 AD25: observe the real notice facts, local projection, and ordinary reader output.
public sealed class S44NoticePersistenceTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OrdinaryNoticeKeepsFixturePrivateValuesOutOfFactsAndProjection()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s44-notice-persist-");
        var workspace = Directory.CreateDirectory(Path.Combine(root, "workspaces")).FullName;
        var database = Path.Combine(root, "metadata.sqlite3");
        var options = S206TestSupport.OwnedNodeOptions(new()
        {
            ["HOSTED_WORKSPACE_ROOT"] = workspace,
            ["PHASEA_METADATA_DB_PATH"] = database,
        });
        var connection = new SqliteConnectionStringBuilder { DataSource = database, Pooling = false }.ToString();
        await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connection, options);
        var store = new PhaseAMetadataStore(connection, options);
        var publisher = await S206TestSupport.FixtureContextAsync(store, options.AdminTokenHash);
        var recipient = await store.CreateUserAccountAsync("s44-ordinary-recipient", 1);
        var recipientHash = PhaseAAuth.HashTokenForStorage(recipient.Token);
        var readerContext = await S206TestSupport.FixtureContextAsync(store, recipientHash);
        var other = await store.CreateUserAccountAsync("s44-other-recipient", 1);
        var otherContext = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(other.Token));
        const string privateNote = "Ordinary confidential fixture note";
        var privateFile = Path.Combine(root, "private-note.txt");
        await File.WriteAllTextAsync(privateFile, privateNote);
        var privateValues = new[] { privateNote, options.AdminTokenHash, recipient.Token, recipientHash, other.Token };

        var now = DateTimeOffset.UtcNow;
        const string body = "Maintenance review: Design < draft & notes > final.";
        var notice = new NodeNoticePublication("notice-persist", 1, body, "account", readerContext.AccountId,
            now.AddMinutes(-1), now.AddMinutes(10), true, 1, "ordinary-review");
        using (S206TestSupport.EnterCurrentContext(publisher))
            Assert.True(await store.CreateNoticePublisher().PublishAsync(notice));

        await using var observer = new SqliteConnection(new SqliteConnectionStringBuilder(connection)
        {
            Mode = SqliteOpenMode.ReadOnly,
        }.ToString());
        await observer.OpenAsync();
        var facts = await ReadRow("SELECT * FROM notice_facts WHERE notice_id = $notice");
        var projection = await ReadRow("SELECT * FROM node_notice_projections WHERE notice_id = $notice");
        var before = await File.ReadAllBytesAsync(database);
        var reader = store.CreateNoticeReader();
        NodeNotice visible;
        using (S206TestSupport.EnterCurrentContext(readerContext))
            visible = Assert.IsType<NodeNotice>(await reader.DetailAsync(notice.NoticeId));
        bool outsideAudienceAbsent;
        using (S206TestSupport.EnterCurrentContext(otherContext))
            outsideAudienceAbsent = await reader.DetailAsync(notice.NoticeId) is null;

        var rendered = JsonSerializer.Serialize(visible);
        using var response = JsonDocument.Parse(rendered);
        output.WriteLine("S206_S44_NOTICE_PERSISTENCE:" + JsonSerializer.Serialize(new
        {
            literalInFact = Equals(facts["body"], body),
            literalInReadback = response.RootElement.GetProperty("Body").GetString() == body,
            projectionShape = projection.Keys.Order(StringComparer.Ordinal),
            projectedRevision = projection["source_revision"],
            projectedChange = projection["change_ref"],
            factExcludesPrivateFixtureValues = facts.Values.All(IsFreeOfPrivateValues),
            projectionExcludesPrivateFixtureValues = projection.Values.All(IsFreeOfPrivateValues),
            readbackIsFreeOfPrivateValues = IsFreeOfPrivateValues(rendered),
            outsideAudienceAbsent,
            readDidNotWrite = before.SequenceEqual(await File.ReadAllBytesAsync(database)),
            privateNoteUnchanged = await File.ReadAllTextAsync(privateFile) == privateNote,
        }));

        bool IsFreeOfPrivateValues(object value)
        {
            var text = value is byte[] bytes ? Encoding.UTF8.GetString(bytes) : value.ToString() ?? string.Empty;
            return privateValues.All(item => !text.Contains(item, StringComparison.Ordinal));
        }

        async Task<Dictionary<string, object>> ReadRow(string sql)
        {
            await using var command = observer.CreateCommand();
            command.CommandText = sql;
            command.Parameters.AddWithValue("$notice", notice.NoticeId);
            await using var row = await command.ExecuteReaderAsync();
            Assert.True(await row.ReadAsync());
            var values = Enumerable.Range(0, row.FieldCount).ToDictionary(row.GetName, row.GetValue);
            Assert.False(await row.ReadAsync());
            return values;
        }
    }
}
