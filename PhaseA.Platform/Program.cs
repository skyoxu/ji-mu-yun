using PhaseA.Platform.Browser;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Llm;
using PhaseA.Platform.Prototypes;
using PhaseA.Platform.Projects;
using PhaseA.Platform.Readback;
using PhaseA.Platform.Runs;
using PhaseA.Platform.Security;
using PhaseA.Platform.Skills;
using PhaseA.Platform.Workflow;
using PhaseA.Platform.Workspaces;
using Microsoft.Data.Sqlite;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.FileProviders;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

if (args.Length > 0 && args[0] == RunnerJobCleanupObserver.ChildArgument)
{
    Environment.ExitCode = await RunnerJobCleanupObserver.RunChildAsync(args);
    return;
}

if (args.Length >= 3 && string.Equals(args[0], "--independent-evidence-reader", StringComparison.Ordinal))
{
    var result = IndependentEvidenceReader.Validate(args[1], args[2]);
    Console.WriteLine(JsonSerializer.Serialize(result));
    return;
}

if (args.Length >= 4 && string.Equals(args[0], "--independent-evidence-run", StringComparison.Ordinal))
{
    var runOptions = PhaseAPlatformOptionsLoader.FromDictionary(new Dictionary<string, string?>
    {
        ["PHASEA_METADATA_DB_PATH"] = args[3],
    });
    var runStore = new PhaseAMetadataStore(
        new SqliteConnectionStringBuilder { DataSource = runOptions.MetadataDatabasePath }.ToString(),
        runOptions);
    var run = await runStore.GetRunSnapshotAsync(args[2]);
    var result = run is null
        ? new IndependentEvidenceResult(false, "run_not_found", [])
        : IndependentEvidenceReader.ValidatePersistedRun(run, args[1]);
    Console.WriteLine(JsonSerializer.Serialize(result));
    return;
}

var builder = WebApplication.CreateBuilder(args);
var options = PhaseAPlatformOptionsLoader.FromEnvironment();
options.ValidateServiceIdentity();
options.RequireSchedulerAnchorReadiness();
Program.RetainSchedulerOwnership(options.AcquireSchedulerOwnership());
SchedulerOwnedWork? schedulerWork = null;
var metadataDirectory = Path.GetDirectoryName(options.MetadataDatabasePath);
if (!string.IsNullOrWhiteSpace(metadataDirectory))
{
    Directory.CreateDirectory(metadataDirectory);
}
var connectionString = new SqliteConnectionStringBuilder
{
    DataSource = options.MetadataDatabasePath
}.ToString();
var ownedRunnerQueues = new List<HeavyRunnerQueueService>();
HeavyRunnerQueueService CreateOwnedRunnerQueue(TimeSpan duration, int concurrency)
{
    var queue = new HeavyRunnerQueueService(duration, concurrency,
        (NodeProjectMetadata)new PhaseAMetadataStore(connectionString, options));
    ownedRunnerQueues.Add(queue);
    return queue;
}

if (options.ProductionRoleEnabled)
{
    try
    {
        await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connectionString);
    }
    catch (InvalidOperationException blocked) when (blocked.Message == Program.PriorSchedulerCleanupUnverified)
    {
        await Program.RecoverVerifiedPriorSchedulerAsync(connectionString, options);
    }
}
using var runnerJobObserver = options.ProductionRoleEnabled && OperatingSystem.IsWindows()
    ? await RunnerJobCleanupObserver.StartAsync(
        Environment.ProcessPath ?? throw new InvalidOperationException("The scheduler executable path is unavailable."),
        CancellationToken.None)
    : null;
if (options.ProductionRoleEnabled)
    await SqliteMetadataSchema.InitializeSingleNodeTestAsync(connectionString, options);
else
    await SqliteMetadataSchema.InitializeAsync(connectionString);

builder.Services.AddSingleton(options);
builder.Services.AddSingleton<NodeExecutionOptions>((NodeExecutionOptions)options);
builder.Services.AddSingleton<NodeTicketSigner>((NodeTicketSigner)options);
builder.Services.AddSingleton<NodePreviewRuntime>((NodePreviewRuntime)options);
builder.Services.AddSingleton(new PhaseAMetadataStore(connectionString, options));
builder.Services.AddSingleton<NodeProjectMetadata>(services =>
    (NodeProjectMetadata)services.GetRequiredService<PhaseAMetadataStore>());
builder.Services.AddSingleton<NodeOperationGuard>(services =>
    (NodeOperationGuard)services.GetRequiredService<PhaseAMetadataStore>());
builder.Services.AddSingleton<NodeAccountProjectionReader>(services =>
{
    var store = services.GetRequiredService<PhaseAMetadataStore>();
    return new NodeAccountProjectionReader((context, cancellationToken) =>
        store.GetCurrentNodeProjectionAsync(context, cancellationToken: cancellationToken));
});
builder.Services.AddSingleton(new ExtensionPolicyState());
builder.Services.AddSingleton<LlmBindingService>();
builder.Services.AddSingleton<NodeLlmBindingReader>(services =>
    (NodeLlmBindingReader)services.GetRequiredService<LlmBindingService>());
builder.Services.AddSingleton<LlmStopLossService>();
builder.Services.AddSingleton<AiCodeMirrorKeyPoolService>();
builder.Services.AddSingleton<NodeRuntimeCredentialReader>(services =>
    (NodeRuntimeCredentialReader)services.GetRequiredService<AiCodeMirrorKeyPoolService>());
builder.Services.AddSingleton<RunCancellationService>();
// ADR-0061 AD14/25: only trusted root selects these local contract adapters.
// Ordinary project/Runner services receive neither adapter nor service locator.
if(options.EntryRoleEnabled)
    builder.Services.AddSingleton<CentralNoticePublisher>(services =>
        services.GetRequiredService<PhaseAMetadataStore>().CreateNoticePublisher());
if(options.ProductionRoleEnabled)
    builder.Services.AddSingleton<NodeNoticeReader>(services =>
        services.GetRequiredService<PhaseAMetadataStore>().CreateNoticeReader());


// ADR-0061 AD20: no ordinary production graph is registered for entry-only.
if (options.ProductionRoleEnabled)
{
    builder.Services.AddSingleton<WorkspaceStorageService>(services =>
        services.GetRequiredService<PhaseAMetadataStore>().CreateWorkspaceStorageService());
    builder.Services.AddSingleton<RestoreService>(services =>
        services.GetRequiredService<PhaseAMetadataStore>().CreateRestoreService(new RouteRecoveryAuthorityResolver(connectionString)));
    if (options.HostedContextSigningKeyRing is { } hostedContextKeyRing)
    {
        builder.Services.AddSingleton(new HostedContextManifestSignatureService(
            hostedContextKeyRing.ActiveKeyId,
            hostedContextKeyRing.Keys));
        builder.Services.AddSingleton<HostedContextManifestIssuer>();
        builder.Services.AddSingleton<IHostedContextManifestValidator, HostedContextManifestValidator>();
    }
    builder.Services.AddSingleton<ProjectRuleCatalog>();
    builder.Services.AddSingleton<GameTypeTemplateCatalog>();
    builder.Services.AddSingleton<GameTypeGuideCatalog>();
    builder.Services.AddSingleton<IProjectWorkspaceSeeder, ProjectWorkspaceSeeder>();
    builder.Services.AddSingleton<IProjectRunnerProvisioner, WindowsProjectRunnerProvisioner>();
    builder.Services.AddSingleton<ProjectWorkspaceMaintenanceService>();
    builder.Services.AddHttpClient<ISteamGameTypeMetadataProvider, SteamGameTypeMetadataProvider>(client =>
    {
        client.Timeout = TimeSpan.FromSeconds(3);
    });
    builder.Services.AddSingleton<IProjectGameTypeMatchService, ProjectGameTypeMatchService>();
    builder.Services.AddSingleton<ProjectGameTypeMatchBackfillService>();
    builder.Services.AddSingleton(new ProjectCreationConcurrencyLimiter(
        options.MaxConcurrentProjectCreations,
        options.MaxConcurrentProjectCreationsPerAccount));
    builder.Services.AddSingleton<ProjectCreationService>();
    builder.Services.AddSingleton<ProjectDraftImportService>();
    builder.Services.AddSingleton<ProjectInitializationService>();
    builder.Services.AddSingleton<ProjectInitializationRecoveryService>();
    builder.Services.AddHostedService<ProjectInitializationRecoveryService>(services =>
        services.GetRequiredService<ProjectInitializationRecoveryService>());
    builder.Services.AddSingleton<IHostedProcessRunner>(services => new HostedProcessRunner(
        services.GetRequiredService<RunCancellationService>(), services.GetRequiredService<NodeProjectMetadata>(),
        runnerJobObserver));
    builder.Services.AddSingleton<Chapter2BootstrapCommandBuilder>();
    builder.Services.AddSingleton<ProjectHealthArtifactIndexer>();
    builder.Services.AddSingleton<Chapter2BootstrapService>();
    builder.Services.AddSingleton(new ProjectCreationRunnerQueue(CreateOwnedRunnerQueue(
        TimeSpan.FromMinutes(8), options.MaxConcurrentProjectCreations)));
    builder.Services.AddSingleton(CreateOwnedRunnerQueue(
        TimeSpan.FromMinutes(8), options.MaxConcurrentOtherRuns));
    builder.Services.AddKeyedSingleton("prototype-creation", CreateOwnedRunnerQueue(
        TimeSpan.FromMinutes(25), options.MaxConcurrentPrototypeCreations));
    builder.Services.AddKeyedSingleton("asset-generation", CreateOwnedRunnerQueue(
        TimeSpan.FromMinutes(4), options.MaxConcurrentAssetGenerations));
    builder.Services.AddKeyedSingleton("web-preview", CreateOwnedRunnerQueue(
        TimeSpan.FromMinutes(3), options.MaxConcurrentWebPreviews));
    builder.Services.AddSingleton(new ProjectWebPreviewConcurrencyLimiter(
        options.MaxConcurrentWebPreviewsPerAccount));
    builder.Services.AddSingleton<ProjectWebPreviewSemanticAdapterService>();
    builder.Services.AddSingleton<ProjectWebPreviewDedicatedAdapterService>();
    builder.Services.AddSingleton(new AssetGenerationConcurrencyLimiter(
        options.MaxConcurrentAssetGenerationsPerAccount));
    builder.Services.AddSingleton<PrototypeRecordWriter>();
    builder.Services.AddSingleton<IGameTypeRouteEngine, GameTypeRouteEngine>();
    builder.Services.AddSingleton<PrototypeWorkflowCommandBuilder>();
    builder.Services.AddSingleton<PrototypeArtifactIndexer>();
    builder.Services.AddSingleton<PrototypeRouteStateWriter>();
    builder.Services.AddSingleton<PrototypeEngineeringClosureService>();
    builder.Services.AddSingleton<PrototypeWorkflowService>();
    builder.Services.AddSingleton<IPrototypeFromGddWorkflow>(sp => sp.GetRequiredService<PrototypeWorkflowService>());
    builder.Services.AddSingleton<IPrototypeLightweightValidationService, PrototypeLightweightValidationService>();
    builder.Services.AddSingleton<PrototypeFeedbackIterationService>();
    builder.Services.AddSingleton<PrototypeQuickFixService>();
    builder.Services.AddSingleton<PrototypeNeedsFixRouteService>();
    builder.Services.AddSingleton<PrototypeIterationPlanService>();
    builder.Services.AddSingleton<PrototypeIterationGoalService>();
    builder.Services.AddSingleton<PrototypeRepairPlanService>();
    builder.Services.AddSingleton<PrototypeUiOptimizationService>();
    builder.Services.AddSingleton<GddMilestoneStepService>();
    builder.Services.AddSingleton<GameDesignDocumentService>();
    builder.Services.AddSingleton<GameDesignRequirementMapService>();
    builder.Services.AddSingleton<GddToModulePhase1StateService>();
    builder.Services.AddSingleton<PrototypeContractFreezeService>();
    builder.Services.AddSingleton<GameDesignSceneRouteService>();
    builder.Services.AddSingleton(new QuestionFormConcurrencyLimiter(
        options.MaxConcurrentQuestionForms,
        options.MaxConcurrentQuestionFormsPerAccount));
    builder.Services.AddSingleton<GameDesignQuestionFormService>();
    builder.Services.AddSingleton<GameDesignQuestionFormRestoreService>();
    builder.Services.AddSingleton<PrototypeCommandBuilder>();
    builder.Services.AddSingleton<PrototypeTddArtifactIndexer>();
    builder.Services.AddSingleton<PrototypeCommandService>();
    builder.Services.AddSingleton<SkillActionCatalog>();
    builder.Services.AddSingleton<SkillActionService>();
    builder.Services.AddSingleton<ArtifactReadbackService>();
    builder.Services.AddSingleton<ProjectPackageRestoreService>();
    builder.Services.AddSingleton<ProjectWebPreviewService>();
    builder.Services.AddSingleton<ProjectPackageService>();
    // ADR-0061 AD24: protected catalog selection, never a project path/provider.
    builder.Services.AddSingleton<NodeApprovedSourceReader>(services => new NodeApprovedSourceReader(
        services.GetRequiredService<NodeProjectMetadata>(), options.RepositoryRoot, options.HostedWorkspaceRoot,
        () => new GameTypeGuideCatalog(options)));
    builder.Services.AddSingleton<ProjectAssetInventoryService>();
    builder.Services.AddSingleton<ProjectAssetImageGenerator>();
    builder.Services.AddHttpClient<ProjectAssetLibraryService>()
        .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler
        {
            AllowAutoRedirect = false
        });
    builder.Services.AddSingleton<ProjectPackageDownloadTicketService>();
    builder.Services.AddSingleton<ProjectAssetPreviewTicketService>();
    builder.Services.AddHttpClient<IAiCodeMirrorBillingClient, AiCodeMirrorBillingClient>();
    builder.Services.AddHttpClient<INewApiChatClient, NewApiChatClient>();
    builder.Services.AddHttpClient<IAiCodeMirrorResponsesClient, AiCodeMirrorResponsesClient>();
    builder.Services.AddSingleton<ICodexChatClient, CodexCliChatClient>();
    if (options.HostedContextSigningKeyRing is not null)
    {
        var hostedContextGatePolicy = HostedContextGatePolicy.CreateWithOverrides(
            HostedContextRouteContractPolicy.EnforcedOperations.ToDictionary(
                operation => operation,
                _ => HostedContextGateMode.Enforce,
                StringComparer.Ordinal));
        builder.Services.AddSingleton(hostedContextGatePolicy);
        builder.Services.AddSingleton<ILlmRouteEngine>(serviceProvider => new LlmRouteEngine(
            serviceProvider.GetRequiredService<ICodexChatClient>(),
            hostedContextGatePolicy,
            serviceProvider.GetRequiredService<IHostedContextManifestValidator>()));
    }
    else
    {
        builder.Services.AddSingleton<ILlmRouteEngine, LlmRouteEngine>();
    }
    builder.Services.AddSingleton(new ChatConcurrencyLimiter(
        options.MaxConcurrentChats,
        options.MaxConcurrentChatsPerAccount));
    builder.Services.AddTransient<ChatService>();
    builder.Services.AddSingleton<ProjectChatHistoryService>();
    builder.Services.AddSingleton<ProjectWorkflowRouteService>();
    builder.Services.AddSingleton<ProjectRouteStateArtifactService>();
}
builder.Services.AddSingleton<BrowserUiRenderer>();

var app = builder.Build();
if (options.InstanceId is { } instanceId)
    app.Logger.LogInformation("Configured service instance: {InstanceId}", instanceId);
options.BindNodeLifetime(app.Lifetime);
var applicationStopped = app.Lifetime.ApplicationStopped;
var shutdownBudget = app.Services.GetRequiredService<Microsoft.Extensions.Options.IOptions<HostOptions>>().Value.ShutdownTimeout;
app.Lifetime.ApplicationStopping.Register(() =>
{
    schedulerWork?.CloseAdmission();
    foreach (var queue in ownedRunnerQueues)
    {
        try { queue.CancelOwnedForHostShutdown(); }
        catch (Exception)
        {
            schedulerWork?.MarkUnverified();
            app.Logger.LogError("Host-owned queue cancellation failed; running commitments remain owned.");
        }
    }
});
var metadataStore = app.Services.GetRequiredService<PhaseAMetadataStore>();
var adminAccountId = await metadataStore.EnsureSingleAdminAsync();
if (options.ProductionRoleEnabled)
{
    var interruptedRunCount = 0;
    // ADR-0061: the fixed owner and the committed dirty marker precede work admission.
    schedulerWork = await Program.CompleteProductionStartupAsync(
        async () =>
        {
            if (await metadataStore.ReadPersistedNodeBindingAsync() is not { CleanShutdown: false })
                throw new InvalidOperationException("scheduler_dirty_binding_required");
        },
        () =>
        {
            _ = app.Services.GetRequiredService<NodeProjectMetadata>();
            _ = app.Services.GetRequiredService<NodeOperationGuard>();
            _ = app.Services.GetRequiredService<WorkspaceStorageService>();
            _ = app.Services.GetRequiredService<RestoreService>();
        },
        async () =>
        {
            using var maintenance = RequestContext.UseCurrent(await metadataStore.ResolveStartupMaintenanceContextAsync());
            app.Services.GetRequiredService<RestoreService>().ReconcileAtStartup();
            var initializationService = app.Services.GetRequiredService<ProjectInitializationService>();
            await initializationService.ReconcileInterruptedInitializationsAsync();
            interruptedRunCount = await metadataStore.ReconcileLocalWorkspaceOperationsAsync(
                "Run was interrupted because the service restarted before completion.", requireRunning: false);
            interruptedRunCount += await metadataStore.ReconcileInterruptedRunsAsync(
                "Run was interrupted because the service restarted before completion.");
            await metadataStore.ReconcileProjectBootstrapStatusAsync();
            await initializationService.ReconcileStaleInitializationsAsync();
            var workspaceMaintenance = app.Services.GetRequiredService<ProjectWorkspaceMaintenanceService>();
            await workspaceMaintenance.EnsureAllWorkspacesSeededAsync();
            await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connectionString);
        },
        () => _ = app.Services.GetRequiredService<ProjectInitializationRecoveryService>());
    _ = SchedulerOwnedWork.Run(async () =>
    {
        try
        {
            var health = await app.Services.GetRequiredService<ProjectWebPreviewService>().GetGodot3HealthAsync(CancellationToken.None);
            if (string.Equals(health.Status, "healthy", StringComparison.Ordinal))
            {
                app.Logger.LogInformation(
                    "Godot3 web preview health preheat completed. SmokeStatus={SmokeStatus}",
                    health.SmokeStatus);
            }
            else
            {
                app.Logger.LogWarning(
                    "Godot3 web preview health preheat reported unhealthy status. SmokeStatus={SmokeStatus} Error={SmokeError}",
                    health.SmokeStatus,
                    health.SmokeError);
            }
        }
        catch (Exception ex)
        {
            app.Logger.LogWarning(ex, "Godot3 web preview health preheat failed.");
        }
    }, CancellationToken.None);
    if (interruptedRunCount > 0)
    {
        app.Logger.LogWarning("Recovered {InterruptedRunCount} interrupted runs during startup.", interruptedRunCount);
    }
}

