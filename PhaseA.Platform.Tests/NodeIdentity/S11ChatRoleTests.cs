using System.Text.Json;
using Microsoft.Data.Sqlite;
using PhaseA.Platform.Data;
using PhaseA.Platform.Llm;
using PhaseA.Platform.Security;
using PhaseA.Platform.Skills;
using PhaseA.Platform.Workspaces;
using Xunit;
using Xunit.Abstractions;

namespace PhaseA.Platform.Tests.NodeIdentity;

[CollectionDefinition("S11 isolated chat mode", DisableParallelization = true)]
public sealed class S11IsolatedChatMode;

// ADR-0061 AD20: ordinary chat checks current role before deterministic local work.
[Collection("S11 isolated chat mode")]
public sealed class S11ChatRoleTests(ITestOutputHelper output)
{
    [Fact]
    public async Task OrdinaryChatRetainsOnlyTheProductionRoleRun()
    {
        var root = S206TestSupport.CreateOwnedFixtureRoot("s11-chat-role-");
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
        var account = await store.CreateUserAccountAsync("s11-chat-owner", 1);
        var owner = await S206TestSupport.FixtureContextAsync(store, PhaseAAuth.HashTokenForStorage(account.Token));
        using var current = S206TestSupport.EnterCurrentContext(owner);
        const string projectId = "s11-chat-role";
        var layout = WorkspaceLayoutBuilder.Build(workspace, owner.AccountId, projectId);
        var project = await store.CreateProjectAsync(new(projectId, owner.AccountId, "Local chat control", "Fixture",
            "manual", "fixture", false, [], layout.RootPath, layout.RepoPath, layout.RuntimePath, layout.MetaPath));
        Assert.True(project.Succeeded);

        var effects = new UnexpectedChatEffects();
        var catalog = new SkillActionCatalog();
        var actual = new ChatService(store, options, new LlmBindingService(store, options), new LlmStopLossService(store, options),
            effects, effects, effects, catalog);
        var entryOptions = options with { EnabledRoles = new HashSet<string>(StringComparer.Ordinal) { "entry" } };
        var entryStore = new PhaseAMetadataStore(connection, entryOptions);
        var entry = new ChatService(entryStore, entryOptions, new LlmBindingService(entryStore, entryOptions),
            new LlmStopLossService(entryStore, entryOptions), effects, effects, effects, catalog);
        var message = new ChatRequest("Describe a small local fixture.");

        const string mode = "PHASEA_CHAT_TEST_MODE";
        var previous = Environment.GetEnvironmentVariable(mode);
        try
        {
            Environment.SetEnvironmentVariable(mode, "deterministic");
            var local = await actual.SendAsync(owner.AccountId, projectId, message);
            var before = await File.ReadAllBytesAsync(database);
            var denial = await Assert.ThrowsAsync<UnauthorizedAccessException>(
                () => entry.SendAsync(owner.AccountId, projectId, message));
            var saved = Assert.Single(await store.ListRunsForProjectAsync(projectId));
            output.WriteLine("S206_S11_CHAT_ROLE:" + JsonSerializer.Serialize(new
            {
                controlSucceeded = local.Status == "succeeded" && !string.IsNullOrWhiteSpace(local.AssistantMessage),
                keptOnlyLocalRun = saved.RunId == local.RunId && saved.Status == "succeeded" && saved.LlmGateway == "deterministic-local",
                entryDenial = denial.Message,
                databaseUnchangedOnDenial = before.SequenceEqual(await File.ReadAllBytesAsync(database)),
                noWorkspaceCreated = !Directory.Exists(layout.RootPath),
                downstreamCalls = effects.Calls,
            }));
        }
        finally
        {
            Environment.SetEnvironmentVariable(mode, previous);
        }
    }

    private sealed class UnexpectedChatEffects : INewApiChatClient, ICodexChatClient, IProjectWorkspaceSeeder
    {
        public int Calls { get; private set; }

        public Task<NewApiChatClientResult> CompleteAsync(LlmBindingSnapshot binding, string bearerToken, string model,
            IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default) => throw Unexpected();

        public Task<CodexChatClientResult> CompleteAsync(string projectRoot, string model, string prompt,
            CodexChatClientOptions? options = null, string? billingApiKeyName = null,
            CancellationToken cancellationToken = default) => throw Unexpected();

        public void EnsureSeeded(string projectRepoPath) => throw Unexpected();

        private InvalidOperationException Unexpected()
        {
            Calls++;
            return new InvalidOperationException("Explicit local chat must not dispatch or seed files.");
        }
    }
}