app.Use(async (context, next) =>
{
    using var request = schedulerWork?.ObserveRequest();
    await next(context);
});

// Entry-only exposes existing central/control surfaces, never a default workbench.
app.Use(async (context, next) =>
{
    if (!options.ProductionRoleEnabled && !context.Request.Path.StartsWithSegments("/api") && !IsEntryResponsibility(context.Request.Path))
    {
        ApplyNoStore(context);
        context.Response.StatusCode = StatusCodes.Status403Forbidden;
        await context.Response.WriteAsJsonAsync(new { error = "forbidden", requestId = context.TraceIdentifier });
        return;
    }
    await next(context);
});

app.UseWhen(
    context => !context.Request.Path.StartsWithSegments("/api"),
    branch => branch.UseStaticFiles(new StaticFileOptions
    {
        FileProvider = new PhysicalFileProvider(ResolveStaticWebRoot(builder.Environment.ContentRootPath)),
        RequestPath = ""
    }));

app.Use(async (context, next) =>
{
    try
    {
        await next(context);
    }
    catch (Exception ex)
    {
        app.Logger.LogError(ex, "Unhandled request failed. Method={Method} Path={Path}", context.Request.Method, context.Request.Path);
        await RecordUnhandledRequestDiagnosticAsync(options, context, ex, CancellationToken.None);
        if (!context.Response.HasStarted)
        {
            await RecordRequestFailureDiagnosticAsync(options, context, "internal_failure", StatusCodes.Status500InternalServerError);
            context.Response.StatusCode = StatusCodes.Status500InternalServerError;
            await context.Response.WriteAsJsonAsync(new { error = "unhandled_request_failed", requestId = context.TraceIdentifier });
        }
    }
});

app.Use(async (context, next) =>
{
    // ADR-0034/ADR-0038: authenticated API responses are private by default, including auth failures.
    if (context.Request.Path.StartsWithSegments("/api"))
    {
        ApplyNoStore(context);
    }

    if (context.Request.Path == "/healthz" ||
        context.Request.Path == "/favicon.ico" ||
        context.Request.Path == "/" ||
        context.Request.Path == "/ui" ||
        context.Request.Path == "/ui-v2" ||
        context.Request.Path == "/backup" ||
        context.Request.Path == "/gdd-outline" ||
        context.Request.Path.StartsWithSegments("/ui-v2/icons") ||
        context.Request.Path == "/downloads" ||
        context.Request.Path == "/assets" ||
        context.Request.Path == "/admin/llm-usage" ||
        context.Request.Path == "/admin/run-duration-metrics" ||
        context.Request.Path == "/admin/chat-average-metrics" ||
        context.Request.Path == "/admin/project-purge" ||
        context.Request.Path == "/admin/game-type-match-records" ||
        context.Request.Path == "/admin/game-type-match-failures" ||
        (context.Request.Path.StartsWithSegments("/projects") &&
         context.Request.Path.Value?.Contains("/asset-preview", StringComparison.Ordinal) == true &&
         context.Request.Query.ContainsKey("ticket")) ||
        (context.Request.Path.StartsWithSegments("/projects") &&
         context.Request.Path.Value?.Contains("/packages/", StringComparison.Ordinal) == true &&
         context.Request.Query.ContainsKey("ticket")) ||
        (context.Request.Path.StartsWithSegments("/projects") &&
         context.Request.Path.Value?.Contains("/web-previews/", StringComparison.Ordinal) == true) ||
        (context.Request.Path.StartsWithSegments("/projects") &&
         context.Request.Path.Value?.Contains("/gdd/GDD.md", StringComparison.Ordinal) == true &&
         context.Request.Query.ContainsKey("ticket")))
    {
        await next(context);
        return;
    }

    var identity = await ResolveIdentityAsync(context, adminAccountId);
    if (identity is null)
    {
        var failureFamily = "unauthenticated";
        var token = PhaseAAuth.ReadBearerOrHeaderToken(context.Request);
        if (!string.IsNullOrWhiteSpace(token))
        {
            var inactive = await metadataStore.ResolveAccountByTokenHashIncludingInactiveAsync(
                PhaseAAuth.HashTokenForStorage(token),
                context.RequestAborted);
            failureFamily = inactive?.IsDisabled == true ? "account_disabled" : "credential_revoked";
        }

        await RecordRequestFailureDiagnosticAsync(options, context, failureFamily, StatusCodes.Status401Unauthorized);
        context.Response.StatusCode = StatusCodes.Status401Unauthorized;
        await context.Response.WriteAsJsonAsync(new { error = PhaseAAuth.AuthFailureCode, requestId = context.TraceIdentifier });
        return;
    }

    if (!identity.IsAdmin &&
        TryReadApiProjectId(context.Request.Path, out var projectId) &&
        !await metadataStore.ProjectBelongsToAccountAsync(identity.AccountId, projectId, context.RequestAborted))
    {
        await RecordRequestFailureDiagnosticAsync(options, context, "ownership_mismatch", StatusCodes.Status404NotFound);
        context.Response.StatusCode = StatusCodes.Status404NotFound;
        await context.Response.WriteAsJsonAsync(new { error = "project_not_found", requestId = context.TraceIdentifier });
        return;
    }

    if ((!options.ProductionRoleEnabled && !IsEntryResponsibility(context.Request.Path)) ||
        (!options.EntryRoleEnabled &&
         (context.Request.Path.StartsWithSegments("/api/admin/users") ||
          context.Request.Path == "/api/admin/node-binding")))
    {
        context.Response.StatusCode = StatusCodes.Status403Forbidden;
        await context.Response.WriteAsJsonAsync(new { error = "role_disabled", code = "role_disabled",
            message = "This service role does not expose this operation.", details = new { operation = "evaluate_service_role" }, requestId = context.TraceIdentifier });
        return;
    }

    context.Items["phasea.identity"] = identity;
    context.Items["phasea.role"] = identity.Role;
    context.Items["phasea.accountId"] = identity.AccountId;
    context.Items["phasea.username"] = identity.Username;
    if (!identity.IsAdmin && !context.Request.Headers.ContainsKey("Authorization"))
    {
        PersistAccessTokenCookie(context);
    }
    using var currentRequest=RequestContext.UseCurrent(CurrentRequestContext(context));
    try { await next(context); }
    catch(UnauthorizedAccessException)
    {
        if(context.Response.HasStarted)throw;
        ApplyNoStore(context);context.Response.StatusCode=StatusCodes.Status404NotFound;
        await context.Response.WriteAsJsonAsync(new {error="project_not_found",code="project_not_found",
            message="The operation is unavailable.",requestId=context.TraceIdentifier});
    }
});

app.MapGet("/healthz", () => Results.Ok(new
{
    status = "ok",
    service = "phase-a-platform"
}));

app.MapGet("/favicon.ico", () => Results.NoContent());

app.MapGet("/", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderShellV2(), "text/html; charset=utf-8");
});

app.MapGet("/ui", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderShellV2(), "text/html; charset=utf-8");
});

app.MapGet("/ui-v2", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderShellV2(), "text/html; charset=utf-8");
});

app.MapGet("/gdd-outline", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderGddOutline(), "text/html; charset=utf-8");
});

app.MapGet("/backup", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderShell(), "text/html; charset=utf-8");
});

app.MapGet("/api/projects", async (
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    return Results.Ok(await readback.ListProjectsAsync(CurrentAccountId(context), cancellationToken));
});

app.MapGet("/api/project-creation-failures/latest", async (
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    var failure = await readback.GetLatestProjectCreationFailureAsync(CurrentAccountId(context), cancellationToken);
    return failure is null ? Results.NotFound(new { error = "project_creation_failure_not_found" }) : Results.Ok(failure);
});

app.MapGet("/api/session", async (HttpContext context,
    [FromServices] NodeAccountProjectionReader projectionReader, CancellationToken cancellationToken) =>
{
    var projection = await projectionReader.GetCurrentNodeProjectionAsync(CurrentRequestContext(context), cancellationToken);
    if (projection is null)
        return Results.Json(new { error = "node_binding_unavailable", code = "node_binding_unavailable",
            message = "The current account has no valid local node binding.", details = new { operation = "read_current_session" }, requestId = context.TraceIdentifier }, statusCode: 409);
    return Results.Ok(new
    {
        authenticated = true,
        accountId = CurrentIdentity(context).AccountId,
        username = CurrentIdentity(context).Username,
        role = CurrentIdentity(context).Role,
        endpointPurposes = options.EndpointPurposes is { } purposes
            ? new
            {
                loginEndpoint = purposes.LoginEndpoint.AbsoluteUri,
                workbenchEndpoint = purposes.WorkbenchEndpoint.AbsoluteUri,
                activeContentOrigin = purposes.ActiveContentOrigin.AbsoluteUri,
                activeContentReceivesPlatformSession = false,
            }
            : null,
        ownership = new
        {
            nodeId = options.NodeId,
            homeNodeId = projection.HomeNodeId,
            scope = options.NodeScope,
            enabledRoles = options.EnabledRoles.Order(StringComparer.Ordinal).ToArray(),
            capacity = options.ReadLocalNodeCapacity(app.Lifetime)
        }
    });
});

app.MapGet("/api/account/active-run", async (
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    return Results.Ok(await readback.GetActiveRunAsync(CurrentAccountId(context), cancellationToken));
});

// ADR-0061: read the persisted physical-node singleton through the admin control boundary.
app.MapGet("/api/admin/node-binding", async (
    HttpContext context,
    PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    // ADR-0038: private readback remains non-cacheable on every branch.
    ApplyNoStore(context);
    if (RejectNonAdministrator(context) is not null)
        return Results.Json(new { error = "admin_required", code = "admin_required",
            message = "Administrator access is required.", requestId = context.TraceIdentifier },
            statusCode: StatusCodes.Status403Forbidden);

    var binding = await store.ReadPersistedNodeBindingAsync(cancellationToken);
    return binding is { } current
        ? Results.Ok(new { nodeId = current.NodeId, bindingVersion = current.Version, initializationScope = current.Scope })
        : BindingUnavailable(context, StatusCodes.Status404NotFound);
});

app.MapGet("/api/admin/extension-policy", (
    HttpContext context,
    [FromServices] ExtensionPolicyState policy) =>
{
    // ADR-0034/ADR-0038: explicit private readback policy, also applied by middleware.
    ApplyNoStore(context);
    if (RejectNonAdministrator(context) is { } rejection)
    {
        return rejection;
    }

    return Results.Ok(policy.Read());
});

app.MapPost("/api/admin/extension-policy", (
    ExtensionPolicyRequest request,
    HttpContext context,
    [FromServices] ExtensionPolicyState policy) =>
{
    // ADR-0034/ADR-0038: explicit private readback policy, also applied by middleware.
    ApplyNoStore(context);
    if (RejectNonAdministrator(context) is { } rejection)
    {
        return rejection;
    }

    return Results.Ok(policy.Update(request.Blacklist));
});

app.MapPost("/api/projects/{projectId}/snapshots", HandleDurableWorkspaceOperationAsync);
app.MapPost("/api/projects/{projectId}/restores", HandleDurableWorkspaceOperationAsync);
app.MapPost("/api/projects/{projectId}/acl-repairs", HandleDurableWorkspaceOperationAsync);

static async Task<IResult> HandleDurableWorkspaceOperationAsync(
    string projectId,
    DurableWorkspaceOperationRequest request,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    [FromServices] WorkspaceStorageService workspaceStorage,
    [FromServices] RestoreService restoreService,
    [FromServices] ExtensionPolicyState extensionPolicy,
    [FromServices] HeavyRunnerQueueService queue,
    CancellationToken cancellationToken)
{
    if (string.IsNullOrWhiteSpace(request.OperationKey))
    {
        return Results.BadRequest(new { error = "operation_key_required" });
    }

    var project = (await store.ListProjectSnapshotsAsync(cancellationToken))
        .FirstOrDefault(candidate => string.Equals(candidate.ProjectId, projectId, StringComparison.Ordinal));
    if (project is null || !string.Equals(project.AccountId, CurrentAccountId(context), StringComparison.Ordinal))
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var requestContext = CurrentRequestContext(context);
    store.DemandCurrentNodeOperation(project.AccountId, project.ProjectId, requestContext, write: true);
    var operationType = ResolveDurableWorkspaceOperationType(context.Request.Path);
    var runType = $"{operationType}:{request.OperationKey.Trim()}";
    var run = await store.GetOrCreateProjectOperationRunAsync(project.ProjectId, project.WorkspaceId, runType, operationType, cancellationToken);
    if (string.Equals(run.Status, "queued", StringComparison.Ordinal))
    {
        // The HTTP request only admits durable work.  The queue owns execution;
        // awaiting it here makes a client disconnect indistinguishable from a
        // failed operation and can exhaust the request timeout before work runs.
        _ = SchedulerOwnedWork.Run(async () =>
        {
            try
            {
                await queue.ExecuteAsync(
                    run.RunId,
                    project.AccountId,
                    project.ProjectId,
                    operationType,
                    async (start, token) =>
                    {
                        if (!await store.TryMarkRunStartedAsync(run.RunId, start.QueuePositionAtStart, operationType, token))
                        {
                            return false;
                        }

                        if (operationType == "workspace-snapshot")
                        {
                            await store.UpdateRunProgressAsync(run.RunId, "workspace", "snapshot", "snapshot-started", token);
                            var policy = extensionPolicy.ReadSnapshotPolicy();
                            var snapshot = workspaceStorage.CreateProjectWorkspaceSnapshot(
                                requestContext,
                                project.WorkspaceRootPath,
                                $"snapshot-{run.RunId}",
                                project.WorkspaceId,
                                project.ProjectId,
                                policy.Version,
                                policy.Blacklist);
                            await store.UpdateRunProgressAsync(run.RunId, "workspace", "snapshot", "snapshot-created", token);
                            await store.CompleteRunAsync(
                                run.RunId,
                                "succeeded",
                                0,
                                "workspace snapshot completed",
                                string.Empty,
                                JsonSerializer.Serialize(new { producerRunId = run.RunId, snapshotId = snapshot.Manifest.SnapshotId, manifestPath = snapshot.ManifestPath }),
                                token);
                            return true;
                        }

                        if (operationType == "workspace-restore")
                        {
                            await store.UpdateRunProgressAsync(run.RunId, "workspace", "restore", "restore-started", token);
                            var requestedSnapshotId = request.SnapshotId;
                            var snapshot = workspaceStorage
                                .ListSnapshots(project.AccountId, project.ProjectId)
                                .Where(candidate => string.IsNullOrWhiteSpace(requestedSnapshotId) ||
                                    string.Equals(candidate.Manifest.SnapshotId, requestedSnapshotId, StringComparison.Ordinal))
                                .OrderByDescending(candidate => candidate.Manifest.CreatedAt)
                                .FirstOrDefault()
                                ?? throw new KeyNotFoundException("workspace snapshot not found");
                            var lease = restoreService.GetAuthoritativeLease(project.AccountId, project.ProjectId)
                                ?? throw new InvalidOperationException("authoritative runner lease is unavailable");
                            var destinationRoot = string.IsNullOrWhiteSpace(request.TargetRoot)
                                ? project.WorkspaceRootPath
                                : Path.GetFullPath(request.TargetRoot);
                            if (!WorkspacePathPolicy.IsUnderRoot(project.WorkspaceRootPath, destinationRoot))
                                throw new UnauthorizedAccessException("restore target is outside the server-owned workspace root");
                            if (!RunnerIsolationPolicy.TryGetWorkspaceDescriptor(destinationRoot, out _))
                            {
                                // A caller-selected target remains under the server-owned
                                // workspace root, but must inherit the project's registered
                                // OS identity.  Never invent a synthetic Windows account
                                // name that cannot be resolved by the ACL boundary.
                                var registered = RunnerIsolationPolicy.TryGetWorkspaceDescriptor(
                                    project.WorkspaceRootPath, out var projectDescriptor)
                                    ? projectDescriptor
                                    : RunnerIsolationPolicy.Describe(project.AccountId, project.ProjectId, project.WorkspaceRootPath);
                                using var preparedDestination = RunnerIsolationPolicy.PrepareWorkspace(
                                    registered with { WorkspaceRoot = destinationRoot });
                            }
                            var restored = restoreService.Restore(
                                requestContext,
                                snapshot.Manifest,
                                project.WorkspaceRootPath,
                                destinationRoot,
                                lease,
                                request.OperationKey.Trim());
                            await store.CompleteRunAsync(
                                run.RunId,
                                restored.Status == RestoreAttemptStatus.Published ? "succeeded" : "failed",
                                restored.Status == RestoreAttemptStatus.Published ? 0 : 409,
                                restored.Status == RestoreAttemptStatus.Published ? "workspace restore completed" : "workspace restore did not publish",
                                string.Empty,
                                JsonSerializer.Serialize(new { producerRunId = run.RunId, snapshotId = restored.SnapshotId, attemptId = restored.AttemptId, status = restored.Status.ToString(), failureCategory = restored.FailureCategory, failureDetail = restored.FailureDetail }),
                                token);
                            return restored.Status == RestoreAttemptStatus.Published;
                        }

                        if (operationType == "workspace-acl-repair")
                        {
                            await store.UpdateRunProgressAsync(run.RunId, "workspace", "acl-repair", "acl-repair-started", token);
                            var root = await store.ReadCurrentLocalWorkspaceRootAsync(
                                requestContext, project.AccountId, project.ProjectId, run.WorkspaceId, token);
                            if (!RunnerIsolationPolicy.TryGetWorkspaceDescriptor(root, out var descriptor) ||
                                descriptor.AccountId != project.AccountId ||
                                descriptor.ProjectId != project.ProjectId ||
                                !WorkspacePathPolicy.IsUnderRoot(descriptor.WorkspaceRoot, root))
                            {
                                throw new UnauthorizedAccessException("workspace isolation registration is unavailable");
                            }
                            using var isolation = RunnerIsolationPolicy.PrepareWorkspace(descriptor);
                            if (!RunnerIsolationPolicy.HasExpectedWorkspaceSecurity(descriptor))
                            {
                                throw new UnauthorizedAccessException("workspace ACL repair did not produce the expected security boundary");
                            }

                            await store.CompleteRunAsync(
                                run.RunId,
                                "succeeded",
                                0,
                                "workspace ACL repair completed",
                                string.Empty,
                                JsonSerializer.Serialize(new
                                {
                                    producerRunId = run.RunId,
                                    operation = operationType,
                                    workspaceRoot = project.WorkspaceRootPath,
                                    policy = descriptor.NtfsAclRequired ? "ntfs-acl-and-runner-isolation" : "workspace-boundary"
                                }),
                                token);
                            return true;
                        }

                        await store.CompleteRunAsync(
                            run.RunId,
                            "failed",
                            501,
                            "durable workspace operation executor is not connected",
                            string.Empty,
                            JsonSerializer.Serialize(new { code = "workspace_operation_executor_missing", operationType }),
                            token);
                        return false;
                    },
                    CancellationToken.None);
            }
            catch (Exception error)
            {
                try
                {
                    await store.CompleteRunAsync(
                        run.RunId,
                        "failed",
                        500,
                        "durable workspace operation failed",
                        $"{error.GetType().Name}: {error.Message}",
                        JsonSerializer.Serialize(new { code = "workspace_operation_failed", error = error.Message }),
                        CancellationToken.None);
                }
                catch
                {
                    // The durable run remains non-successful if persistence itself
                    // is unavailable; never turn an executor exception into success.
                }
            }
        });
    }

    return Results.Accepted($"/api/runs/{run.RunId}", new
    {
        operationId = run.RunId,
        evidencePointer = $"/api/runs/{run.RunId}",
        result = new { status = "accepted", runType = run.RunType }
    });
}

app.MapPost("/api/runs/{runId}/cancel", async (
    string runId,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    [FromServices] ArtifactReadbackService readback,
    [FromServices] RunCancellationService runCancellation,
    [FromServices] HeavyRunnerQueueService heavyRunnerQueue,
    [FromKeyedServices("prototype-creation")] HeavyRunnerQueueService prototypeCreationQueue,
    [FromKeyedServices("asset-generation")] HeavyRunnerQueueService assetRunnerQueue,
    [FromKeyedServices("web-preview")] HeavyRunnerQueueService webPreviewQueue,
    CancellationToken cancellationToken) =>
{
    var accountId = CurrentAccountId(context);
    var run = await readback.GetRunForAccountAsync(accountId, runId, cancellationToken);
    if (run is null)
    {
        return Results.NotFound(new { error = "run_not_found" });
    }

    if (RunCancellationPolicy.IsCancellationBlocked(run.RunType))
    {
        return Results.Conflict(new { error = "run_cancel_not_allowed" });
    }

    var result = await store.CancelRunAsync(accountId, runId, cancellationToken);
    if (result == RunCancelResult.NotFound)
    {
        return Results.NotFound(new { error = "run_not_found" });
    }

    if (result == RunCancelResult.NotActive)
    {
        return Results.Conflict(new { error = "run_not_active" });
    }

    runCancellation.Cancel(runId);
    heavyRunnerQueue.CancelRun(runId);
    prototypeCreationQueue.CancelRun(runId);
    assetRunnerQueue.CancelRun(runId);
    webPreviewQueue.CancelRun(runId);
    return Results.Ok(new { runId, status = "cancel" });
});

app.MapGet("/api/heavy-runner/queue", (
    HttpContext context,
    [FromServices] ArtifactReadbackService readback) =>
{
    return Results.Ok(readback.GetHeavyRunnerQueue(CurrentAccountId(context), CurrentIdentity(context).IsAdmin));
});

app.MapGet("/api/account/llm-usage", async (
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    return Results.Ok(await readback.GetAccountLlmUsageAsync(CurrentAccountId(context), cancellationToken));
});

app.MapGet("/api/admin/llm-usage", async (
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    return Results.Ok(await readback.GetAdminLlmUsageAsync(cancellationToken));
});

app.MapGet("/api/admin/llm-usage/aggregate", async (
    string? grain,
    string? split,
    string? fromUtc,
    string? toUtc,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    try
    {
        return Results.Ok(await readback.GetAdminLlmUsageAggregateAsync(grain, split, fromUtc, toUtc, cancellationToken));
    }
    catch (ArgumentOutOfRangeException ex)
    {
        return Results.BadRequest(new { error = "invalid_llm_usage_query", detail = ex.Message });
    }
});

app.MapGet("/api/admin/llm-usage.csv", async (
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var usage = await readback.GetAdminLlmUsageAsync(cancellationToken);
    var csv = ArtifactReadbackService.ExportAdminLlmUsageCsv(usage);
    return Results.Text(
        csv,
        "text/csv; charset=utf-8",
        Encoding.UTF8,
        StatusCodes.Status200OK);
});

app.MapGet("/api/admin/llm-runs", async (
    int? limit,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    return Results.Ok(await readback.GetAdminLlmRunAuditAsync(limit ?? 100, cancellationToken));
});

app.MapGet("/api/admin/run-metrics", async (
    string? accountId,
    string? runType,
    int? limit,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    return Results.Ok(await readback.GetAdminRunMetricsAsync(accountId, runType, limit ?? 500, cancellationToken));
});

app.MapGet("/api/admin/game-type-match-failures", async (
    int? limit,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    return Results.Ok(await readback.GetAdminGameTypeMatchFailuresAsync(limit ?? 100, cancellationToken));
});

app.MapGet("/api/admin/game-type-match-records", async (
    int? limit,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    return Results.Ok(await readback.GetAdminGameTypeMatchRecordsAsync(limit ?? 100, cancellationToken));
});

app.MapGet("/api/admin/project-admin-review-queue", async (
    string? projectId,
    string? routeId,
    string? severity,
    string? status,
    int? minimumAgeMinutes,
    int? limit,
    HttpContext context,
    [FromServices] PhaseAMetadataStore metadataStore,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var normalizedStatus = status?.Trim() ?? "open";
    var normalizedSeverity = severity?.Trim() ?? "";
    if ((normalizedStatus.Length > 0 && !ProjectAdminReviewQueuePolicy.PersistedStatuses.Contains(normalizedStatus)) ||
        (normalizedSeverity.Length > 0 && normalizedSeverity is not ("P0" or "P1" or "P2")) ||
        minimumAgeMinutes is < 0 ||
        limit is < 1 or > 500)
    {
        return Results.BadRequest(new
        {
            code = "validation_failed",
            message = "Admin review queue filters are invalid.",
            details = new { operation = "list_project_admin_review_queue" },
            requestId = context.TraceIdentifier
        });
    }

    return Results.Ok(await metadataStore.ListProjectAdminReviewQueueForAdminAsync(
        new ProjectAdminReviewQueueQuery(
            normalizedStatus,
            projectId,
            routeId,
            normalizedSeverity,
            minimumAgeMinutes,
            limit ?? 100),
        cancellationToken));
});

app.MapPost("/api/admin/project-admin-review-queue/{entryId}/decision", async (
    string entryId,
    ProjectAdminReviewDecisionRequest request,
    HttpContext context,
    [FromServices] PhaseAMetadataStore metadataStore,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var result = await metadataStore.DecideProjectAdminReviewQueueEntryAsync(
        entryId,
        CurrentAccountId(context),
        request,
        cancellationToken);
    return result.Status switch
    {
        "updated" or "returned_existing" => Results.Ok(result.Entry),
        "not_found" => Results.NotFound(new
        {
            code = result.FailureCode,
            message = "Admin review queue entry not found.",
            requestId = context.TraceIdentifier
        }),
        "conflict" => Results.Conflict(new
        {
            code = result.FailureCode,
            message = "Admin review queue decision version conflict.",
            current = result.Entry,
            requestId = context.TraceIdentifier
        }),
        _ => Results.BadRequest(new
        {
            code = result.FailureCode ?? "validation_failed",
            message = "Admin review queue decision is invalid.",
            requestId = context.TraceIdentifier
        })
    };
});

app.MapGet("/api/admin/project-diagnostic-spool", async (
    string? triageStatus,
    string? accountId,
    string? projectId,
    string? routeId,
    string? failureFamily,
    string? severity,
    int? limit,
    HttpContext context,
    [FromServices] PhaseAMetadataStore metadataStore,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    return Results.Ok(await metadataStore.ListProjectDiagnosticSpoolForAdminAsync(
        new ProjectDiagnosticSpoolQuery(triageStatus ?? "unresolved", accountId, projectId, routeId, failureFamily, severity, limit ?? 100),
        cancellationToken));
});

app.MapPost("/api/admin/project-diagnostic-spool/{diagnosticId}/triage", async (
    string diagnosticId,
    ProjectDiagnosticTriageRequest request,
    HttpContext context,
    [FromServices] PhaseAMetadataStore metadataStore,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var identity = CurrentIdentity(context);
    if (!identity.IsAdmin)
    {
        return AdminForbidden();
    }

    var result = await metadataStore.DecideProjectDiagnosticSpoolEntryAsync(
        diagnosticId,
        identity.AccountId,
        request.TriageStatus,
        request.TriageDecisionReason,
        request.ReplacementEvidenceRefsJson ?? "[]",
        cancellationToken);
    return result.Status switch
    {
        "updated" => Results.Ok(result),
        "not_found" => Results.NotFound(result),
        "invalid" => Results.BadRequest(result),
        _ => Results.Json(result, statusCode: StatusCodes.Status409Conflict)
    };
});

app.MapGet("/api/projects/{projectId}/diagnostics", async (
    string projectId,
    string? triageStatus,
    int? limit,
    HttpContext context,
    [FromServices] PhaseAMetadataStore metadataStore,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var accountId = CurrentAccountId(context);
    if (!await metadataStore.ProjectBelongsToAccountAsync(accountId, projectId, cancellationToken))
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var diagnostics = await metadataStore.ListProjectDiagnosticSpoolForAccountAsync(
        accountId,
        projectId,
        triageStatus ?? "unresolved",
        limit ?? 100,
        cancellationToken);
    return Results.Ok(diagnostics.Select(item => new
    {
        item.DiagnosticId,
        item.ProjectId,
        route = item.RouteId,
        item.FailureFamily,
        item.Severity,
        item.TriageStatus,
        item.UserSafeSummary,
        item.RedactionStatus,
        item.RetentionClass,
        item.CreatedUtc,
        item.UpdatedUtc,
        evidenceRefsJson = item.EvidenceRefsJson
    }));
});

app.MapGet("/api/admin/project-delete-tombstones", async (
    int? limit,
    HttpContext context,
    [FromServices] PhaseAMetadataStore metadataStore,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    return Results.Ok(await metadataStore.ListProjectDeleteTombstonesForAdminAsync(limit ?? 100, cancellationToken));
});

app.MapPost("/api/admin/projects/{projectId}/game-type-contract-snapshot/refresh", async (
    string projectId,
    HttpContext context,
    [FromServices] ProjectGameTypeMatchBackfillService gameTypeMatchBackfill,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var result = await gameTypeMatchBackfill.RefreshContractSnapshotAsync(projectId, cancellationToken);
    return result.Status == "succeeded"
        ? Results.Ok(result)
        : result.FailureCode switch
        {
            "project_not_found" => Results.NotFound(result),
            "game_type_not_matched" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
            _ => Results.BadRequest(result)
        };
});

app.MapGet("/api/projects/{projectId}/runs", async (
    string projectId,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    var result = await readback.GetProjectRunsForAccountAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
});

app.MapGet("/api/projects/{projectId}/ui-state", async (
    string projectId,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    var snapshot = await store.GetProjectUiStateAsync(CurrentAccountId(context), projectId, cancellationToken);
    return snapshot is null ? Results.NotFound(new { error = "project_ui_state_not_found" }) : Results.Ok(new
    {
        snapshot.AccountId,
        snapshot.ProjectId,
        stateJson = snapshot.StateJson,
        snapshot.UpdatedUtc
    });
});

app.MapPost("/api/projects/{projectId}/ui-state", async (
    string projectId,
    JsonElement payload,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    await store.UpsertProjectUiStateAsync(CurrentAccountId(context), projectId, payload.GetRawText(), cancellationToken);
    return Results.Ok(new { projectId, updated = true });
});

app.MapPost("/api/projects/{projectId}/packages", async (
    string projectId,
    HttpContext context,
    [FromServices] ProjectPackageService packages,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "preview_package") is { } phaseGate)
    {
        return phaseGate;
    }
    try
    {
        var identity = CurrentIdentity(context);
        var credentialHash = PhaseAAuth.HashTokenForStorage(PhaseAAuth.ReadBearerOrHeaderToken(context.Request)!);
        var requestContext = RequestContext.FromIdentity(identity, identity.Username, credentialHash, context.TraceIdentifier);
        var result = await packages.CreatePackageAsync(CurrentAccountId(context), projectId, cancellationToken, requestContext);
        return result.Status == "succeeded"
            ? Results.Ok(result)
            : IterationPlanRejected(context, "preview_package_rejected", result.FailureCode ?? "Package creation was rejected.", result.FailureCode ?? result.Status, StatusCodes.Status400BadRequest, result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
});

app.MapGet("/api/projects/{projectId}/packages", async (
    string projectId,
    HttpContext context,
    [FromServices] ProjectPackageService packages,
    CancellationToken cancellationToken) =>
{
    var result = await packages.ListPackagesAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/gdd", async (
    string projectId,
    GameDesignDocumentRequest request,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    [FromServices] ProjectChatHistoryService chatHistory,
    [FromServices] ProjectPackageDownloadTicketService tickets,
    CancellationToken cancellationToken) =>
{
    try
    {
        var accountId = CurrentAccountId(context);
        var result = await gdd.CreateAsync(accountId, projectId, request, cancellationToken);
        if (result.Status == "succeeded")
        {
            var outlineUrl = $"/gdd-outline?projectId={Uri.EscapeDataString(projectId)}";
            var chatSummary = $"{result.Summary}\n\n\u67e5\u9605\u7b56\u5212\u5927\u7eb2\uff1a{outlineUrl}";
            await chatHistory.AppendAsync(accountId, projectId, "user", request.Message, "gdd-request", cancellationToken);
            await chatHistory.AppendAsync(accountId, projectId, "assistant", chatSummary, "gdd-result", cancellationToken);
            return Results.Ok(new
            {
                result.ProjectId,
                result.RunId,
                result.Status,
                result.RelativePath,
                DownloadUrl = outlineUrl,
                result.Artifacts,
                result.FailureCode,
                result.Summary
            });
        }

        if (result.FailureCode == "gdd_already_exists")
        {
            return Results.Conflict(result);
        }

        var failureSummary = string.IsNullOrWhiteSpace(result.Summary)
            ? "\u521b\u5efa\u7b56\u5212\u5927\u7eb2\u5931\u8d25\u3002"
            : result.Summary;
        await chatHistory.AppendAsync(accountId, projectId, "user", request.Message, "gdd-request", cancellationToken);
        await chatHistory.AppendAsync(accountId, projectId, "assistant", failureSummary, "gdd-result", cancellationToken);
        return Results.BadRequest(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPost("/api/projects/{projectId}/gdd/question-form", async (
    string projectId,
    GameDesignQuestionFormRequest request,
    HttpContext context,
    [FromServices] GameDesignQuestionFormService questionForms,
    CancellationToken cancellationToken) =>
{
    var result = await questionForms.CreateAsync(CurrentAccountId(context), projectId, request, cancellationToken);
    if (result is null)
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    return result.Status == "rate_limited"
        ? Results.Json(result, statusCode: StatusCodes.Status429TooManyRequests)
        : Results.Ok(result);
});

app.MapGet("/api/projects/{projectId}/gdd/question-form/restore-latest", async (
    string projectId,
    HttpContext context,
    [FromServices] GameDesignQuestionFormRestoreService restore,
    CancellationToken cancellationToken) =>
{
    var result = await restore.ReadLatestAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/gdd/scene-route", async (
    string projectId,
    GameDesignSceneRouteDraftRequest request,
    HttpContext context,
    [FromServices] GameDesignSceneRouteService sceneRoutes,
    CancellationToken cancellationToken) =>
{
    var result = await sceneRoutes.CreateAsync(CurrentAccountId(context), projectId, request, cancellationToken);
    if (result is null)
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    return result.Status == "rate_limited"
        ? Results.Json(result, statusCode: StatusCodes.Status429TooManyRequests)
        : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/gdd/scene-route/confirm", async (
    string projectId,
    GameDesignSceneRouteDraftRequest request,
    HttpContext context,
    [FromServices] GameDesignSceneRouteService sceneRoutes,
    [FromServices] GddToModulePhase1StateService phase1State,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var accountId = CurrentAccountId(context);
    var sceneRoute = request.SceneRoute;
    if (sceneRoute is null)
    {
        var draft = await sceneRoutes.CreateAsync(accountId, projectId, request, cancellationToken);
        if (draft is null)
        {
            return Results.NotFound(new { error = "project_not_found" });
        }

        if (draft.Status == "rate_limited")
        {
            return Results.Json(draft, statusCode: StatusCodes.Status429TooManyRequests);
        }

        sceneRoute = draft.SceneRoute;
    }

    var result = await phase1State.ConfirmSceneRouteAsync(accountId, projectId, sceneRoute, cancellationToken);
    if (result is null)
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    return result.Status == "confirmed"
        ? Results.Ok(result)
        : Results.Json(result, statusCode: StatusCodes.Status422UnprocessableEntity);
});

app.MapGet("/api/projects/{projectId}/gdd/scene-route/latest", async (
    string projectId,
    HttpContext context,
    [FromServices] GddToModulePhase1StateService phase1State,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await phase1State.GetSceneRouteAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "scene_route_not_found" }) : Results.Ok(result);
});

app.MapGet("/api/projects/{projectId}/gdd", async (
    string projectId,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    var result = await gdd.ReadAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "gdd_not_found" })
        : Results.Ok(new
        {
            fileName = result.FileName,
            relativePath = result.RelativePath,
            sizeBytes = result.SizeBytes,
            lastUpdatedUtc = result.LastUpdatedUtc,
            downloadUrl = $"/api/projects/{projectId}/gdd/download"
        });
});

app.MapPost("/api/projects/{projectId}/gdd/document/generate", async (
    string projectId,
    GameDesignDocumentRequest request,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    [FromServices] GddToModulePhase1StateService phase1State,
    [FromServices] ProjectChatHistoryService chatHistory,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    try
    {
        var accountId = CurrentAccountId(context);
        if (request.SceneRoute is not null)
        {
            var confirmation = await phase1State.ConfirmSceneRouteAsync(accountId, projectId, request.SceneRoute, cancellationToken);
            if (confirmation is null)
            {
                return Results.NotFound(new { error = "project_not_found" });
            }

            if (confirmation.Status != "confirmed")
            {
                return Results.Json(confirmation, statusCode: StatusCodes.Status422UnprocessableEntity);
            }
        }

        var existingState = await phase1State.GetGddDocumentStateAsync(accountId, projectId, cancellationToken);
        var requiresAuthorityRecovery = existingState?.BlockingIssues.Any(issue =>
            string.Equals(issue.DomainCode, "gdd_document_source_boundary_invalid", StringComparison.Ordinal)) == true;
        var result = requiresAuthorityRecovery
            ? await gdd.CreateForAuthorityRecoveryAsync(accountId, projectId, request, cancellationToken)
            : await gdd.CreateAsync(accountId, projectId, request, cancellationToken);
        if (result.Status == "succeeded")
        {
            var state = await phase1State.RecordGeneratedGddAsync(accountId, projectId, result.RunId, cancellationToken);
            if (state is null)
            {
                return Results.NotFound(new { error = "project_not_found" });
            }

            return state.Status == "ready"
                ? Results.Ok(new
                {
                    state.OperationStatus,
                    result.ProjectId,
                    result.RunId,
                    state.Status,
                    state.GeneratedGddHash,
                    state.SceneRouteRecordedGeneratedGddHash,
                    result.RelativePath,
                    result.Artifacts,
                    result.Summary,
                    state.EvidenceRefs
                })
                : Results.Json(state, statusCode: StatusCodes.Status409Conflict);
        }

        return result.FailureCode == "gdd_already_exists"
            ? Results.Conflict(new
            {
                operationStatus = "blocked",
                result.ProjectId,
                status = "blocked",
                result.FailureCode,
                result.Summary,
                recoveryAction = "review_or_delete_existing_gdd"
            })
            : Results.BadRequest(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapGet("/api/projects/{projectId}/gdd/document/status", async (
    string projectId,
    HttpContext context,
    [FromServices] GddToModulePhase1StateService phase1State,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await phase1State.GetGddDocumentStateAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "gdd_document_not_found" }) : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/gdd/requirements-map", async (
    string projectId,
    GameDesignRequirementMapRequest request,
    HttpContext context,
    [FromServices] GameDesignRequirementMapService requirementMaps,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await requirementMaps.CreateAsync(CurrentAccountId(context), projectId, request, cancellationToken);
    return result.Status switch
    {
        "project_not_found" => Results.NotFound(new { error = "project_not_found" }),
        "ready" or "needs_review" => Results.Ok(result),
        "blocked" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
        _ => Results.Json(result, statusCode: StatusCodes.Status422UnprocessableEntity)
    };
});

app.MapGet("/api/projects/{projectId}/gdd/requirements-map/latest", async (
    string projectId,
    HttpContext context,
    [FromServices] GameDesignRequirementMapService requirementMaps,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await requirementMaps.GetLatestAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "requirement_map_not_found" }) : Results.Ok(result);
});

app.MapGet("/api/projects/{projectId}/gdd/outline", async (
    string projectId,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    var result = await gdd.ReadOutlineAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "gdd_outline_not_found" }) : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/gdd/outline/export", async (
    string projectId,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    var result = await gdd.ExportOutlineMarkdownAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "gdd_outline_not_found" })
        : Results.Ok(new
        {
            result.FileName,
            result.RelativePath,
            result.SizeBytes,
            result.LastUpdatedUtc,
            downloadPageUrl = $"/downloads?projectId={Uri.EscapeDataString(projectId)}"
        });
});

app.MapDelete("/api/projects/{projectId}/gdd/outline", async (
    string projectId,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    var result = await gdd.DeleteOutlineAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "project_not_found" })
        : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/gdd/outline/sections/complete-missing", async (
    string projectId,
    GameDesignOutlineCompleteAllRequest request,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await gdd.CompleteMissingSectionsAsync(
            CurrentAccountId(context),
            projectId,
            request,
            cancellationToken);
        return result.Status is "queued" ? Results.Accepted($"/runs?projectId={Uri.EscapeDataString(projectId)}", result)
            : result.Status is "succeeded" or "already_complete" ? Results.Ok(result)
            : Results.BadRequest(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPost("/api/projects/{projectId}/gdd/outline/sections/add", async (
    string projectId,
    GameDesignOutlineAddSectionRequest request,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await gdd.AddSectionAsync(
            CurrentAccountId(context),
            projectId,
            request,
            cancellationToken);
        return result.Status == "succeeded" ? Results.Ok(result) : Results.BadRequest(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPost("/api/projects/{projectId}/gdd/outline/sections/{sectionId}", async (
    string projectId,
    string sectionId,
    GameDesignOutlineSectionRequest request,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await gdd.GenerateSectionAsync(
            CurrentAccountId(context),
            projectId,
            request with { SectionId = sectionId },
            cancellationToken);
        return result.Status == "succeeded" ? Results.Ok(result) : Results.BadRequest(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPatch("/api/projects/{projectId}/gdd/outline/sections/{sectionId}", async (
    string projectId,
    string sectionId,
    GameDesignOutlineSectionSaveRequest request,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await gdd.SaveSectionAsync(
            CurrentAccountId(context),
            projectId,
            request with { SectionId = sectionId },
            cancellationToken);
        return result is null ? Results.NotFound(new { error = "gdd_outline_section_not_found" }) : Results.Ok(result);
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapGet("/api/projects/{projectId}/gdd/download", async (
    string projectId,
    HttpContext context,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    var result = await gdd.ReadAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "gdd_not_found" })
        : Results.File(result.Content, result.ContentType, result.FileName);
});

app.MapPost("/api/projects/{projectId}/gdd/download-ticket", async (
    string projectId,
    HttpContext context,
    [FromServices] ProjectPackageDownloadTicketService tickets,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    if (!await store.ProjectBelongsToAccountAsync(CurrentAccountId(context), projectId, cancellationToken))
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var accountId = CurrentAccountId(context);
    return Results.Ok(new
    {
        downloadUrl = $"/projects/{projectId}/gdd/GDD.md?ticket={Uri.EscapeDataString(tickets.CreateTicket(accountId, projectId, "GDD.md"))}"
    });
});

app.MapGet("/projects/{projectId}/gdd/GDD.md", async (
    string projectId,
    HttpRequest request,
    [FromServices] ProjectPackageDownloadTicketService tickets,
    [FromServices] PhaseAMetadataStore store,
    [FromServices] GameDesignDocumentService gdd,
    CancellationToken cancellationToken) =>
{
    var accountId = await store.GetProjectAccountForAuthorizationAsync(projectId, cancellationToken);
    if (accountId is null)
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var ticket = request.Query["ticket"].FirstOrDefault();
    if (!tickets.IsValid(ticket, accountId, projectId, "GDD.md"))
    {
        return Results.Unauthorized();
    }

    using var ticketRead=tickets.BeginRead(ticket,accountId,projectId,"GDD.md");
    var result = await gdd.ReadAsync(accountId, projectId, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "gdd_not_found" })
        : Results.File(result.Content, result.ContentType, result.FileName);
});

app.MapGet("/api/projects/{projectId}/asset-inventory", async (
    string projectId,
    string? model,
    bool? judge,
    bool? force,
    HttpContext context,
    [FromServices] ProjectAssetInventoryService assets,
    CancellationToken cancellationToken) =>
{
    var result = await assets.GetInventoryAsync(CurrentAccountId(context), projectId, judge == true, model, force == true, cancellationToken);
    return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
});

app.MapGet("/api/projects/{projectId}/asset-preview", async (
    string projectId,
    string resource,
    HttpContext context,
    [FromServices] ProjectAssetInventoryService assets,
    CancellationToken cancellationToken) =>
{
    var result = await assets.ReadPreviewAsync(CurrentAccountId(context), projectId, resource, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "asset_preview_not_found" })
        : Results.File(result.Content, result.ContentType, result.FileName);
});

app.MapPost("/api/projects/{projectId}/asset-preview-ticket", async (
    string projectId,
    AssetPreviewTicketRequest request,
    HttpContext context,
    [FromServices] ProjectAssetPreviewTicketService tickets,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    if (string.IsNullOrWhiteSpace(request.ResourcePath))
    {
        return Results.BadRequest(new { error = "resource_path_required" });
    }

    if (!await store.ProjectBelongsToAccountAsync(CurrentAccountId(context), projectId, cancellationToken))
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    return Results.Ok(new
    {
        previewUrl = $"/projects/{projectId}/asset-preview?resource={Uri.EscapeDataString(request.ResourcePath)}&ticket={Uri.EscapeDataString(tickets.CreateTicket(CurrentAccountId(context), projectId, request.ResourcePath))}"
    });
});

app.MapGet("/api/projects/{projectId}/prototype-evidence", async (
    string projectId,
    string path,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    if (string.IsNullOrWhiteSpace(path))
    {
        return Results.BadRequest(new { error = "evidence_path_required" });
    }

    if (!path.Replace('\\', '/').StartsWith("logs/prototype-evidence/", StringComparison.Ordinal))
    {
        return Results.BadRequest(new { error = "evidence_path_not_allowed" });
    }

    var project = await store.GetProjectSnapshotAsync(projectId, cancellationToken);
    if (project is null || !string.Equals(project.AccountId, CurrentAccountId(context), StringComparison.Ordinal))
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var evidenceRoot = Path.GetFullPath(Path.Combine(project.RepoPath, "logs", "prototype-evidence"));
    var absolutePath = Path.GetFullPath(Path.Combine(project.RepoPath, path.Replace('/', Path.DirectorySeparatorChar)));
    if (!WorkspacePathPolicy.IsUnderRoot(project.RepoPath, absolutePath) ||
        !WorkspacePathPolicy.IsUnderRoot(evidenceRoot, absolutePath) ||
        !absolutePath.EndsWith($"{Path.DirectorySeparatorChar}evidence.json", StringComparison.OrdinalIgnoreCase) ||
        !File.Exists(absolutePath))
    {
        return Results.NotFound(new { error = "prototype_evidence_not_found" });
    }

    await using var stream = File.OpenRead(absolutePath);
    using var document = await JsonDocument.ParseAsync(stream, cancellationToken: cancellationToken);
    return Results.Json(document.RootElement.Clone());
});

app.MapGet("/api/projects/{projectId}/asset-library", async (
    string projectId,
    HttpContext context,
    [FromServices] ProjectAssetLibraryService library,
    CancellationToken cancellationToken) =>
{
    var result = await library.ReadAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/asset-library/generate", async (
    string projectId,
    ProjectAssetGenerationRunRequest request,
    HttpContext context,
    [FromServices] ProjectAssetLibraryService library,
    CancellationToken cancellationToken) =>
{
    if (request.Unit is null)
    {
        return Results.BadRequest(new { error = "asset_unit_required" });
    }

    try
    {
        var result = await library.GenerateAsync(CurrentAccountId(context), projectId, request, cancellationToken);
        return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (AssetGenerationConcurrencyLimitException ex)
    {
        return Results.Json(new { error = ex.FailureCode }, statusCode: StatusCodes.Status429TooManyRequests);
    }
    catch (InvalidOperationException ex) when (string.Equals(ex.Message, "Project runner is busy.", StringComparison.Ordinal))
    {
        return Results.Json(new { error = "project_busy" }, statusCode: StatusCodes.Status423Locked);
    }
});

app.MapPost("/api/projects/{projectId}/asset-library/import", async (
    string projectId,
    ProjectAssetImportRequest request,
    HttpContext context,
    [FromServices] ProjectAssetLibraryService library,
    CancellationToken cancellationToken) =>
{
    if (request.Unit is null)
    {
        return Results.BadRequest(new { error = "asset_unit_required" });
    }

    if (string.IsNullOrWhiteSpace(request.QueryOrUrl))
    {
        return Results.BadRequest(new { error = "asset_keyword_or_url_required" });
    }

    try
    {
        var result = await library.ImportAsync(CurrentAccountId(context), projectId, request, cancellationToken);
        return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (ArgumentException ex)
    {
        return Results.BadRequest(new { error = ex.Message });
    }
    catch (InvalidOperationException ex) when (string.Equals(ex.Message, "Project runner is busy.", StringComparison.Ordinal))
    {
        return Results.Json(new { error = "project_busy" }, statusCode: StatusCodes.Status423Locked);
    }
});

app.MapPost("/api/projects/{projectId}/asset-library/select", async (
    string projectId,
    ProjectAssetSelectionRequest request,
    HttpContext context,
    [FromServices] ProjectAssetLibraryService library,
    CancellationToken cancellationToken) =>
{
    if (string.IsNullOrWhiteSpace(request.UnitKey) || string.IsNullOrWhiteSpace(request.EntryId))
    {
        return Results.BadRequest(new { error = "asset_selection_required" });
    }

    try
    {
        var result = await library.SelectAsync(CurrentAccountId(context), projectId, request, cancellationToken);
        return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex) when (string.Equals(ex.Message, "Project runner is busy.", StringComparison.Ordinal))
    {
        return Results.Json(new { error = "project_busy" }, statusCode: StatusCodes.Status423Locked);
    }
});

app.MapGet("/projects/{projectId}/asset-preview", async (
    string projectId,
    string resource,
    HttpRequest request,
    [FromServices] ProjectAssetInventoryService assets,
    [FromServices] PhaseAMetadataStore store,
    [FromServices] ProjectAssetPreviewTicketService tickets,
    CancellationToken cancellationToken) =>
{
    var accountId = await store.GetProjectAccountForAuthorizationAsync(projectId, cancellationToken);
    if (accountId is null)
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var ticket = request.Query["ticket"].FirstOrDefault();
    if (!tickets.IsValid(ticket, accountId, projectId, resource))
    {
        return Results.Unauthorized();
    }

    using var ticketRead=tickets.BeginRead(ticket,accountId,projectId,resource);
    var result = await assets.ReadPreviewAsync(accountId, projectId, resource, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "asset_preview_not_found" })
        : Results.File(result.Content, result.ContentType, result.FileName);
});

app.MapGet("/projects/{projectId}/packages/{fileName}", async (
    string projectId,
    string fileName,
    HttpRequest request,
    [FromServices] ProjectPackageService packages,
    [FromServices] PhaseAMetadataStore store,
    [FromServices] ProjectPackageDownloadTicketService tickets,
    CancellationToken cancellationToken) =>
{
    var accountId = await store.GetProjectAccountForAuthorizationAsync(projectId, cancellationToken);
    if (accountId is null)
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var ticket = request.Query["ticket"].FirstOrDefault();
    if (!tickets.IsValid(ticket, accountId, projectId, fileName))
    {
        return Results.Unauthorized();
    }

    using var ticketRead=tickets.BeginRead(ticket,accountId,projectId,fileName);
    var result = await packages.ReadPackageAsync(accountId, projectId, fileName, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "project_package_not_found" })
        : Results.File(result.Content, result.ContentType, result.FileName);
});

app.MapPost("/api/projects/{projectId}/packages/{fileName}/restore", async (
    string projectId, string fileName, ProjectPackageRestoreRequest request, HttpContext context,
    [FromServices] ProjectPackageRestoreService restores, CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var identity = CurrentIdentity(context);
    var credentialHash = PhaseAAuth.HashTokenForStorage(PhaseAAuth.ReadBearerOrHeaderToken(context.Request)!);
    var requestContext = RequestContext.FromIdentity(identity, identity.Username, credentialHash, context.TraceIdentifier);
    var result = await restores.AdmitAsync(requestContext, projectId, fileName, request.OperationKey, cancellationToken);
    if (result.OperationId is not null)
        return Results.Accepted($"/api/runs/{result.OperationId}", new
        {
            operationId = result.OperationId, evidencePointer = $"/api/runs/{result.OperationId}"
        });
    var status = result.FailureCode switch
    {
        "project_not_found" or "package_not_found" => 404,
        "project_busy" => 423,
        "package_snapshot_unavailable" or "workspace_isolation_unavailable" => 409,
        _ => 400
    };
    return Results.Json(new { code = result.FailureCode, message = "Project version restore was not admitted.",
        requestId = context.TraceIdentifier }, statusCode: status);
});

app.MapPost("/api/projects/{projectId}/packages/{fileName}/download-ticket", async (
    string projectId,
    string fileName,
    HttpContext context,
    [FromServices] ProjectPackageDownloadTicketService tickets,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    if (!await store.ProjectBelongsToAccountAsync(CurrentAccountId(context), projectId, cancellationToken))
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var accountId = CurrentAccountId(context);
    return Results.Ok(new
    {
        downloadUrl = $"/projects/{projectId}/packages/{Uri.EscapeDataString(fileName)}?ticket={Uri.EscapeDataString(tickets.CreateTicket(accountId, projectId, fileName))}"
    });
});

app.MapPost("/api/projects/{projectId}/packages/{fileName}/web-preview", async (
    string projectId,
    string fileName,
    HttpContext context,
    [FromServices] ProjectWebPreviewService previews,
    CancellationToken cancellationToken) =>
{
    var accountId = CurrentAccountId(context);
    var queued = await previews.QueuePreviewAsync(accountId, projectId, fileName, cancellationToken);
    if (!string.Equals(queued.Status, "queued", StringComparison.Ordinal))
    {
        var statusCode = queued.FailureCode switch
        {
            "project_not_found" or "package_not_found" => StatusCodes.Status404NotFound,
            "project_busy" => StatusCodes.Status423Locked,
            "user_web_preview_concurrency_limit_exceeded" => StatusCodes.Status429TooManyRequests,
            _ => StatusCodes.Status400BadRequest
        };
        return Results.Json(new
        {
            status = "failed",
            failureCode = queued.FailureCode
        }, statusCode: statusCode);
    }

    _ = SchedulerOwnedWork.Run(async () =>
    {
        try
        {
            await previews.GenerateQueuedPreviewAsync(accountId, projectId, fileName, queued.RunId, CancellationToken.None);
        }
        catch (OperationCanceledException)
        {
            app.Logger.LogInformation(
                "Web preview generation was cancelled. RunId={RunId} ProjectId={ProjectId} FileName={FileName}",
                queued.RunId,
                projectId,
                fileName);
        }
        catch (Exception ex)
        {
            app.Logger.LogError(
                ex,
                "Web preview generation failed unexpectedly. RunId={RunId} ProjectId={ProjectId} FileName={FileName}",
                queued.RunId,
                projectId,
                fileName);
            await previews.RecordUnexpectedPreviewFailureAsync(queued.RunId, fileName, ex, CancellationToken.None);
        }
    }, CancellationToken.None);

    await Task.CompletedTask;
    return Results.Accepted($"/api/projects/{projectId}/packages", new
    {
        status = "queued",
        runId = queued.RunId,
        projectId,
        fileName
    });
});

app.MapGet("/api/system/godot3-web-preview-health", async (
    [FromServices] ProjectWebPreviewService previews,
    CancellationToken cancellationToken) =>
{
    var health = await previews.GetGodot3HealthAsync(cancellationToken);
    return health.Status == "healthy" ? Results.Ok(health) : Results.Problem(
        title: "Godot3 web preview environment is not healthy.",
        statusCode: StatusCodes.Status503ServiceUnavailable,
        extensions: new Dictionary<string, object?>
        {
            ["health"] = health
        });
});

app.MapMethods("/projects/{projectId}/web-previews/{previewId}", ["GET", "HEAD"], async (
    string projectId,
    string previewId,
    HttpContext context,
    [FromServices] ProjectWebPreviewService previews,
    CancellationToken cancellationToken) =>
{
    var result = await previews.ReadPreviewAsync(projectId, previewId, "index.html", cancellationToken);
    ApplyWebPreviewCachePolicy(context, result);
    return result is null
        ? WebPreviewNotFound(context)
        : Results.File(result.FilePath, result.ContentType, enableRangeProcessing: true);
});

app.MapMethods("/projects/{projectId}/web-previews/{previewId}/{**previewPath}", ["GET", "HEAD"], async (
    string projectId,
    string previewId,
    string? previewPath,
    HttpContext context,
    [FromServices] ProjectWebPreviewService previews,
    CancellationToken cancellationToken) =>
{
    var result = await previews.ReadPreviewAsync(projectId, previewId, previewPath, cancellationToken);
    ApplyWebPreviewCachePolicy(context, result);
    return result is null
        ? WebPreviewNotFound(context)
        : Results.File(result.FilePath, result.ContentType, enableRangeProcessing: true);
});

app.MapGet("/downloads", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderDownloads(), "text/html; charset=utf-8");
});

app.MapGet("/assets", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderAssets(), "text/html; charset=utf-8");
});

app.MapGet("/admin/llm-usage", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderAdminLlmUsage(), "text/html; charset=utf-8");
});

app.MapGet("/admin/run-duration-metrics", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderAdminRunDurationMetrics(), "text/html; charset=utf-8");
});

app.MapGet("/admin/chat-average-metrics", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderAdminChatAverageMetrics(), "text/html; charset=utf-8");
});

app.MapGet("/admin/project-purge", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderAdminProjectPurge(), "text/html; charset=utf-8");
});

app.MapGet("/admin/game-type-match-failures", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderAdminGameTypeMatchFailures(), "text/html; charset=utf-8");
});

app.MapGet("/admin/game-type-match-records", (
    [FromServices] BrowserUiRenderer ui) =>
{
    return Results.Content(ui.RenderAdminGameTypeMatchFailures(), "text/html; charset=utf-8");
});

app.MapGet("/projects/{projectId}", async (
    string projectId,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    [FromServices] BrowserUiRenderer ui,
    CancellationToken cancellationToken) =>
{
    var result = await readback.GetProjectRunsForAccountAsync(CurrentAccountId(context), projectId, cancellationToken);
    if (result is null)
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    return Results.Content(ui.RenderProject(result.Project, result.Runs), "text/html; charset=utf-8");
});

app.MapGet("/api/runs/{runId}", async (
    string runId,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    var run = await readback.GetRunForAccountAsync(CurrentAccountId(context), runId, cancellationToken);
    if (run is null)
    {
        return Results.NotFound(new { error = "run_not_found" });
    }

    var artifacts = await readback.ListArtifactsForRunAsync(runId, cancellationToken);
    return Results.Ok(new { run, artifacts });
});

app.MapGet("/runs/{runId}", async (
    string runId,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    [FromServices] BrowserUiRenderer ui,
    CancellationToken cancellationToken) =>
{
    var run = await readback.GetRunForAccountAsync(CurrentAccountId(context), runId, cancellationToken);
    if (run is null)
    {
        return Results.NotFound(new { error = "run_not_found" });
    }

    var artifacts = await readback.ListArtifactsForRunAsync(runId, cancellationToken);
    return Results.Content(ui.RenderRun(run, artifacts), "text/html; charset=utf-8");
});

app.MapGet("/api/artifacts/{artifactId}", async (
    string artifactId,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    var artifact = await readback.ReadArtifactForAccountAsync(CurrentAccountId(context), artifactId, cancellationToken);
    return artifact is null ? Results.NotFound(new { error = "artifact_not_found" }) : Results.Ok(artifact);
});

app.MapGet("/artifacts/{artifactId}", async (
    string artifactId,
    HttpContext context,
    [FromServices] ArtifactReadbackService readback,
    CancellationToken cancellationToken) =>
{
    var artifact = await readback.ReadArtifactForAccountAsync(CurrentAccountId(context), artifactId, cancellationToken);
    if (artifact is null)
    {
        return Results.NotFound(new { error = "artifact_not_found" });
    }

    return Results.Content(artifact.Content, artifact.ContentType);
});

app.MapGet("/project-health/latest.html", (
    [FromServices] ArtifactReadbackService readback) =>
{
    var artifact = readback.ReadProjectHealth("logs/ci/project-health/latest.html");
    return artifact is null ? Results.NotFound(new { error = "project_health_not_found" }) : Results.Content(artifact.Content, artifact.ContentType);
});

app.MapGet("/project-health/latest.json", (
    [FromServices] ArtifactReadbackService readback) =>
{
    var artifact = readback.ReadProjectHealth("logs/ci/project-health/latest.json");
    return artifact is null ? Results.NotFound(new { error = "project_health_not_found" }) : Results.Content(artifact.Content, "application/json; charset=utf-8");
});

app.MapGet("/api/admin/llm-binding", async (
    HttpContext context,
    [FromServices] LlmBindingService llmBinding,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var binding = await llmBinding.GetAsync(adminAccountId, cancellationToken);
    return binding is null ? Results.NotFound(new { error = "llm_binding_not_found" }) : Results.Ok(binding);
});

app.MapGet("/api/account/llm-binding", async (
    HttpContext context,
    [FromServices] LlmBindingService llmBinding,
    CancellationToken cancellationToken) =>
{
    var binding = await llmBinding.GetAsync(CurrentAccountId(context), cancellationToken);
    return binding is null ? Results.NotFound(new { error = "llm_binding_not_found" }) : Results.Ok(binding);
});

app.MapPost("/api/admin/llm-binding", async (
    LlmBindingRequest request,
    HttpContext context,
    [FromServices] LlmBindingService llmBinding,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var result = await llmBinding.BindAsync(adminAccountId, request, cancellationToken);
    return result.Succeeded ? Results.Ok(result.Binding) : Results.BadRequest(result);
});

app.MapPost("/api/account/llm-binding", async (
    LlmBindingRequest request,
    HttpContext context,
    [FromServices] LlmBindingService llmBinding,
    CancellationToken cancellationToken) =>
{
    var result = await llmBinding.BindAsync(CurrentAccountId(context), request, cancellationToken);
    return result.Succeeded ? Results.Ok(result.Binding) : Results.BadRequest(result);
});

app.MapGet("/api/admin/aicodemirror-keys", async (
    HttpContext context,
    [FromServices] AiCodeMirrorKeyPoolService keyPool,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    return Results.Ok(new { keys = await keyPool.ListAsync(cancellationToken) });
});

app.MapGet("/api/admin/aicodemirror-keys/template.csv", (
    HttpContext context) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var csv = "key_name,api_key,description,valid_days\r\nuser-key-001,sk-your-aicodemirror-key,optional description,30\r\nuser-key-002,sk-your-aicodemirror-key-2,,\r\n";
    return Results.File(Encoding.UTF8.GetBytes(csv), "text/csv; charset=utf-8", "aicodemirror-key-template.csv");
});

app.MapPost("/api/admin/aicodemirror-keys", async (
    AiCodeMirrorKeyImportRequest request,
    HttpContext context,
    [FromServices] AiCodeMirrorKeyPoolService keyPool,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var result = await keyPool.ImportAsync(request, cancellationToken);
    return result is null ? Results.BadRequest(new { error = "key_name_required" }) : Results.Ok(result);
});

app.MapPost("/api/admin/aicodemirror-keys/import-csv", async (
    HttpRequest request,
    HttpContext context,
    [FromServices] AiCodeMirrorKeyPoolService keyPool,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    using var reader = new StreamReader(request.Body, Encoding.UTF8, detectEncodingFromByteOrderMarks: true, leaveOpen: false);
    var csv = await reader.ReadToEndAsync(cancellationToken);
    var result = await keyPool.ImportCsvAsync(csv, cancellationToken);
    return result.Errors.Count == 0 ? Results.Ok(result) : Results.Json(result, statusCode: StatusCodes.Status207MultiStatus);
});

app.MapPost("/api/admin/aicodemirror-keys/assign", async (
    AiCodeMirrorKeyAssignRequest request,
    HttpContext context,
    [FromServices] AiCodeMirrorKeyPoolService keyPool,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var result = await keyPool.AssignAsync(request, cancellationToken);
    return result.Succeeded ? Results.Ok(result) : Results.BadRequest(result);
});

app.MapPost("/api/admin/users", async (
    AdminCreateUserRequest request,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    [FromServices] PhaseAPlatformOptions platformOptions,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    if (string.IsNullOrWhiteSpace(request.Username))
    {
        return Results.BadRequest(new { error = "username_required" });
    }

    var projectLimit = request.ProjectLimit ?? platformOptions.HostedProjectLimit;
    if (projectLimit < 1)
    {
        return Results.BadRequest(new { error = "invalid_project_limit" });
    }

    try
    {
        var result = await store.CreateUserAccountAsync(request.Username, projectLimit, request.ValidDays, request.SpendLimitCny, requireAiCodeMirrorKey: true, cancellationToken);
        await store.RecordAdminAccountAuditEventAsync(
            CurrentAccountId(context),
            "user_created",
            result.AccountId,
            new
            {
                username = result.Username,
                project_limit = result.ProjectLimit,
                valid_until_utc = result.ValidUntilUtc,
                spend_limit_cny = result.SpendLimitCny,
                aicodemirror_key_name = result.AiCodeMirrorKeyName
            },
            cancellationToken);
        return Results.Ok(result);
    }
    catch (InvalidOperationException ex) when (ex.Message == "node_binding_unavailable")
    {
        return BindingUnavailable(context, StatusCodes.Status503ServiceUnavailable);
    }
    catch (InvalidOperationException ex) when (ex.Message == "account_admission_closed")
    {
        return Results.Json(new { error = "account_admission_closed", code = "account_admission_closed",
            message = "This node is not accepting new accounts.", requestId = context.TraceIdentifier }, statusCode: 503);
    }
    catch (InvalidOperationException ex) when (ex.Message == "aicodemirror_key_pool_exhausted")
    {
        return Results.Conflict(new { error = "aicodemirror_key_pool_exhausted" });
    }
    catch (SqliteException ex) when (ex.SqliteErrorCode == 19)
    {
        return Results.Conflict(new { error = "username_already_exists" });
    }
});

app.MapPost("/api/admin/users/{accountId}/limits", async (
    string accountId,
    AdminUpdateUserLimitsRequest request,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    if (string.Equals(accountId, CurrentAccountId(context), StringComparison.Ordinal))
    {
        return Results.BadRequest(new { error = "cannot_modify_current_admin" });
    }

    if (request.ValidDays is < 0)
    {
        return Results.BadRequest(new { error = "invalid_valid_days" });
    }

    if (request.SpendLimitCny is < 0)
    {
        return Results.BadRequest(new { error = "invalid_spend_limit_cny" });
    }

    var updated = await store.UpdateUserLimitsAsync(accountId, request.ValidDays, request.SpendLimitCny, cancellationToken);
    if (updated)
    {
        await store.RecordAdminAccountAuditEventAsync(
            CurrentAccountId(context),
            "user_limits_updated",
            accountId,
            new { valid_days = request.ValidDays, spend_limit_cny = request.SpendLimitCny },
            cancellationToken);
    }

    return updated ? Results.Ok(new { accountId, validDays = request.ValidDays, spendLimitCny = request.SpendLimitCny }) : Results.NotFound(new { error = "user_not_found" });
});

app.MapGet("/api/admin/users", async (
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        await RecordRequestFailureDiagnosticAsync(
            context.RequestServices.GetRequiredService<PhaseAPlatformOptions>(),
            context,
            "forbidden",
            StatusCodes.Status403Forbidden);
        return Results.Json(new { error = "admin_required", requestId = context.TraceIdentifier }, statusCode: StatusCodes.Status403Forbidden);
    }

    var users = JsonSerializer.SerializeToNode(await store.ListAccountsAsync(cancellationToken),
        new JsonSerializerOptions(JsonSerializerDefaults.Web))!.AsArray();
    var requestContext = CurrentRequestContext(context);
    foreach (var user in users)
    {
        var accountId = user!["accountId"]!.GetValue<string>();
        var projection = await store.GetCurrentNodeProjectionAsync(requestContext, accountId, cancellationToken);
        user["homeNodeId"] = projection?.HomeNodeId;
    }
    return Results.Ok(new { users });
});

app.MapGet("/api/admin/projects", async (
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectNonAdministrator(context) is { } rejection) return rejection;
    return Results.Ok(new { projects = await store.ListAdminProjectSummariesAsync(cancellationToken) });
});

app.MapPost("/api/admin/projects/purge", async (
    AdminProjectPurgeRequest request,
    HttpContext context,
    [FromServices] ProjectCreationService projects,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var identity = CurrentIdentity(context);
    if (!identity.IsAdmin) return AdminForbidden();
    if (request.ProjectIds is null || request.ProjectIds.Count == 0)
        return Results.BadRequest(new { error = "project_ids_required" });
    try
    {
        var result = await projects.PurgeProjectsAsync(identity.AccountId, request.ProjectIds, request.Confirm, cancellationToken);
        return result.Status == "rejected" ? Results.BadRequest(result) : Results.Ok(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.BadRequest(new { error = ex.Message });
    }
});

app.MapPost("/api/admin/users/{accountId}/status", async (
    string accountId,
    AdminUpdateUserStatusRequest request,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var identity = CurrentIdentity(context);
    if (!identity.IsAdmin)
    {
        await store.RecordAdminAccountAuditEventAsync(
            identity.AccountId,
            request.Disabled ? "user_disabled" : "user_enabled",
            accountId,
            AdminLifecycleAuditMetadata(
                request.Disabled ? "user_disabled" : "user_enabled",
                accountId,
                "denied",
                "admin_required"),
            cancellationToken);
        return AdminForbidden();
    }

    if (string.Equals(accountId, CurrentAccountId(context), StringComparison.Ordinal))
    {
        return Results.BadRequest(new { error = "cannot_modify_current_admin" });
    }

    var updated = await store.SetUserDisabledAsync(accountId, request.Disabled, cancellationToken);
    if (updated)
    {
        await store.RecordAdminAccountAuditEventAsync(
            identity.AccountId,
            request.Disabled ? "user_disabled" : "user_enabled",
            accountId,
            AdminLifecycleAuditMetadata(
                request.Disabled ? "user_disabled" : "user_enabled",
                accountId,
                "authorized",
                "completed"),
            cancellationToken);
    }
    return updated ? Results.Ok(new { accountId, disabled = request.Disabled }) : Results.NotFound(new { error = "user_not_found" });
});

app.MapPost("/api/admin/users/{accountId}/rotate-token", async (
    string accountId,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var identity = CurrentIdentity(context);
    if (!identity.IsAdmin)
    {
        await store.RecordAdminAccountAuditEventAsync(
            identity.AccountId,
            "user_token_rotated",
            accountId,
            AdminLifecycleAuditMetadata("user_token_rotated", accountId, "denied", "admin_required"),
            cancellationToken);
        return AdminForbidden();
    }

    if (string.Equals(accountId, CurrentAccountId(context), StringComparison.Ordinal))
    {
        return Results.BadRequest(new { error = "cannot_rotate_current_admin" });
    }

    var result = await store.RotateUserTokenAsync(accountId, cancellationToken);
    if (result is not null)
    {
        await store.RecordAdminAccountAuditEventAsync(
            identity.AccountId,
            "user_token_rotated",
            accountId,
            AdminLifecycleAuditMetadata("user_token_rotated", accountId, "authorized", "completed"),
            cancellationToken);
    }
    return result is null ? Results.NotFound(new { error = "user_not_found" }) : Results.Ok(result);
});

app.MapGet("/api/admin/account-audit", async (
    int? limit,
    int? offset,
    string? action,
    string? targetAccountId,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var query = new AdminAccountAuditQuery(
        Math.Clamp(limit ?? 100, 1, 200),
        Math.Max(0, offset ?? 0),
        action,
        targetAccountId);
    return Results.Ok(new { events = await store.ListAdminAccountAuditEventsAsync(query, cancellationToken) });
});

app.MapGet("/api/admin/account-audit.csv", async (
    int? limit,
    int? offset,
    string? action,
    string? targetAccountId,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (!CurrentIdentity(context).IsAdmin)
    {
        return AdminForbidden();
    }

    var query = new AdminAccountAuditQuery(
        Math.Clamp(limit ?? 500, 1, 500),
        Math.Max(0, offset ?? 0),
        action,
        targetAccountId);
    var events = await store.ListAdminAccountAuditEventsAsync(query, cancellationToken);
    var csv = ArtifactReadbackService.ExportAdminAccountAuditCsv(events);
    return Results.Text(
        csv,
        "text/csv; charset=utf-8",
        Encoding.UTF8,
        StatusCodes.Status200OK);
});

app.MapPost("/api/projects/{projectId}/chat", async (
    string projectId,
    ChatRequest request,
    HttpContext context,
    [FromServices] ChatService chat,
    [FromServices] ProjectChatHistoryService chatHistory,
    CancellationToken cancellationToken) =>
{
    try
    {
        var accountId = CurrentAccountId(context);
        var result = await chat.SendAsync(accountId, projectId, request, cancellationToken);
        if (result.Status == "succeeded")
        {
            await chatHistory.AppendAsync(accountId, projectId, "user", request.Message, null, cancellationToken);
            await chatHistory.AppendAsync(accountId, projectId, "assistant", result.AssistantMessage, null, cancellationToken);
        }

        return result.Status switch
        {
            "succeeded" => Results.Ok(result),
            "llm_binding_required" => Results.Json(result, statusCode: StatusCodes.Status402PaymentRequired),
            "llm_token_unresolved" => Results.Json(result, statusCode: StatusCodes.Status424FailedDependency),
            "cancel" => Results.Json(result, statusCode: 499),
            "chat_concurrency_limit_exceeded" or "user_chat_concurrency_limit_exceeded" => Results.Json(result, statusCode: StatusCodes.Status429TooManyRequests),
            "missing_message" or "message_too_long" => Results.BadRequest(result),
            _ when result.FailureCode is "llm_run_stop_loss_exceeded" or "llm_daily_stop_loss_exceeded" => Results.Json(result, statusCode: StatusCodes.Status402PaymentRequired),
            _ => Results.BadRequest(result)
        };
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapGet("/api/projects/{projectId}/chat-history", async (
    string projectId,
    HttpContext context,
    [FromServices] ProjectChatHistoryService chatHistory,
    CancellationToken cancellationToken) =>
{
    var result = await chatHistory.ListAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
});

app.MapGet("/api/projects/{projectId}/workflow-route", async (
    string projectId,
    string? playtestFeedback,
    HttpContext context,
    [FromServices] ProjectWorkflowRouteService workflowRoute,
    [FromServices] ILoggerFactory loggerFactory,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    try
    {
        var result = await workflowRoute.QueryAsync(CurrentAccountId(context), projectId, playtestFeedback, cancellationToken);
        return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (Exception ex) when (ex is not UnauthorizedAccessException)
    {
        loggerFactory.CreateLogger("PhaseA.ProjectWorkflowRoute")
            .LogError(ex, "Unhandled project workflow route failure for {ProjectId}", projectId);
        return Results.Json(
            new
            {
                error = "workflow_route_failed",
                failureCode = "workflow_route_failed"
            },
            statusCode: StatusCodes.Status500InternalServerError);
    }
});

app.MapPost("/api/projects/{projectId}/workflow-route/intent", async (
    string projectId,
    ProjectWorkflowIntentRequest request,
    HttpContext context,
    [FromServices] ProjectWorkflowRouteService workflowRoute,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await workflowRoute.ClassifyIntentAsync(CurrentAccountId(context), projectId, request, cancellationToken);
    return result.Status == "project_not_found" ? Results.NotFound(result) : Results.Ok(result);
});

app.MapGet("/api/projects/{projectId}/workflow-recommendation", async (
    string projectId,
    string? playtestFeedback,
    HttpContext context,
    [FromServices] ProjectWorkflowRouteService workflowRoute,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await workflowRoute.QueryAsync(CurrentAccountId(context), projectId, playtestFeedback, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "project_not_found" })
        : Results.Ok(new
        {
            projectId = result.ProjectId,
            recommendedAction = result.WorkflowRecommendation?.RecommendedAction,
            result.WorkflowRecommendation?.AllowedActions,
            result.WorkflowRecommendation?.ForbiddenActions,
            result.WorkflowRecommendation?.BlockingIssues,
            result.WorkflowRecommendation?.StaleArtifacts,
            result.WorkflowRecommendation?.ActionDescriptorRef,
            descriptorHash = result.WorkflowRecommendation?.ActionDescriptorRef.DescriptorHash,
            result.WorkflowRecommendation?.Status,
            result.WorkflowRecommendation?.StatusReason,
            result.WorkflowRecommendation?.EvidenceRefs
        });
});

app.MapPost("/api/projects/{projectId}/prototype-contract/freeze", async (
    string projectId,
    PrototypeContractFreezeRequest request,
    HttpContext context,
    [FromServices] PrototypeContractFreezeService contracts,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await contracts.FreezeAsync(CurrentAccountId(context), projectId, request, cancellationToken);
    return result.Status switch
    {
        "project_not_found" => Results.NotFound(new { error = "project_not_found" }),
        "fresh" => Results.Ok(result),
        "blocked" or "stale" or "unknown" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
        _ => Results.BadRequest(result)
    };
});

app.MapGet("/api/projects/{projectId}/prototype-contract/status", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeContractFreezeService contracts,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await contracts.GetStatusAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "project_not_found" }) : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/iteration-plan", async (
    string projectId,
    PrototypeIterationPlanRequest request,
    HttpContext context,
    [FromServices] PrototypeIterationPlanService iterationPlans,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    try
    {
        var accountId = CurrentAccountId(context);
        var result = await iterationPlans.CreateAsync(accountId, projectId, request, cancellationToken);
        if (result.Status == "ready")
        {
            return Results.Ok(result);
        }

        var statusCode = result.Status switch
        {
            "blocked" or "requirement_map_missing" or "contract_stale" or "iteration_plan_update_blocked" or "prototype_recreation_required" => StatusCodes.Status409Conflict,
            "custom_route_required" => StatusCodes.Status422UnprocessableEntity,
            "llm_failed" => StatusCodes.Status503ServiceUnavailable,
            _ => StatusCodes.Status400BadRequest
        };
        var domainCode = result.Blockers?.FirstOrDefault()?.DomainCode ?? result.Status;
        return IterationPlanRejected(context, "iteration_plan_rejected", result.Summary, domainCode, statusCode, result);
    }
    catch (InvalidOperationException)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
    }
});

app.MapGet("/api/projects/{projectId}/iteration-plan/latest", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeIterationPlanService iterationPlans,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await iterationPlans.GetLatestAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "iteration_plan_not_found" }) : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/iteration-plan/confirm", async (
    string projectId,
    PrototypeIterationPlanConfirmationRequest request,
    HttpContext context,
    [FromServices] PrototypeIterationPlanService iterationPlans,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await iterationPlans.ConfirmAsync(CurrentAccountId(context), projectId, request, cancellationToken);
    if (result.Status == "confirmed")
    {
        return Results.Ok(result);
    }

    var statusCode = result.Status == "project_not_found"
        ? StatusCodes.Status404NotFound
        : StatusCodes.Status409Conflict;
    return IterationPlanRejected(context, "iteration_plan_confirmation_rejected", result.Summary, result.DomainCode, statusCode, result);
});

app.MapGet("/api/projects/{projectId}/iteration-plans", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeIterationPlanService iterationPlans,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await iterationPlans.ListAsync(CurrentAccountId(context), projectId, cancellationToken);
    return Results.Ok(new { rounds = result });
});

app.MapDelete("/api/projects/{projectId}/iteration-plan", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeIterationPlanService iterationPlans,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    try
    {
        var result = await iterationPlans.DeleteAsync(CurrentAccountId(context), projectId, cancellationToken);
        return result.Status == "blocked"
            ? IterationPlanRejected(context, "iteration_plan_delete_rejected", result.Summary, "iteration_plan_delete_blocked", StatusCodes.Status409Conflict)
            : Results.Ok(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
    }
});

app.MapDelete("/api/projects/{projectId}/iteration-plans/{sessionId}", async (
    string projectId,
    string sessionId,
    HttpContext context,
    [FromServices] PrototypeIterationPlanService iterationPlans,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    try
    {
        var result = await iterationPlans.DeleteSessionAsync(CurrentAccountId(context), projectId, sessionId, cancellationToken);
        return result.Status == "blocked"
            ? IterationPlanRejected(context, "iteration_plan_delete_rejected", result.Summary, "iteration_plan_delete_blocked", StatusCodes.Status409Conflict)
            : Results.Ok(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
    }
});

app.MapGet("/api/projects/{projectId}/gdd-milestone-steps/latest", async (
    string projectId,
    HttpContext context,
    [FromServices] GddMilestoneStepService milestoneSteps,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await milestoneSteps.GetOrCreateLatestAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null
        ? Results.NotFound(new { error = "project_not_found" })
        : result.Status == "gdd_not_found"
            ? Results.Json(result, statusCode: StatusCodes.Status404NotFound)
            : Results.Ok(result);
});

// Route-name compatibility only: older clients may call this alias, but execution keeps the current strict traceability gate.
app.MapPost("/api/projects/{projectId}/gdd-milestone-steps/current/iteration-plan", async (
    string projectId,
    JsonElement request,
    HttpContext context,
    [FromServices] GddMilestoneStepService milestoneSteps,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "execute_next_goal") is { } phaseGate)
    {
        return phaseGate;
    }
    _ = request;
    var result = await milestoneSteps.ExecuteCurrentStepStrictAsync(CurrentAccountId(context), projectId, cancellationToken);
    if (result is null)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
    }

    return result.Status is "completed" or "succeeded"
        ? Results.Ok(result)
        : result.Status == "gdd_not_found"
            ? IterationPlanRejected(context, "gdd_not_found", result.Summary, "gdd_not_found", StatusCodes.Status404NotFound, result)
            : IterationPlanRejected(context, "iteration_plan_execute_rejected", result.Summary, result.FailureCode ?? result.Status, StatusCodes.Status400BadRequest, result);
});

app.MapPost("/api/projects/{projectId}/gdd-milestone-steps/current/execute", async (
    string projectId,
    JsonElement request,
    HttpContext context,
    [FromServices] GddMilestoneStepService milestoneSteps,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "execute_next_goal") is { } phaseGate)
    {
        return phaseGate;
    }
    _ = request;
    var result = await milestoneSteps.ExecuteCurrentStepStrictAsync(CurrentAccountId(context), projectId, cancellationToken);
    if (result is null)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
    }

    return result.Status is "completed" or "succeeded"
        ? Results.Ok(result)
        : result.Status == "gdd_not_found"
            ? IterationPlanRejected(context, "gdd_not_found", result.Summary, "gdd_not_found", StatusCodes.Status404NotFound, result)
            : IterationPlanRejected(context, "iteration_plan_execute_rejected", result.Summary, result.FailureCode ?? result.Status, StatusCodes.Status400BadRequest, result);
});

app.MapPost("/api/projects/{projectId}/gdd-milestone-steps/new-round", async (
    string projectId,
    GddMilestoneNewRoundRequest request,
    HttpContext context,
    [FromServices] GddMilestoneStepService milestoneSteps,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await milestoneSteps.CreateNewRoundStepAsync(CurrentAccountId(context), projectId, request, cancellationToken);
    if (result is null)
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    return result.Status == "created"
        ? Results.Ok(result)
        : result.Status == "gdd_not_found"
            ? Results.Json(result, statusCode: StatusCodes.Status404NotFound)
            : Results.BadRequest(result);
});

app.MapPost("/api/projects/{projectId}/gdd-milestone-steps/{stepId}/confirm", async (
    string projectId,
    string stepId,
    GddMilestoneStepConfirmRequest request,
    HttpContext context,
    [FromServices] GddMilestoneStepService milestoneSteps,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var result = await milestoneSteps.ConfirmAsync(CurrentAccountId(context), projectId, stepId, request, cancellationToken);
    if (result is null)
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    return result.Status == "confirmed"
        ? Results.Ok(result)
        : result.Status == "gdd_not_found"
            ? Results.Json(result, statusCode: StatusCodes.Status404NotFound)
            : Results.BadRequest(result);
});

app.MapPost("/api/projects/{projectId}/gdd-milestone-steps/{stepId}/feedback-run", async (
    string projectId,
    string stepId,
    GddMilestoneStepFeedbackRequest request,
    HttpContext context,
    [FromServices] GddMilestoneStepService milestoneSteps,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "run_needs_fix") is { } phaseGate)
    {
        return phaseGate;
    }
    try
    {
        var result = await milestoneSteps.SubmitFeedbackStrictAsync(CurrentAccountId(context), projectId, stepId, request, cancellationToken);
        if (result is null)
        {
            return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
        }

        return result.Status is "completed" or "succeeded"
            ? Results.Ok(result)
            : result.Status == "gdd_not_found"
                ? IterationPlanRejected(context, "gdd_not_found", result.Summary, "gdd_not_found", StatusCodes.Status404NotFound, result)
                : IterationPlanRejected(context, "iteration_plan_repair_rejected", result.Summary, result.FailureCode ?? result.Status, StatusCodes.Status400BadRequest, result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
});

app.MapPost("/api/projects/{projectId}/iteration-plan/evaluate", async (
    string projectId,
    PrototypeIterationPlanEvaluationRequest request,
    HttpContext context,
    [FromServices] PrototypeIterationPlanService iterationPlans,
    [FromServices] PrototypeWorkflowService prototypeWorkflow,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    try
    {
        var accountId = CurrentAccountId(context);
        var progress = await prototypeWorkflow.GetProgressAsync(accountId, projectId, cancellationToken);
        var result = await iterationPlans.EvaluateWithRunAsync(accountId, projectId, progress, request.Model, cancellationToken);
        return Results.Ok(result);
    }
    catch (InvalidOperationException)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
    }
});

app.MapPost("/api/projects/{projectId}/iteration-plan/execute-next", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeIterationGoalService iterationGoals,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "execute_next_goal") is { } phaseGate)
    {
        return phaseGate;
    }
    try
    {
        var accountId = CurrentAccountId(context);
        var result = await iterationGoals.ExecuteNextAsync(accountId, projectId, cancellationToken);
        return result.Status == "completed"
            ? Results.Ok(result)
            : IterationPlanRejected(context, "iteration_plan_execute_rejected", result.Summary, result.Status, StatusCodes.Status400BadRequest, result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
    }
});

app.MapPost("/api/projects/{projectId}/ui-optimization", async (
    string projectId,
    PrototypeUiOptimizationRequest? request,
    HttpContext context,
    [FromServices] PrototypeUiOptimizationService uiOptimization,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "run_ui_closure") is { } phaseGate)
    {
        return phaseGate;
    }
    try
    {
        var result = await uiOptimization.RunAsync(CurrentAccountId(context), projectId, request, cancellationToken);
        return result.Status switch
        {
            "succeeded" => Results.Ok(result),
            "project_busy" or "iteration_plan_not_ready" or "iteration_plan_not_complete" or "prototype_skeleton_not_ready" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
            "project_not_found" => Results.NotFound(result),
            _ => Results.Json(result, statusCode: StatusCodes.Status500InternalServerError)
        };
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
});

app.MapPost("/api/projects/{projectId}/prototype-feedback-iterations", async (
    string projectId,
    PrototypeFeedbackRequest request,
    HttpContext context,
    [FromServices] PrototypeNeedsFixRouteService needsFixRoute,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "run_needs_fix") is { } phaseGate)
    {
        return phaseGate;
    }
    try
    {
        var accountId = CurrentAccountId(context);
        var result = await needsFixRoute.RunStrictAsync(
            accountId,
            projectId,
            new PrototypeNeedsFixRouteRequest(
                request.Feedback,
                request.Model,
                request.SkillActionId,
                request.GoalRepair?.GoalId,
                request.GoalRepair?.GoalIndex,
                request.SourceKind),
            cancellationToken);

        return result.Status is "completed" or "succeeded"
            ? Results.Ok(result)
            : IterationPlanRejected(context, "iteration_plan_repair_rejected", result.Summary, result.Status, StatusCodes.Status400BadRequest, result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
    }
});

app.MapPost("/api/projects/{projectId}/prototype-quick-fixes", (
    string projectId) =>
{
    return Results.Json(
        new { error = "quick_fix_direct_entry_disabled", message = "Quick fix is only available through the needs-fix route." },
        statusCode: StatusCodes.Status410Gone);
});

app.MapPost("/api/projects/{projectId}/needs-fix-route", async (
    string projectId,
    PrototypeNeedsFixRouteRequest request,
    HttpContext context,
    [FromServices] PrototypeNeedsFixRouteService needsFixRoute,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "run_needs_fix") is { } phaseGate)
    {
        return phaseGate;
    }
    try
    {
        var accountId = CurrentAccountId(context);
        var result = await needsFixRoute.RunStrictAsync(accountId, projectId, request, cancellationToken);

        return result.Status is "completed" or "succeeded"
            ? Results.Ok(result)
            : IterationPlanRejected(context, "iteration_plan_repair_rejected", result.Summary, result.Status, StatusCodes.Status400BadRequest, result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "project_not_found", StatusCodes.Status404NotFound);
    }
});

app.MapPost("/api/projects/{projectId}/repair-plan", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeRepairPlanService repairPlans,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "run_needs_fix") is { } phaseGate)
    {
        return phaseGate;
    }
    try
    {
        var accountId = CurrentAccountId(context);
        var result = await repairPlans.CreateAsync(accountId, projectId, cancellationToken);

        return result.Status == "ready"
            ? Results.Ok(result)
            : IterationPlanRejected(context, result.Status, result.Summary, "rejected", StatusCodes.Status409Conflict, result);
    }
    catch (InvalidOperationException)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "rejected", StatusCodes.Status404NotFound);
    }
});

app.MapGet("/api/projects/{projectId}/repair-plan/latest", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeRepairPlanService repairPlans,
    CancellationToken cancellationToken) =>
{
    var result = await repairPlans.GetLatestAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "repair_plan_not_found" }) : Results.Ok(result);
});

app.MapPost("/api/projects/{projectId}/repair-plan/execute-next", async (
    string projectId,
    PrototypeRepairStepExecutionRequest request,
    HttpContext context,
    [FromServices] PrototypeRepairPlanService repairPlans,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    if (RejectInactiveRouteAction(context, "run_needs_fix") is { } phaseGate)
    {
        return phaseGate;
    }
    try
    {
        var accountId = CurrentAccountId(context);
        var result = await repairPlans.ExecuteNextAsync(accountId, projectId, request, cancellationToken);

        return result.Status == "completed"
            ? Results.Ok(result)
            : IterationPlanRejected(context, result.Status, result.Summary, "rejected", StatusCodes.Status409Conflict, result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException)
    {
        return IterationPlanRejected(context, "project_not_found", "Project not found.", "rejected", StatusCodes.Status404NotFound);
    }
});

app.MapGet("/api/skill-actions", (
    HttpContext context,
    [FromServices] SkillActionService skillActions) =>
{
    var role = context.Items.TryGetValue("phasea.role", out var value) ? value?.ToString() ?? "user" : "user";
    return Results.Ok(new { actions = skillActions.ListAllowed(role) });
});

app.MapPost("/api/projects/{projectId}/skill-actions/{actionId}", async (
    string projectId,
    string actionId,
    SkillActionRunRequest request,
    HttpContext context,
    [FromServices] SkillActionService skillActions,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await skillActions.RunAsync(CurrentAccountId(context), projectId, actionId, request, cancellationToken);
        return result.Status switch
        {
            "succeeded" => Results.Ok(result),
            "skill_action_not_allowed" => Results.NotFound(result),
            _ => Results.BadRequest(result)
        };
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPost("/api/projects", async (
    JsonElement payload,
    HttpContext context,
    [FromServices] ProjectCreationService projects,
    [FromServices] ProjectInitializationService initialization,
    [FromServices] ILoggerFactory loggerFactory,
    CancellationToken cancellationToken) =>
{
    if (ProjectCreationRequestJsonPolicy.ContainsForbiddenGitUrl(payload))
    {
        return Results.BadRequest(new { error = "git_url_not_allowed" });
    }

    var request = payload.Deserialize<ProjectCreationRequest>(new JsonSerializerOptions
    {
        PropertyNameCaseInsensitive = true
    });

    if (request is null)
    {
        return Results.BadRequest(new { error = "invalid_project_request" });
    }

    try
    {
        var result = await projects.CreateProjectAsync(CurrentAccountId(context), request, cancellationToken);
        if (!result.Succeeded)
        {
            return result.FailureCode switch
            {
                "project_initialization_in_progress" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
                "project_creation_concurrency_limit_exceeded" or "user_project_creation_concurrency_limit_exceeded" => Results.Json(result, statusCode: StatusCodes.Status429TooManyRequests),
                _ => Results.BadRequest(result)
            };
        }

        initialization.StartChapter2Bootstrap(result.ProjectId!);
        return Results.Ok(result);
    }
    catch (Exception ex) when (ex is not UnauthorizedAccessException)
    {
        loggerFactory.CreateLogger("PhaseA.ProjectCreation")
            .LogError(ex, "Unhandled project creation request failure.");
        return Results.Json(
            new
            {
                error = "project_creation_failed",
                failureCode = "project_creation_failed",
                detail = ex.Message
            },
            statusCode: StatusCodes.Status500InternalServerError);
    }
});

app.MapPost("/api/projects/{projectId}/prototype-drafts/analyze", async (
    string projectId,
    HttpRequest request,
    HttpContext context,
    [FromServices] ProjectDraftImportService draftImport,
    CancellationToken cancellationToken) =>
{
    if (!request.HasFormContentType)
    {
        return Results.BadRequest(new { error = "form_content_type_required" });
    }

    var form = await request.ReadFormAsync(cancellationToken);
    var file = form.Files.GetFile("draftFile");
    if (file is null)
    {
        return Results.BadRequest(new { error = "draft_file_required" });
    }

    await using var stream = file.OpenReadStream();
    using var memory = new MemoryStream();
    await stream.CopyToAsync(memory, cancellationToken);
    try
    {
        var result = await draftImport.AnalyzeAsync(CurrentAccountId(context), projectId, file.FileName, memory.ToArray(), form["model"].FirstOrDefault(), cancellationToken);
        return result.Status switch
        {
            "succeeded" => Results.Ok(result),
            "project_busy" => Results.Json(result, statusCode: StatusCodes.Status423Locked),
            _ => Results.BadRequest(result)
        };
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapGet("/api/projects/{projectId}/prototype-drafts/latest", async (
    string projectId,
    HttpContext context,
    [FromServices] ProjectDraftImportService draftImport,
    CancellationToken cancellationToken) =>
{
    var result = await draftImport.GetLatestAsync(CurrentAccountId(context), projectId, cancellationToken);
    return result is null ? Results.NotFound(new { error = "prototype_draft_not_found" }) : Results.Ok(result);
});

app.MapDelete("/api/projects/{projectId}", async (
    string projectId,
    HttpContext context,
    [FromServices] ProjectCreationService projects,
    CancellationToken cancellationToken) =>
{
    var identity = CurrentIdentity(context);
    ProjectDeletionRequest? request;
    try
    {
        request = await context.Request.ReadFromJsonAsync<ProjectDeletionRequest>(cancellationToken);
    }
    catch (JsonException ex)
    {
        var invalidRequest = ProjectDeletionResult.Failure("delete_request_invalid");
        await RecordProjectDeleteDiagnosticAsync(options, identity, projectId, invalidRequest.FailureCode, ex, cancellationToken);
        return Results.BadRequest(invalidRequest);
    }

    if (request is null)
    {
        var missingRequest = ProjectDeletionResult.Failure("delete_request_required");
        await RecordProjectDeleteDiagnosticAsync(options, identity, projectId, missingRequest.FailureCode, null, cancellationToken);
        return Results.BadRequest(missingRequest);
    }

    try
    {
        var result = await projects.DeleteProjectAsync(identity.AccountId, identity.IsAdmin, projectId, request, cancellationToken);
        await RecordProjectDeleteDiagnosticAsync(options, identity, projectId, result.FailureCode ?? "succeeded", null, cancellationToken);
        return result.Succeeded
            ? Results.Ok(result)
            : result.FailureCode switch
            {
                "project_not_found" => Results.NotFound(result),
                "project_busy" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
                _ => Results.BadRequest(result)
            };
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        await RecordProjectDeleteDiagnosticAsync(options, identity, projectId, "run_cancelled", null, CancellationToken.None);
        return CancelledRunResult();
    }
    catch (Exception ex)
    {
        app.Logger.LogError(ex, "Project delete failed for project {ProjectId}.", projectId);
        await RecordProjectDeleteDiagnosticAsync(options, identity, projectId, "project_delete_failed", ex, CancellationToken.None);
        var result = ProjectDeletionResult.Failure("project_delete_failed");
        return Results.Json(result, statusCode: StatusCodes.Status500InternalServerError);
    }
});

app.MapPost("/api/projects/{projectId}/chapter2-bootstrap", async (
    string projectId,
    HttpContext context,
    [FromServices] Chapter2BootstrapService chapter2,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await chapter2.RunAsync(CurrentAccountId(context), projectId, cancellationToken);
        return result.Status switch
        {
            "succeeded" or "already_succeeded" => Results.Ok(result),
            "blocked" => Results.Json(result, statusCode: StatusCodes.Status423Locked),
            _ => Results.BadRequest(result)
        };
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPost("/api/projects/{projectId}/prototype-7day-playable", async (
    string projectId,
    PrototypeWorkflowRequest request,
    HttpContext context,
    [FromServices] PrototypeWorkflowService prototypeWorkflow,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await prototypeWorkflow.QueueAsync(CurrentAccountId(context), projectId, request, cancellationToken);
        if (result.Status == "missing_required_fields")
        {
            return Results.BadRequest(result);
        }

        if (result.Status == "prototype_skeleton_locked")
        {
            return Results.Json(result, statusCode: StatusCodes.Status409Conflict);
        }

        if (result.Status is "contract_missing" or "contract_stale")
        {
            return Results.Json(result, statusCode: StatusCodes.Status409Conflict);
        }

        return result.Status == "queued" ? Results.Json(result, statusCode: StatusCodes.Status202Accepted) : Results.BadRequest(result);
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPost("/api/projects/{projectId}/prototype-7day-playable/from-gdd", async (
    string projectId,
    PrototypeFromGddRequest request,
    HttpContext context,
    [FromServices] PrototypeWorkflowService prototypeWorkflow,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await prototypeWorkflow.QueueFromGddAsync(CurrentAccountId(context), projectId, request, cancellationToken);
        return result.Status switch
        {
            "queued" => Results.Json(result, statusCode: StatusCodes.Status202Accepted),
            "gdd_not_found" => Results.Json(result, statusCode: StatusCodes.Status404NotFound),
            "gdd_empty" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
            "prototype_skeleton_locked" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
            "contract_missing" or "contract_stale" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
            _ => Results.BadRequest(result)
        };
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapGet("/api/projects/{projectId}/prototype-7day-playable/progress", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeWorkflowService prototypeWorkflow,
    CancellationToken cancellationToken) =>
{
    try
    {
        return Results.Ok(await prototypeWorkflow.GetProgressAsync(CurrentAccountId(context), projectId, cancellationToken));
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapGet("/api/projects/{projectId}/prototype-skeleton/status", async (
    string projectId,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    [FromServices] PrototypeContractFreezeService contracts,
    CancellationToken cancellationToken) =>
{
    var project = await store.GetProjectSnapshotAsync(projectId, cancellationToken);
    if (project is null || !string.Equals(project.AccountId, CurrentAccountId(context), StringComparison.Ordinal))
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var guard = contracts.EvaluateNewChainGuard(project);
    return Results.Ok(new
    {
        projectId,
        status = guard.Status,
        sourceContractHash = guard.ContractStatus.ContractHash,
        sourceRequirementMapHash = guard.ContractStatus.SourceRequirementMapHash,
        sourceGddHash = guard.ContractStatus.SourceGddHash,
        sourceSceneRouteHash = guard.ContractStatus.SourceSceneRouteHash,
        finalReadinessEligible = guard.NewChainActive && guard.Allowed,
        legacyCompatibilityReason = guard.NewChainActive ? "" : guard.Summary,
        blockingIssues = guard.ContractStatus.BlockingIssues,
        evidenceRefs = guard.ContractStatus.EvidenceRefs
    });
});

app.MapPost("/api/projects/{projectId}/prototype-7day-playable/repair", async (
    string projectId,
    PrototypeRepairRequest request,
    HttpContext context,
    [FromServices] PrototypeWorkflowService prototypeWorkflow,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await prototypeWorkflow.RepairAsync(CurrentAccountId(context), projectId, request, cancellationToken);
        return result.Status == "queued" ? Results.Json(result, statusCode: StatusCodes.Status202Accepted) : Results.BadRequest(result);
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPost("/api/projects/{projectId}/prototype-7day-playable/validate", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeWorkflowService prototypeWorkflow,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await prototypeWorkflow.ValidateAsync(CurrentAccountId(context), projectId, cancellationToken);
        return result.Status switch
        {
            "succeeded" or "failed" => Results.Ok(result),
            "project_busy" => Results.Json(result, statusCode: StatusCodes.Status423Locked),
            "prototype_validation_not_available" => Results.Json(result, statusCode: StatusCodes.Status404NotFound),
            "iteration_plan_not_complete" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
            _ => Results.BadRequest(result)
        };
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPost("/api/projects/{projectId}/prototype-7day-playable/validate-skeleton", async (
    string projectId,
    HttpContext context,
    [FromServices] PrototypeWorkflowService prototypeWorkflow,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await prototypeWorkflow.ValidateSkeletonAsync(CurrentAccountId(context), projectId, cancellationToken);
        return result.Status switch
        {
            "succeeded" or "failed" => Results.Ok(result),
            "project_busy" => Results.Json(result, statusCode: StatusCodes.Status423Locked),
            "prototype_validation_not_available" => Results.Json(result, statusCode: StatusCodes.Status404NotFound),
            "contract_missing" or "contract_stale" => Results.Json(result, statusCode: StatusCodes.Status409Conflict),
            _ => Results.BadRequest(result)
        };
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapGet("/api/projects/{projectId}/ui-wiring-closure/latest", async (
    string projectId,
    HttpContext context,
    [FromServices] PhaseAMetadataStore store,
    [FromServices] ProjectRouteStateArtifactService routeArtifacts,
    CancellationToken cancellationToken) =>
{
    ApplyNoStore(context);
    var project = await store.GetProjectSnapshotAsync(projectId, cancellationToken);
    if (project is null || !string.Equals(project.AccountId, CurrentAccountId(context), StringComparison.Ordinal))
    {
        return Results.NotFound(new { error = "project_not_found" });
    }

    var promptBindings = (await store.ListProjectRoutePromptEvidenceBindingsAsync(project.ProjectId, cancellationToken))
        .ToDictionary(binding => binding.RouteId, StringComparer.Ordinal);
    var projectArtifactIds = (await store.ListArtifactsForProjectAsync(project.ProjectId, cancellationToken))
        .Select(artifact => artifact.ArtifactId)
        .ToHashSet(StringComparer.Ordinal);
    var readback = routeArtifacts.Read(project, promptBindings, projectArtifactIds);
    var ui = readback.Artifacts.FirstOrDefault(item => item.Route == "ui-wiring");
    var restoreValidationRequired = await store.RequiresRestoreValidationAsync(project.AccountId, projectId, cancellationToken);
    var blockers = readback.BlockingIssues.Where(issue => issue.IssueId.Contains("ui-wiring", StringComparison.OrdinalIgnoreCase)).ToList();
    if (restoreValidationRequired)
        blockers.Add(new ProjectWorkflowBlockingIssue("ui-wiring:restore_revalidation_required", "diagnostic_blocked", "P1",
            "Restored files require a new prototype acceptance run.", []));
    return ui is null
        ? Results.NotFound(new { error = "ui_wiring_closure_not_found" })
        : Results.Ok(new
        {
            projectId,
            status = ui.Status,
            freshness = ui.Freshness,
            sourceIterationSessionHash = ui.SourceIterationSessionHash ?? "",
            sourceValidationInputHash = ui.SourceValidationInputHash ?? "",
            sourceContractHash = ui.SourceContractHash ?? "",
            sourceRequirementMapHash = ui.SourceRequirementMapHash ?? "",
            sourceGodotUiContractHash = ui.SourceGodotUiContractHash ?? "",
            sourceUiStyleContractHash = ui.SourceUiStyleContractHash ?? "",
            uiStyleSnapshotHash = ui.UiStyleSnapshotHash ?? "",
            uiSurfaceMatrixSummary = new { status = ui.Status },
            styleGapSummary = new { unresolved = readback.BlockingIssues.Count(issue => issue.DomainCode == "diagnostic_blocked") },
            finalReadinessEligible = ui.Status == "succeeded" && ui.Freshness == "fresh" && readback.BlockingIssues.Count == 0 && !restoreValidationRequired,
            blockingIssues = blockers.ToArray(),
            evidenceRefs = new[] { new ProjectRouteStateEvidenceRef("sidecar", ui.CanonicalPath) }
        });
});

app.MapPost("/api/projects/{projectId}/prototype-tdd", async (
    string projectId,
    PrototypeTddRequest request,
    HttpContext context,
    [FromServices] PrototypeCommandService prototypeCommands,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await prototypeCommands.RunTddAsync(CurrentAccountId(context), projectId, request, cancellationToken);
        return result.Status == "succeeded" ? Results.Ok(result) : Results.BadRequest(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

app.MapPost("/api/projects/{projectId}/prototype-scene", async (
    string projectId,
    PrototypeSceneRequest request,
    HttpContext context,
    [FromServices] PrototypeCommandService prototypeCommands,
    CancellationToken cancellationToken) =>
{
    try
    {
        var result = await prototypeCommands.CreateSceneAsync(CurrentAccountId(context), projectId, request, cancellationToken);
        return result.Status == "succeeded" ? Results.Ok(result) : Results.BadRequest(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    {
        return CancelledRunResult();
    }
    catch (InvalidOperationException ex)
    {
        return Results.NotFound(new { error = ex.Message });
    }
});

await app.RunAsync(options.AppBindUrl);

if (schedulerWork is not null && applicationStopped.IsCancellationRequested)
{
    var stopped = await schedulerWork.WaitForVerifiedDrainAsync(shutdownBudget)
        && ownedRunnerQueues.All(queue => queue.HostShutdownDrained);
    var remaining = schedulerWork.RemainingShutdownBudget(shutdownBudget);
    if (stopped && remaining != TimeSpan.Zero)
    {
        using var verificationDeadline = new CancellationTokenSource(remaining);
        try
        {
            stopped = await metadataStore.TryMarkSchedulerCleanAsync(schedulerWork, verificationDeadline.Token);
        }
        catch (Exception error) when (error is OperationCanceledException or SqliteException)
        {
            stopped = false;
        }
    }
    else
    {
        stopped = false;
    }

    if (!stopped)
        Console.Error.WriteLine("Scheduler shutdown was not verified; the previous durable marker remains dirty.");
}

static bool IsEntryResponsibility(PathString path)
{
    return path == "/healthz" || path == "/favicon.ico" || path == "/api/session" ||
        path.StartsWithSegments("/api/admin/users") ||
        path == "/api/admin/node-binding" ||
        path == "/api/admin/extension-policy" ||
        path == "/api/admin/aicodemirror-key-pool";
}


static async Task<AccountIdentity?> ResolveIdentityAsync(HttpContext context, string adminAccountId)
{
    var authOptions = context.RequestServices.GetRequiredService<PhaseAPlatformOptions>();
    var token = PhaseAAuth.ReadBearerOrHeaderToken(context.Request);
    if (string.IsNullOrWhiteSpace(token))
    {
        return null;
    }

    var store = context.RequestServices.GetRequiredService<PhaseAMetadataStore>();
    var account = await store.ResolveAccountByTokenHashAsync(PhaseAAuth.HashTokenForStorage(token), context.RequestAborted);
    if (account is not null)
    {
        return new AccountIdentity(
            account.AccountId,
            account.Username,
            account.IsAdmin ? PhaseAAuth.AdminRole : PhaseAAuth.UserRole);
    }

    return null;
}

static void PersistAccessTokenCookie(HttpContext context)
{
    var token = PhaseAAuth.ReadBearerOrHeaderToken(context.Request);
    if (string.IsNullOrWhiteSpace(token))
    {
        return;
    }

    context.Response.Cookies.Append(
        PhaseAAuth.AccessTokenCookieName,
        token,
        new CookieOptions
        {
            HttpOnly = false,
            IsEssential = true,
            MaxAge = TimeSpan.FromDays(30),
            Path = "/",
            SameSite = SameSiteMode.Lax,
            Secure = context.Request.IsHttps
        });
}

static AccountIdentity CurrentIdentity(HttpContext context)
{
    return context.Items.TryGetValue("phasea.identity", out var value) && value is AccountIdentity identity
        ? identity
        : throw new InvalidOperationException("Authenticated account identity is missing.");
}

static RequestContext CurrentRequestContext(HttpContext context)
{
    var identity = CurrentIdentity(context);
    var token = PhaseAAuth.ReadBearerOrHeaderToken(context.Request);
    if (string.IsNullOrWhiteSpace(token)) throw new UnauthorizedAccessException("credential_required");
    return RequestContext.FromIdentity(identity, identity.AccountId,
        PhaseAAuth.HashTokenForStorage(token), context.TraceIdentifier);
}

static string CurrentAccountId(HttpContext context)
{
    return CurrentIdentity(context).AccountId;
}

static string ResolveDurableWorkspaceOperationType(PathString requestPath)
{
    var suffix = requestPath.Value?.Split('/', StringSplitOptions.RemoveEmptyEntries).LastOrDefault();
    return suffix switch
    {
        "snapshots" => "workspace-snapshot",
        "restores" => "workspace-restore",
        "acl-repairs" => "workspace-acl-repair",
        _ => throw new InvalidOperationException("Unknown durable workspace operation."),
    };
}

// ADR-0061 AD15: keep legacy error identifiers and expose no node or account details.
static IResult BindingUnavailable(HttpContext context, int status) =>
    Results.Json(new { error = "node_binding_unavailable", code = "node_binding_unavailable",
        message = "The node binding is unavailable.", requestId = context.TraceIdentifier }, statusCode: status);

static IResult AdminForbidden()
{
    return Results.Json(new { error = "admin_required" }, statusCode: StatusCodes.Status403Forbidden);
}

static IResult? RejectNonAdministrator(HttpContext context)
{
    ApplyNoStore(context);
    if (CurrentIdentity(context).IsAdmin)
    {
        return null;
    }

    var options = context.RequestServices.GetRequiredService<PhaseAPlatformOptions>();
    RecordRequestFailureDiagnosticAsync(
        options,
        context,
        "forbidden",
        StatusCodes.Status403Forbidden).GetAwaiter().GetResult();
    return AdminForbidden();
}

static Dictionary<string, string> AdminLifecycleAuditMetadata(
    string action,
    string accountId,
    string outcome,
    string operationOutcome)
{
    return new Dictionary<string, string>
    {
        ["operation_id"] = Guid.NewGuid().ToString("N"),
        ["account_id"] = accountId,
        ["correlation_id"] = Guid.NewGuid().ToString("N"),
        ["action"] = action,
        ["status"] = outcome,
        ["outcome"] = outcome,
        [outcome == "denied" ? "denial_outcome" : "drain_outcome"] = operationOutcome
    };
}

static IResult CancelledRunResult()
{
    return Results.Json(
        new { status = "cancel", error = "run_cancelled" },
        statusCode: 499);
}

static async Task RecordProjectDeleteDiagnosticAsync(
    PhaseAPlatformOptions options,
    AccountIdentity identity,
    string projectId,
    string? failureCode,
    Exception? exception,
    CancellationToken cancellationToken)
{
    try
    {
        var dataDirectory = Path.GetDirectoryName(options.MetadataDatabasePath);
        if (string.IsNullOrWhiteSpace(dataDirectory))
        {
            return;
        }

        var phaseRoot = Directory.GetParent(dataDirectory)?.FullName;
        if (string.IsNullOrWhiteSpace(phaseRoot))
        {
            return;
        }

        var runtimeDirectory = Path.Combine(phaseRoot, "runtime");
        Directory.CreateDirectory(runtimeDirectory);
        var payload = new
        {
            timestampUtc = DateTimeOffset.UtcNow,
            projectId,
            accountId = identity.AccountId,
            role = identity.Role,
            failureCode,
            exceptionType = exception?.GetType().FullName,
            exceptionMessage = exception?.Message
        };
        var line = JsonSerializer.Serialize(payload) + Environment.NewLine;
        await File.AppendAllTextAsync(
            Path.Combine(runtimeDirectory, "project-delete-diagnostics.jsonl"),
            line,
            Encoding.UTF8,
            cancellationToken);
    }
    catch
    {
        // Diagnostics must never break the delete route.
    }
}

static async Task RecordRequestFailureDiagnosticAsync(
    PhaseAPlatformOptions options, HttpContext context, string failureFamily, int statusCode)
{
    // ADR-0061/0038: platform failures may precede project identity. Keep this
    // operator-only evidence outside workspace artifacts and browser readback.
    // Never persist caller headers, tokens, query strings or exception messages.
    var directory = ResolveRuntimeDiagnosticsDirectory(options);
    if (directory is null) return;
    var line = JsonSerializer.Serialize(new
    {
        timestampUtc = DateTimeOffset.UtcNow,
        requestId = context.TraceIdentifier,
        failureFamily,
        statusCode,
        method = context.Request.Method,
        message = "Request rejected or failed."
    }) + Environment.NewLine;
    await Program.RequestFailureDiagnosticGate.WaitAsync();
    try
    {
        Directory.CreateDirectory(directory);
        await File.AppendAllTextAsync(Path.Combine(directory, "request-failure-diagnostics.jsonl"), line, Encoding.UTF8);
    }
    catch (Exception error) when (error is IOException or UnauthorizedAccessException)
    {
        // Preserve the original denial. Missing diagnostics remain an observable
        // operational failure, never a fabricated successful evidence record.
        context.RequestServices.GetRequiredService<ILoggerFactory>().CreateLogger("RequestFailureDiagnostics")
            .LogError("Request failure diagnostic persistence failed. RequestId={RequestId}", context.TraceIdentifier);
    }
    finally
    {
        Program.RequestFailureDiagnosticGate.Release();
    }
}

static async Task RecordUnhandledRequestDiagnosticAsync(
    PhaseAPlatformOptions options,
    HttpContext context,
    Exception exception,
    CancellationToken cancellationToken)
{
    try
    {
        var runtimeDirectory = ResolveRuntimeDiagnosticsDirectory(options);
        if (runtimeDirectory is null)
        {
            return;
        }

        Directory.CreateDirectory(runtimeDirectory);
        var payload = new
        {
            timestampUtc = DateTimeOffset.UtcNow,
            method = context.Request.Method,
            path = context.Request.Path.Value,
            statusCode = context.Response.HasStarted ? context.Response.StatusCode : StatusCodes.Status500InternalServerError,
            accountId = context.Items.TryGetValue("phasea.accountId", out var accountId) ? accountId?.ToString() : null,
            role = context.Items.TryGetValue("phasea.role", out var role) ? role?.ToString() : null,
            exceptionType = exception.GetType().FullName,
            exceptionMessage = exception.Message
        };
        var line = JsonSerializer.Serialize(payload) + Environment.NewLine;
        await File.AppendAllTextAsync(
            Path.Combine(runtimeDirectory, "unhandled-request-diagnostics.jsonl"),
            line,
            Encoding.UTF8,
            cancellationToken);
    }
    catch
    {
        // Diagnostics must never break request handling.
    }
}

static string? ResolveRuntimeDiagnosticsDirectory(PhaseAPlatformOptions options)
{
    var dataDirectory = Path.GetDirectoryName(options.MetadataDatabasePath);
    if (string.IsNullOrWhiteSpace(dataDirectory))
    {
        return null;
    }

    var phaseRoot = Directory.GetParent(dataDirectory)?.FullName;
    return string.IsNullOrWhiteSpace(phaseRoot) ? null : Path.Combine(phaseRoot, "runtime");
}

static void ApplyNoStore(HttpContext context)
{
    context.Response.Headers.CacheControl = "no-store, no-cache, must-revalidate";
    context.Response.Headers.Pragma = "no-cache";
    context.Response.Headers.Expires = "0";
}

static IResult? RejectInactiveRouteAction(HttpContext context, string actionId)
{
    var descriptor = RouteActionDescriptors.Get(actionId);
    return string.Equals(descriptor.DefaultPhaseEligibility, "active", StringComparison.Ordinal)
        ? null
        : IterationPlanRejected(
            context,
            "route_action_rejected",
            "The route action is not active in the current implementation phase.",
            "phase_gate_blocked",
            StatusCodes.Status409Conflict);
}

static IResult IterationPlanRejected(HttpContext context, string code, string message, string domainCode, int statusCode, object? result = null)
{
    var payload = result is null
        ? new JsonObject()
        : JsonSerializer.SerializeToNode(result, new JsonSerializerOptions(JsonSerializerDefaults.Web)) as JsonObject ?? new JsonObject();
    payload["operationStatus"] = "rejected";
    payload["code"] = code;
    payload["message"] = message;
    payload["details"] = new JsonObject { ["domainCode"] = domainCode };
    payload["requestId"] = context.TraceIdentifier;
    return Results.Json(payload, statusCode: statusCode);
}

static void ApplyWebPreviewCachePolicy(HttpContext context, ProjectWebPreviewReadResult? result)
{
    if (result is not null)
    {
        context.Response.Headers.AccessControlAllowOrigin = "*";
        context.Response.Headers.XContentTypeOptions = "nosniff";
        context.Response.Headers["Referrer-Policy"] = "no-referrer";
        context.Response.Headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()";
        if (string.Equals(result.FileName, "index.html", StringComparison.OrdinalIgnoreCase))
        {
            context.Response.Headers.ContentSecurityPolicy =
                "sandbox allow-scripts allow-pointer-lock; " +
                "default-src 'self' data: blob:; " +
                "script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval'; " +
                "connect-src 'self'; " +
                "img-src 'self' data: blob:; " +
                "style-src 'self' 'unsafe-inline'; " +
                "font-src 'self' data:; " +
                "worker-src 'self' blob:; " +
                "object-src 'none'; base-uri 'none'; form-action 'none'";
        }
    }

    if (result is not null && ProjectWebPreviewService.IsImmutablePreviewAsset(result.FileName))
    {
        context.Response.Headers.CacheControl = "public, max-age=31536000, immutable";
        context.Response.Headers.Remove("Pragma");
        context.Response.Headers.Remove("Expires");
        return;
    }

    ApplyNoStore(context);
}

static IResult WebPreviewNotFound(HttpContext context)
{
    ApplyNoStore(context);
    context.Response.Headers.XContentTypeOptions = "nosniff";
    context.Response.Headers["Referrer-Policy"] = "no-referrer";
    if (HttpMethods.IsHead(context.Request.Method))
    {
        return Results.NotFound();
    }

    return Results.Content(
        """
        <!doctype html>
        <html lang="zh-CN">
        <head>
          <meta charset="utf-8">
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <title>试玩链接已失效</title>
          <style>
            body { margin: 0; min-height: 100vh; display: grid; place-items: center; font-family: "Microsoft YaHei", "Segoe UI", sans-serif; background: #f7f4ee; color: #1f2933; }
            main { width: min(560px, calc(100vw - 32px)); border: 1px solid #d9d2c5; background: #fffaf2; padding: 28px; border-radius: 8px; box-shadow: 0 18px 45px rgba(31, 41, 51, 0.12); }
            h1 { margin: 0 0 12px; font-size: 24px; }
            p { margin: 0 0 16px; line-height: 1.7; color: #52606d; }
            a { color: #8a4b12; font-weight: 700; }
          </style>
        </head>
        <body>
          <main>
            <h1>试玩链接已失效</h1>
            <p>这个 Godot3 浏览器试玩链接不存在、已被清理，或不再匹配当前项目文件包。</p>
            <p>请回到项目打包下载页面，重新生成浏览器试玩地址。</p>
            <a href="/downloads">返回打包下载页面</a>
          </main>
        </body>
        </html>
        """,
        "text/html; charset=utf-8",
        statusCode: StatusCodes.Status404NotFound);
}

static string ResolveStaticWebRoot(string contentRootPath)
{
    var contentRootWwwroot = Path.Combine(contentRootPath, "wwwroot");
    if (Directory.Exists(contentRootWwwroot))
    {
        return contentRootWwwroot;
    }

    var repositoryWwwroot = Path.Combine(contentRootPath, "PhaseA.Platform", "wwwroot");
    if (Directory.Exists(repositoryWwwroot))
    {
        return repositoryWwwroot;
    }

    return contentRootWwwroot;
}

static bool TryReadApiProjectId(PathString path, out string projectId)
{
    projectId = "";
    var value = path.Value;
    if (string.IsNullOrWhiteSpace(value))
    {
        return false;
    }

    var prefix = "/api/projects/";
    if (!value.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
    {
        return false;
    }

    var remainder = value[prefix.Length..];
    var slashIndex = remainder.IndexOf('/');
    projectId = slashIndex < 0 ? remainder : remainder[..slashIndex];
    return !string.IsNullOrWhiteSpace(projectId);
}

public sealed record DurableWorkspaceOperationRequest(string OperationKey, string? SnapshotId = null, string? TargetRoot = null);

public sealed record ExtensionPolicyRequest(IReadOnlyList<string>? Blacklist);

public sealed class ExtensionPolicyState
{
    private readonly object _gate = new();
    private int _version = 1;
    private string[] _blacklist = [];

    public object Read()
    {
        lock (_gate)
        {
            return new { version = _version, blacklist = _blacklist.ToArray() };
        }
    }

    public (string Version, ISet<string> Blacklist) ReadSnapshotPolicy()
    {
        lock (_gate)
        {
            return ($"policy-v{_version}", new HashSet<string>(_blacklist, StringComparer.OrdinalIgnoreCase));
        }
    }

    public object Update(IReadOnlyList<string>? blacklist)
    {
        lock (_gate)
        {
            _blacklist = NormalizeBlacklist(blacklist);
            _version++;
            return new { version = _version, blacklist = _blacklist.ToArray(), updated = true };
        }
    }

    private static string[] NormalizeBlacklist(IReadOnlyList<string>? blacklist)
    {
        return (blacklist ?? [])
            .Where(item => !string.IsNullOrWhiteSpace(item))
            .Select(item => item.Trim())
            .Distinct(StringComparer.Ordinal)
            .OrderBy(item => item, StringComparer.Ordinal)
            .ToArray();
    }
}

public partial class Program
{
    internal static readonly SemaphoreSlim RequestFailureDiagnosticGate = new(1, 1);

    internal const string PriorSchedulerCleanupUnverified = "scheduler_previous_cleanup_unverified";

    private static FileStream? _schedulerOwnership;

    internal static async Task RecoverVerifiedPriorSchedulerAsync(string connectionString, PhaseAPlatformOptions options,
        Func<string, uint?>? readActiveProcesses = null, CancellationToken cancellationToken = default)
    {
        if (!options.ProductionRoleEnabled || Volatile.Read(ref _schedulerOwnership) is not { CanWrite: true } ||
            SchedulerOwnedWork.HasProductionHost)
            throw new InvalidOperationException(PriorSchedulerCleanupUnverified);

        try
        {
            await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connectionString, cancellationToken);
            return;
        }
        catch (InvalidOperationException blocked) when (blocked.Message == PriorSchedulerCleanupUnverified)
        {
            var store = new PhaseAMetadataStore(connectionString, options);
            var verified = await ReadPriorSchedulerCleanupAsync(store, readActiveProcesses, cancellationToken);
            if (verified is not { Count: > 0 })
            {
                if (!await store.HasOnlyLocalRunningOperationsAsync(cancellationToken)) throw;
                // ADR-0061 AD18/19: no Runner proof can cover an in-process operation.
                // Only a complete, separately registered local set may be reconciled here.
                try
                {
                    using var localOwner = RequestContext.UseCurrent(
                        await store.ResolveStartupMaintenanceContextAsync(cancellationToken));
                    if (await store.ReconcileLocalWorkspaceOperationsAsync(
                        "Run was interrupted because the service restarted before completion.",
                        requireRunning: true, cancellationToken) == 0) throw;
                }
                catch (UnauthorizedAccessException unauthorized)
                {
                    throw new InvalidOperationException(PriorSchedulerCleanupUnverified, unauthorized);
                }
                await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connectionString, cancellationToken);
                return;
            }

            int recovered;
            try
            {
                using var maintenance = RequestContext.UseCurrent(
                    await store.ResolveStartupMaintenanceContextAsync(cancellationToken));
                recovered = await store.ReconcileVerifiedStartupRunnerCleanupAsync(
                    verified, "Run was interrupted because the service restarted before completion.", cancellationToken);
            }
            catch (UnauthorizedAccessException unauthorized)
            {
                throw new InvalidOperationException(PriorSchedulerCleanupUnverified, unauthorized);
            }

            if (recovered != verified.Count) throw;
            await PhaseAMetadataStore.ValidateCompletedNodeBindingAsync(connectionString, cancellationToken);
        }
    }

    private static async Task<IReadOnlyList<StartupRunnerCleanupBinding>?> ReadPriorSchedulerCleanupAsync(
        PhaseAMetadataStore store, Func<string, uint?>? readActiveProcesses, CancellationToken cancellationToken)
    {
        if (readActiveProcesses is not null || !OperatingSystem.IsWindows())
            return await store.ReadVerifiedStartupRunnerCleanupAsync(readActiveProcesses, cancellationToken);

        // The original observer may still be stopping an exact native Job as this successor takes ownership.
        // Retry only a positively identified live Job. Missing or inaccessible accounting remains pending.
        var elapsed = System.Diagnostics.Stopwatch.StartNew();
        while (true)
        {
            var observedLive = false;
            var bindings = await store.ReadVerifiedStartupRunnerCleanupAsync(identity =>
            {
                var active = RunnerIsolationHandle.ReadOwnedJobActiveProcessCount(identity);
                observedLive |= active is > 0;
                return active;
            }, cancellationToken);
            if (bindings is not null || !observedLive || elapsed.Elapsed >= TimeSpan.FromSeconds(3))
                return bindings;
            await Task.Delay(TimeSpan.FromMilliseconds(50), cancellationToken);
        }
    }

    internal static async Task<SchedulerOwnedWork> CompleteProductionStartupAsync(
        Func<Task> rereadBinding, Action initializeFacades, Func<Task> verifyCleanup, Action composeEnabledConsumers)
    {
        await rereadBinding();
        initializeFacades();
        await verifyCleanup();
        composeEnabledConsumers();
        return SchedulerOwnedWork.BindProductionHost();
    }

    // Keep exclusive ownership for the lifetime of the host process.
    internal static void RetainSchedulerOwnership(FileStream? handle)
    {
        if (handle is null || Interlocked.CompareExchange(ref _schedulerOwnership, handle, null) is null)
            return;

        handle.Dispose();
        throw new InvalidOperationException("Scheduler ownership is already retained in this process.");
    }
}

public sealed class NodeAccountProjectionReader
{
    private readonly Func<RequestContext, CancellationToken, Task<NodeAccountProjection?>> _getCurrentProjection;

    internal NodeAccountProjectionReader(
        Func<RequestContext, CancellationToken, Task<NodeAccountProjection?>> getCurrentProjection)
    {
        _getCurrentProjection = getCurrentProjection;
    }

    public Task<NodeAccountProjection?> GetCurrentNodeProjectionAsync(
        RequestContext context, CancellationToken cancellationToken) =>
        _getCurrentProjection(context, cancellationToken);
}
