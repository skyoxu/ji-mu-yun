using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Security.Cryptography;
using PhaseA.Platform.Configuration;
using PhaseA.Platform.Data;
using PhaseA.Platform.Llm;
using PhaseA.Platform.Workspaces;

namespace PhaseA.Platform.Runs;

public sealed class PrototypeIterationGoalService
{
    private const string RunType = "prototype-iteration-goal";
    private const string ReasoningEffort = "low";
    private static readonly TimeSpan DefaultExecutionTimeout = TimeSpan.FromMinutes(12);

    private readonly NodeProjectMetadata _metadataStore;
    private readonly NodeExecutionOptions _options;
    private readonly IHostedProcessRunner _processRunner;
    private readonly IProjectWorkspaceSeeder _workspaceSeeder;
    private readonly PrototypeRouteStateWriter _stateWriter;
    private readonly PrototypeContractService _contractService;
    private readonly PrototypeContractFreezeService _contractFreezeService;
    private readonly IAiCodeMirrorBillingClient _billingClient;
    private readonly NodeRuntimeCredentialReader? _keyPoolService;
    private readonly TimeSpan _executionTimeout;
    private readonly HeavyRunnerQueueService _heavyRunnerQueue;
    private readonly HostedContextManifestIssuer? _contextManifestIssuer;
    private readonly HostedContextGatePolicy _contextGatePolicy;
    private readonly IHostedContextManifestValidator? _contextManifestValidator;

    public PrototypeIterationGoalService(
        NodeProjectMetadata metadataStore,
        NodeExecutionOptions options,
        IHostedProcessRunner processRunner)
    {
        // ADR-0061 AD20: compatibility cannot manufacture production dependencies.
        throw new UnauthorizedAccessException("explicit_production_consumers_required");
    }

    public PrototypeIterationGoalService(
        NodeProjectMetadata metadataStore,
        NodeExecutionOptions options,
        IHostedProcessRunner processRunner,
        IProjectWorkspaceSeeder workspaceSeeder,
        PrototypeRouteStateWriter? stateWriter = null,
        PrototypeContractService? contractService = null,
        IAiCodeMirrorBillingClient? billingClient = null,
        NodeRuntimeCredentialReader? keyPoolService = null,
        TimeSpan? executionTimeout = null,
        HeavyRunnerQueueService? heavyRunnerQueue = null,
        PrototypeContractFreezeService? contractFreezeService = null,
        HostedContextManifestIssuer? contextManifestIssuer = null,
        HostedContextGatePolicy? contextGatePolicy = null,
        IHostedContextManifestValidator? contextManifestValidator = null)
    {
        // ADR-0061 AD20: use the composition root's queue, never an implicit scheduler.
        if(heavyRunnerQueue is null)
            throw new UnauthorizedAccessException("explicit_node_queue_required");

        _metadataStore = metadataStore;
        _options = options;
        _processRunner = processRunner;
        _workspaceSeeder = workspaceSeeder;
        _stateWriter = stateWriter ?? new PrototypeRouteStateWriter();
        _contractService = contractService ?? new PrototypeContractService();
        _contractFreezeService = contractFreezeService ?? new PrototypeContractFreezeService(metadataStore);
        _billingClient = billingClient ?? new DisabledAiCodeMirrorBillingClient();
        _keyPoolService = keyPoolService;
        _executionTimeout = executionTimeout ?? DefaultExecutionTimeout;
        _heavyRunnerQueue = heavyRunnerQueue;
        _contextManifestIssuer = contextManifestIssuer;
        _contextGatePolicy = contextGatePolicy ?? new HostedContextGatePolicy();
        _contextManifestValidator = contextManifestValidator;
    }

    public async Task<PrototypeIterationGoalExecutionResult> ExecuteNextAsync(
        string accountId,
        string projectId,
        CancellationToken cancellationToken = default)
    {
        return await ExecuteNextCoreAsync(accountId, projectId, requireTraceability: true, cancellationToken);
    }

    internal async Task<PrototypeIterationGoalExecutionResult> ExecuteNextLegacyCompatibleAsync(
        string accountId,
        string projectId,
        CancellationToken cancellationToken = default)
    {
        return await ExecuteNextCoreAsync(accountId, projectId, requireTraceability: false, cancellationToken);
    }

    private async Task<PrototypeIterationGoalExecutionResult> ExecuteNextCoreAsync(
        string accountId,
        string projectId,
        bool requireTraceability,
        CancellationToken cancellationToken)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(accountId);
        ArgumentException.ThrowIfNullOrWhiteSpace(projectId);

        var admittedProject = await _metadataStore.GetProjectSnapshotAsync(projectId, cancellationToken);
        if (admittedProject is null || !string.Equals(admittedProject.AccountId, accountId, StringComparison.Ordinal))
            throw new InvalidOperationException("Project not found.");
        ProjectSnapshot project;
        ProjectIterationSessionDetails details;
        ProjectIterationGoalSnapshot nextGoal;
        GameTypeRouteProfile routeProfile;
        string runId;
        await using (var mutationLease = await ProjectMutationLockRegistry.Shared.AcquireAsync(accountId, projectId, cancellationToken))
        {
        // AD19/20: retain the entry workspace binding across the actual mutation wait.
        _metadataStore.DemandWorkspace(admittedProject.RepoPath);
        project = await _metadataStore.GetProjectSnapshotAsync(projectId, cancellationToken)
            ?? throw new InvalidOperationException("Project not found.");
        if (project is null || !string.Equals(project.AccountId, accountId, StringComparison.Ordinal))
        {
            throw new InvalidOperationException("Project not found.");
        }

        var newChainGuard = _contractFreezeService.EvaluateNewChainGuard(project);
        var iterationPlanState = _stateWriter.ReadLatestIterationPlanState(project);
        if (!newChainGuard.NewChainActive)
        {
            if (requireTraceability || string.Equals(ReadIterationPlanString(iterationPlanState, "traceability_contract"), "iteration-plan-traceability.v2", StringComparison.Ordinal))
            {
                var result = new PrototypeIterationGoalExecutionResult(
                    "",
                    "",
                    "",
                    "legacy_plan_source_unknown",
                    "Legacy iteration-plan route state remains readable but must be regenerated before execution.",
                    0,
                    false,
                    "blocked");
                await RecordEarlySourceDiagnosticAsync(project, result.Status, result.Summary, iterationPlanState, "legacy-source", cancellationToken);
                return result;
            }
        }

        if (newChainGuard.NewChainActive && !newChainGuard.Allowed)
        {
            var result = new PrototypeIterationGoalExecutionResult(
                "",
                "",
                "",
                newChainGuard.Status is "contract_missing" ? "requirement_map_missing" : "contract_stale",
                newChainGuard.Summary,
                0,
                false,
                "blocked");
            var sourceHashRef = IterationPlanTraceabilityBuilder.ComputeSourceHashRef(
                ToIterationPlanSourceHashes(newChainGuard.ContractStatus),
                PrototypeIterationPlanService.ToIterationStyleApplicability(newChainGuard.ContractStatus));
            await RecordEarlySourceDiagnosticAsync(project, result.Status, result.Summary, iterationPlanState, sourceHashRef, cancellationToken);
            return result;
        }

        var loadedDetails = await _metadataStore.GetLatestProjectIterationSessionAsync(projectId, cancellationToken);
        if (loadedDetails is null)
        {
            return new PrototypeIterationGoalExecutionResult("", "", "", "missing_plan", "当前项目还没有游戏模块。", 0, false, "failed");
        }
        details = loadedDetails;

        iterationPlanState = PrototypeIterationPlanService.RestoreCurrentPlanState(
            project,
            details,
            _stateWriter,
            iterationPlanState);

        var anchoredIterationPlanState = PrototypeIterationPlanService.ProjectStateFromTrustedAnchor(
            iterationPlanState,
            details.Session.TraceabilityAnchorJson);
        if (!string.Equals(anchoredIterationPlanState, iterationPlanState, StringComparison.Ordinal))
        {
            iterationPlanState = anchoredIterationPlanState;
            var anchoredStateNode = JsonNode.Parse(iterationPlanState) ?? throw new JsonException("Anchored iteration plan state is invalid.");
            _stateWriter.WriteIterationPlanSessionState(project, details.Session.SessionId, anchoredStateNode);
            _stateWriter.WriteIterationPlanState(project, anchoredStateNode);
        }

        var blockingEvaluation = BuildBlockingEvaluationResult(details);
        if (blockingEvaluation is not null)
        {
            await _metadataStore.UpdateProjectIterationSessionStatusAsync(
                details.Session.SessionId,
                blockingEvaluation.SessionStatus,
                blockingEvaluation.GoalIndex,
                blockingEvaluation.Summary,
                details.Session.LatestEvaluationJson,
                null,
                CancellationToken.None);
            return blockingEvaluation;
        }

        var needsFixGoal = details.Goals.FirstOrDefault(goal => string.Equals(goal.Status, "needs_fix", StringComparison.Ordinal));
        if (needsFixGoal is not null)
        {
            var summary = $"当前计划存在需要修复的任务 {needsFixGoal.GoalIndex}。请先修复当前任务，不要继续执行下一任务。";
            await _metadataStore.UpdateProjectIterationSessionStatusAsync(details.Session.SessionId, "needs_fix", needsFixGoal.GoalIndex, summary, details.Session.LatestEvaluationJson, null, CancellationToken.None);
            return new PrototypeIterationGoalExecutionResult(details.Session.SessionId, needsFixGoal.GoalId, "", "needs_fix", summary, needsFixGoal.GoalIndex, true, "needs_fix");
        }

        nextGoal = details.Goals.FirstOrDefault(goal => string.Equals(goal.Status, "pending", StringComparison.Ordinal))!;
        if (nextGoal is null)
        {
            return new PrototypeIterationGoalExecutionResult(details.Session.SessionId, "", "", "no_pending_goal", "当前计划中没有待执行任务。", details.Session.CurrentGoalIndex, false, details.Session.Status);
        }

        var preflight = newChainGuard.NewChainActive
            ? IterationPlanExecutionPreflight.Evaluate(
                iterationPlanState,
                details.Session.SessionId,
                nextGoal.GoalIndex,
                ToIterationPlanSourceHashes(newChainGuard.ContractStatus),
                project.RepoPath,
                details.Session.TraceabilityAnchorJson ?? "",
                requireTrustedAnchor: newChainGuard.NewChainActive,
                currentStyleApplicability: PrototypeIterationPlanService.ToIterationStyleApplicability(newChainGuard.ContractStatus))
            : new IterationPlanExecutionPreflightResult(true, "", "");
        if (!preflight.Allowed)
        {
                await RecordPreflightDiagnosticAsync(project, preflight, iterationPlanState, cancellationToken);
                _stateWriter.WriteExecuteNextGoalState(project, nextGoal.GoalIndex, new
                {
                    route = "execute-next-goal",
                    status = "blocked",
                    session_id = details.Session.SessionId,
                    goal_id = nextGoal.GoalId,
                    goal_index = nextGoal.GoalIndex,
                    domain_code = preflight.DomainCode,
                    summary = preflight.Summary,
                    source_iteration_session_hash = ReadIterationPlanHash(iterationPlanState),
                    updated_utc = DateTimeOffset.UtcNow.ToString("O")
                });
                return new PrototypeIterationGoalExecutionResult(
                    details.Session.SessionId,
                    nextGoal.GoalId,
                    "",
                    preflight.DomainCode,
                    preflight.Summary,
                    nextGoal.GoalIndex,
                    false,
                    "blocked");
        }

        _workspaceSeeder.EnsureSeeded(project.RepoPath);
        routeProfile = PrototypeRouteSkillPolicy.ResolveProfile(project);

        runId = await _metadataStore.CreateRunAsync(project.ProjectId, project.WorkspaceId, RunType, cancellationToken);
        var locked = await _metadataStore.TryAcquireRunnerLockAsync(project.ProjectId, runId, cancellationToken);
        if (!locked)
        {
            await _metadataStore.CompleteRunAsync(runId, "blocked", 423, "", "runner lock already held", "{}", cancellationToken);
            return new PrototypeIterationGoalExecutionResult(details.Session.SessionId, nextGoal.GoalId, runId, "project_busy", "当前有任务正在执行，请等待完成后再试。", nextGoal.GoalIndex, true, "paused_for_review");
        }
        try
        {
            await _metadataStore.LinkProjectIterationGoalRunAsync(details.Session.SessionId, nextGoal.GoalId, runId, RunType, CancellationToken.None);
            await _metadataStore.UpdateProjectIterationGoalStatusAsync(nextGoal.GoalId, "running", null, null, CancellationToken.None);
            await _metadataStore.UpdateProjectIterationSessionStatusAsync(details.Session.SessionId, "running", nextGoal.GoalIndex, $"Starting goal {nextGoal.GoalIndex}.", details.Session.LatestEvaluationJson, null, CancellationToken.None);
        }
        catch (OperationCanceledException ex)
        {
            return await FailRunClaimAsync(project, details, nextGoal, runId, ex, 408);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            return await FailRunClaimAsync(project, details, nextGoal, runId, ex, 500);
        }
        try
        {

        await using var heavyRunnerLease = await _heavyRunnerQueue.EnterAsync(runId, project.AccountId, project.ProjectId, RunType, CancellationToken.None);
        project = await RequireCurrentProjectAsync(project, CancellationToken.None);
        await _metadataStore.MarkRunStartedAsync(runId, heavyRunnerLease.QueuePositionAtStart, CancellationToken.None);
        await _metadataStore.UpdateProjectIterationSessionStatusAsync(details.Session.SessionId, "running", nextGoal.GoalIndex, $"正在执行任务 {nextGoal.GoalIndex}。", details.Session.LatestEvaluationJson, null, CancellationToken.None);
        await _metadataStore.UpdateRunProgressAsync(runId, "running", "prepare", $"正在准备任务 {nextGoal.GoalIndex}。", CancellationToken.None);

            var relativeDir = Path.Combine("logs", "phase-a-iteration", project.ProjectId, details.Session.SessionId, nextGoal.GoalId, runId);
            var absoluteDir = Path.Combine(project.RepoPath, relativeDir);
            Directory.CreateDirectory(absoluteDir);

            var goalRelativePath = ToSlash(Path.Combine(relativeDir, "goal-input.md"));
            var resultRelativePath = ToSlash(Path.Combine(relativeDir, "goal-result.md"));
            var codexOutputRelativePath = ToSlash(Path.Combine(relativeDir, "codex-output.txt"));
            var goalAbsolutePath = Path.Combine(project.RepoPath, goalRelativePath.Replace('/', Path.DirectorySeparatorChar));
            var resultAbsolutePath = Path.Combine(project.RepoPath, resultRelativePath.Replace('/', Path.DirectorySeparatorChar));
            var codexOutputAbsolutePath = Path.Combine(project.RepoPath, codexOutputRelativePath.Replace('/', Path.DirectorySeparatorChar));
            var codexRuntimeOutputPath = CreateRuntimeOutputPath(project.RepoPath, runId);
            var now = DateTimeOffset.UtcNow.ToString("O");
            var projectReadme = _stateWriter.ReadProjectReadme(project);
            var prototypeContract = _contractService.Read(project);
            var projectExecutionGuide = _stateWriter.ReadOrCreateProjectExecutionGuide(project, prototypeContract);
            var prototypeState = _stateWriter.ReadLatestPrototypeState(project);
            if (string.IsNullOrWhiteSpace(prototypeState))
            {
                const string failure = "Please run prototype creation before executing the next iteration goal.";
                var missingPrototypeEvidenceJson = JsonSerializer.Serialize(new
                {
                    run_type = RunType,
                    route = "execute-next-goal",
                    failure_code = "prototype_route_state_missing",
                    session_id = details.Session.SessionId,
                    goal_id = nextGoal.GoalId,
                    goal_index = nextGoal.GoalIndex
                });
                await _metadataStore.CompleteRunAsync(runId, "failed", 424, "", "prototype route state missing", missingPrototypeEvidenceJson, CancellationToken.None);
                await _metadataStore.UpdateRunProgressAsync(runId, "needs_fix", "prototype_required", failure, CancellationToken.None);
                await _metadataStore.UpdateProjectIterationGoalStatusAsync(nextGoal.GoalId, "needs_fix", failure, null, CancellationToken.None);
                await _metadataStore.UpdateProjectIterationSessionStatusAsync(details.Session.SessionId, "needs_fix", nextGoal.GoalIndex, failure, details.Session.LatestEvaluationJson, null, CancellationToken.None);
                _stateWriter.WriteExecuteNextGoalState(project, nextGoal.GoalIndex, new
                {
                    route = "execute-next-goal",
                    project_id = project.ProjectId,
                    session_id = details.Session.SessionId,
                    goal_id = nextGoal.GoalId,
                    goal_index = nextGoal.GoalIndex,
                    run_id = runId,
                    status = "prototype_required",
                    summary = failure,
                    updated_utc = DateTimeOffset.UtcNow.ToString("O")
                });
                return new PrototypeIterationGoalExecutionResult(details.Session.SessionId, nextGoal.GoalId, runId, "needs_fix", failure, nextGoal.GoalIndex, true, "needs_fix");
            }

            await File.WriteAllTextAsync(goalAbsolutePath, BuildGoalInput(details.Session, nextGoal, projectReadme, projectExecutionGuide, prototypeContract, prototypeState, iterationPlanState, now), Encoding.UTF8, CancellationToken.None);

            using var timeout = new CancellationTokenSource();
            timeout.CancelAfter(_executionTimeout);
            var model = PrototypeModelPolicy.Normalize("gpt-5.4");
            var prompt = BuildPrompt(project, routeProfile, details.Session, nextGoal, projectReadme, projectExecutionGuide, prototypeContract, prototypeState, iterationPlanState);
            await _metadataStore.UpdateRunProgressAsync(runId, "running", "generation", $"正在执行任务 {nextGoal.GoalIndex}。", CancellationToken.None);
            var runtimeCredential = await ResolveRuntimeCredentialAsync(project.AccountId, CancellationToken.None);
            var billingApiKeyName = runtimeCredential.BillingKeyName ?? project.AccountId;
            var billingBefore = await _billingClient.CaptureAsync(billingApiKeyName, CancellationToken.None);
            var codexCommand = await BuildCodexCommandAsync(prompt, codexRuntimeOutputPath, model, project, runId, timeout.Token);
            var codexResult = await _processRunner.RunAsync(CodexHostedProcessCommandFactory.ApplyRuntime(codexCommand, runtimeCredential).WithRunId(runId), timeout.Token);
            project = await RequireCurrentProjectAsync(project, CancellationToken.None);
            var providerBilling = new AiCodeMirrorBillingDelta(billingBefore, await _billingClient.CaptureAsync(billingApiKeyName, CancellationToken.None));
            if (File.Exists(codexRuntimeOutputPath) && !string.Equals(codexRuntimeOutputPath, codexOutputAbsolutePath, StringComparison.OrdinalIgnoreCase))
            {
                Directory.CreateDirectory(Path.GetDirectoryName(codexOutputAbsolutePath)!);
                File.Copy(codexRuntimeOutputPath, codexOutputAbsolutePath, overwrite: true);
            }

            var codexOutput = File.Exists(codexRuntimeOutputPath)
                ? await File.ReadAllTextAsync(codexRuntimeOutputPath, Encoding.UTF8, CancellationToken.None)
                : "";
            var publicSummary = BuildAssistantMessage(nextGoal, codexResult, codexOutput);
            var acceptanceValidation = await PrototypeGoalAcceptanceValidator.ValidateAsync(project, nextGoal, _processRunner, CancellationToken.None);
            var godotSmokeValidation = PrototypeGoalGodotSmokeValidationResult.NotRequired();
            if (acceptanceValidation.Passed)
            {
                publicSummary = AppendAcceptanceValidationSummary(publicSummary, nextGoal);
                codexOutput = AppendAcceptanceValidationEvidence(codexOutput);
                var smokeScene = await PrototypeSmokeSceneResolver.ResolveLatestAsync(
                    _metadataStore,
                    project,
                    _stateWriter,
                    nextGoal.GoalIndex,
                    CancellationToken.None,
                    sessionId: details.Session.SessionId,
                    goal: nextGoal,
                    allowMissingGoalStateScene: true,
                    allowBaselineFallbackForGoalContext: true);
                godotSmokeValidation = await PrototypeGodotSmokeService.ValidateGoalSceneAsync(project, nextGoal, smokeScene, _options, _processRunner, CancellationToken.None);
                if (godotSmokeValidation.Passed && godotSmokeValidation.Required)
                {
                    publicSummary = AppendGodotSmokeValidationSummary(publicSummary, nextGoal, godotSmokeValidation);
                    codexOutput = AppendGodotSmokeValidationEvidence(codexOutput);
                }
                else if (godotSmokeValidation.Required)
                {
                    publicSummary = AppendGodotSmokeValidationFailure(publicSummary, godotSmokeValidation);
                }
            }
            else if (string.Equals(acceptanceValidation.Status, "failed", StringComparison.Ordinal))
            {
                publicSummary = AppendAcceptanceValidationFailure(publicSummary, nextGoal, acceptanceValidation);
                codexOutput = AppendAcceptanceValidationFailureEvidence(codexOutput, acceptanceValidation);
            }

            var goalOutcome = acceptanceValidation.Passed
                ? godotSmokeValidation.Passed
                    ? new IterationGoalOutcome("succeeded", "completed", true)
                    : new IterationGoalOutcome("needs_fix", "needs_fix", false)
                : string.Equals(acceptanceValidation.Status, "failed", StringComparison.Ordinal)
                    ? new IterationGoalOutcome("needs_fix", "needs_fix", false)
                : DetermineGoalOutcome(publicSummary, codexResult, codexOutput);

            project = await RequireCurrentProjectAsync(project, CancellationToken.None);
            await File.WriteAllTextAsync(resultAbsolutePath, BuildResultLog(details.Session, nextGoal, runId, model, publicSummary, codexResult, codexOutput, now), Encoding.UTF8, CancellationToken.None);

            await _metadataStore.AddArtifactAsync(new ArtifactCreationCommand(runId, project.ProjectId, "prototype-iteration-goal-input", goalRelativePath, "Prototype iteration goal input"), CancellationToken.None);
            await _metadataStore.AddArtifactAsync(new ArtifactCreationCommand(runId, project.ProjectId, "prototype-iteration-goal-result", resultRelativePath, "Prototype iteration goal result"), CancellationToken.None);
            await _metadataStore.AddArtifactAsync(new ArtifactCreationCommand(runId, project.ProjectId, "prototype-iteration-goal-codex-output", codexOutputRelativePath, "Prototype iteration goal generation output"), CancellationToken.None);

            var evidenceJson = JsonSerializer.Serialize(new
            {
                run_type = RunType,
                session_id = details.Session.SessionId,
                goal_id = nextGoal.GoalId,
                goal_index = nextGoal.GoalIndex,
                model,
                goal_input = goalRelativePath,
                result_log = resultRelativePath,
                codex_output = codexOutputRelativePath,
                acceptance_validation = acceptanceValidation.Kind,
                acceptance_validation_status = acceptanceValidation.Status,
                godot_smoke_validation = godotSmokeValidation.ToEvidence()
            });
            await _metadataStore.CompleteRunAsync(runId, "completed", codexResult.ExitCode, codexResult.Stdout, codexResult.Stderr, evidenceJson, CancellationToken.None);
            await _metadataStore.RecordRunLlmAuditAsync(
                runId,
                "codex-cli",
                null,
                model,
                LlmUsageAuditJson.BuildCodexUsageJson(
                    operation: RunType,
                    model: model,
                    tokenUsage: CodexUsageExtractor.Extract(codexResult.Stdout, codexResult.Stderr),
                    runType: RunType,
                    projectId: project.ProjectId,
                    route: "execute-next-goal",
                    exitCode: codexResult.ExitCode,
                    providerBilling: providerBilling),
                CancellationToken.None);
            await _metadataStore.UpdateProjectIterationGoalStatusAsync(nextGoal.GoalId, goalOutcome.GoalStatus, publicSummary, goalOutcome.MarkCompleted ? now : null, CancellationToken.None);
            await _metadataStore.UpdateRunProgressAsync(
                runId,
                goalOutcome.ResultStatus,
                goalOutcome.GoalStatus,
                goalOutcome.GoalStatus == "succeeded"
                    ? $"任务 {nextGoal.GoalIndex} 已完成。"
                    : $"任务 {nextGoal.GoalIndex} 需要修复。",
                CancellationToken.None);

            var refreshed = await _metadataStore.GetLatestProjectIterationSessionAsync(projectId, CancellationToken.None);
            var hasNeedsFix = refreshed?.Goals.Any(goal => string.Equals(goal.Status, "needs_fix", StringComparison.Ordinal)) == true;
            var hasMoreGoals = refreshed?.Goals.Any(goal => string.Equals(goal.Status, "pending", StringComparison.Ordinal)) == true;
            var sessionStatus = hasNeedsFix ? "needs_fix" : hasMoreGoals ? "paused_for_review" : "completed";
            var sessionSummary = hasNeedsFix
                ? $"任务 {nextGoal.GoalIndex} 需要修复。请先修复当前任务，再决定是否继续后续任务。"
                : hasMoreGoals
                    ? $"任务 {nextGoal.GoalIndex} 已完成。请确认后决定是否继续任务 {nextGoal.GoalIndex + 1}。"
                    : "所有游戏模块任务已完成。";
            await _metadataStore.UpdateProjectIterationSessionStatusAsync(
                details.Session.SessionId,
                sessionStatus,
                nextGoal.GoalIndex,
                sessionSummary,
                refreshed?.Session.LatestEvaluationJson ?? details.Session.LatestEvaluationJson,
                hasNeedsFix || hasMoreGoals ? null : now,
                CancellationToken.None);
            project = await RequireCurrentProjectAsync(project, CancellationToken.None);
            PrototypeIterationPlanningAnalysisUpdater.Refresh(_stateWriter, project, iterationPlanState, nextGoal, goalOutcome.GoalStatus, publicSummary, now, sessionSummary);
            _stateWriter.WriteExecuteNextGoalState(project, nextGoal.GoalIndex, new
            {
                route = "execute-next-goal",
                game_type_profile = routeProfile,
                source_boundary = "gdd_derived_contract_only_after_gdd_generation",
                project_id = project.ProjectId,
                session_id = details.Session.SessionId,
                goal_id = nextGoal.GoalId,
                goal_index = nextGoal.GoalIndex,
                run_id = runId,
                status = goalOutcome.ResultStatus,
                iteration_session_status = sessionStatus,
                iteration_goal_status = goalOutcome.GoalStatus,
                summary = publicSummary,
                godot_smoke_validation = godotSmokeValidation.ToEvidence(),
                consumed = new
                {
                    project_readme = !string.IsNullOrWhiteSpace(projectReadme),
                    project_execution_guide = !string.IsNullOrWhiteSpace(projectExecutionGuide),
                    project_execution_guide_path = PrototypeRouteStateWriter.ProjectExecutionGuideRelativePath,
                    prototype_contract = !string.IsNullOrWhiteSpace(prototypeContract.Json),
                    prototype_contract_path = prototypeContract.RelativePath,
                    prototype_route_state = true,
                    iteration_plan_route_state = !string.IsNullOrWhiteSpace(iterationPlanState)
                },
                updated_utc = DateTimeOffset.UtcNow.ToString("O")
            });

            return new PrototypeIterationGoalExecutionResult(
                details.Session.SessionId,
                nextGoal.GoalId,
                runId,
                goalOutcome.ResultStatus,
                sessionSummary,
                nextGoal.GoalIndex,
                hasMoreGoals,
                sessionStatus);
        }
        catch (OperationCanceledException)
        {
            var failure = "本轮任务执行超时，请缩小任务范围后重试。";
            var evidenceJson = JsonSerializer.Serialize(new
            {
                run_type = RunType,
                failure_code = "prototype_iteration_goal_timeout",
                session_id = details.Session.SessionId,
                goal_id = nextGoal.GoalId
            });
            await _metadataStore.CompleteRunAsync(runId, "failed", 408, "", $"Prototype iteration goal exceeded the {_executionTimeout.TotalSeconds:0} second timeout.", evidenceJson, CancellationToken.None);
            await _metadataStore.UpdateRunProgressAsync(runId, "failed", "timeout", failure, CancellationToken.None);
            await _metadataStore.UpdateProjectIterationGoalStatusAsync(nextGoal.GoalId, "failed", failure, null, CancellationToken.None);
            await _metadataStore.UpdateProjectIterationSessionStatusAsync(details.Session.SessionId, "paused_for_review", nextGoal.GoalIndex, failure, details.Session.LatestEvaluationJson, null, CancellationToken.None);
            return new PrototypeIterationGoalExecutionResult(details.Session.SessionId, nextGoal.GoalId, runId, "failed", failure, nextGoal.GoalIndex, true, "paused_for_review");
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            var failure = "本轮任务执行失败，请稍后重试。";
            var evidenceJson = JsonSerializer.Serialize(new
            {
                run_type = RunType,
                failure_code = "prototype_iteration_goal_failed",
                session_id = details.Session.SessionId,
                goal_id = nextGoal.GoalId
            });
            await _metadataStore.CompleteRunAsync(runId, "failed", 500, "", ex.Message, evidenceJson, CancellationToken.None);
            await _metadataStore.UpdateRunProgressAsync(runId, "failed", "error", failure, CancellationToken.None);
            await _metadataStore.UpdateProjectIterationGoalStatusAsync(nextGoal.GoalId, "failed", failure, null, CancellationToken.None);
            await _metadataStore.UpdateProjectIterationSessionStatusAsync(details.Session.SessionId, "paused_for_review", nextGoal.GoalIndex, failure, details.Session.LatestEvaluationJson, null, CancellationToken.None);
            return new PrototypeIterationGoalExecutionResult(details.Session.SessionId, nextGoal.GoalId, runId, "failed", failure, nextGoal.GoalIndex, true, "paused_for_review");
        }
        finally
        {
            await _metadataStore.ReleaseRunnerLockAsync(project.ProjectId, runId, CancellationToken.None);
        }
        }
    }

    // ADR-0061 AD19: queue/executor completion cannot retain project or path authority.
    private async Task<ProjectSnapshot> RequireCurrentProjectAsync(ProjectSnapshot supplied, CancellationToken cancellationToken)
    {
        var current = await _metadataStore.GetProjectSnapshotAsync(supplied.ProjectId, cancellationToken)
            ?? throw new UnauthorizedAccessException("current_project_required");
        var comparison = OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
        bool SamePath(string left, string right) => string.Equals(Path.GetFullPath(left), Path.GetFullPath(right), comparison);
        if (current.AccountId != supplied.AccountId || current.WorkspaceId != supplied.WorkspaceId ||
            !SamePath(current.WorkspaceRootPath, supplied.WorkspaceRootPath) || !SamePath(current.RepoPath, supplied.RepoPath) ||
            !SamePath(current.RuntimePath, supplied.RuntimePath) || !SamePath(current.MetaPath, supplied.MetaPath))
            throw new UnauthorizedAccessException("current_project_paths_required");
        return current;
    }

    private async Task<PrototypeIterationGoalExecutionResult> FailRunClaimAsync(
        ProjectSnapshot project,
        ProjectIterationSessionDetails details,
        ProjectIterationGoalSnapshot goal,
        string runId,
        Exception exception,
        int exitCode)
    {
        const string failure = "本轮任务未能建立执行声明，请稍后重试。";
        var evidenceJson = JsonSerializer.Serialize(new
        {
            run_type = RunType,
            failure_code = "prototype_iteration_goal_claim_failed",
            session_id = details.Session.SessionId,
            goal_id = goal.GoalId
        });
        try
        {
            await _metadataStore.CompleteRunAsync(runId, "failed", exitCode, "", exception.Message, evidenceJson, CancellationToken.None);
            await _metadataStore.UpdateRunProgressAsync(runId, "failed", "claim", failure, CancellationToken.None);
            await _metadataStore.UpdateProjectIterationGoalStatusAsync(goal.GoalId, "failed", failure, null, CancellationToken.None);
            await _metadataStore.UpdateProjectIterationSessionStatusAsync(details.Session.SessionId, "paused_for_review", goal.GoalIndex, failure, details.Session.LatestEvaluationJson, null, CancellationToken.None);
        }
        finally
        {
            await _metadataStore.ReleaseRunnerLockAsync(project.ProjectId, runId, CancellationToken.None);
        }

        return new PrototypeIterationGoalExecutionResult(
            details.Session.SessionId,
            goal.GoalId,
            runId,
            "failed",
            failure,
            goal.GoalIndex,
            true,
            "paused_for_review");
    }

    private static PrototypeIterationPlanSourceHashes ToIterationPlanSourceHashes(PrototypeContractStatusResult status)
    {
        return new PrototypeIterationPlanSourceHashes(
            status.SourceGddHash,
            status.SourceSceneRouteHash,
            status.SourceRequirementMapHash,
            status.ContractHash,
            status.SourceContractSnapshotHash,
            status.SourceGodotUiContractHash,
            status.SourceUiStyleContractHash,
            status.UiStyleSnapshotHash);
    }

    private async Task RecordPreflightDiagnosticAsync(
        ProjectSnapshot project,
        IterationPlanExecutionPreflightResult preflight,
        string iterationPlanState,
        CancellationToken cancellationToken)
    {
        var sourceHashRef = ReadIterationPlanString(iterationPlanState, "source_hash_ref");
        var planHash = ReadIterationPlanString(iterationPlanState, "plan_hash");
        var stableSourceHashRef = string.IsNullOrWhiteSpace(sourceHashRef) ? "no-source" : sourceHashRef;
        var stablePlanHash = string.IsNullOrWhiteSpace(planHash) ? "no-plan" : planHash;
        var existing = await _metadataStore.ListCurrentProjectPlanningDiagnosticsAsync(
            new ProjectDiagnosticSpoolQuery(
                "unresolved",
                project.AccountId,
                project.ProjectId,
                "execute-next-goal",
                preflight.DomainCode,
                "P1",
                500),
            cancellationToken);
        if (existing.Any(row => HasDiagnosticScope(row.SourceRefsJson, stableSourceHashRef, stablePlanHash)))
        {
            return;
        }

        var evidenceJson = JsonSerializer.Serialize(new[]
        {
            new { kind = "sidecar", @ref = "meta/routes/iteration-plan/latest.json" },
            new { kind = "source_hash_ref", @ref = stableSourceHashRef },
            new { kind = "plan_hash", @ref = stablePlanHash }
        });
        await _metadataStore.RecordProjectDiagnosticSpoolEntryAsync(
            new ProjectDiagnosticSpoolCommand(
                project.AccountId,
                project.ProjectId,
                "execute-next-goal",
                preflight.DomainCode,
                "P1",
                preflight.Summary,
                evidenceJson,
                "meta/routes/iteration-plan/latest.json",
                ProjectNameSnapshot: project.Name,
                SourceRefsJson: evidenceJson,
                RetentionClass: "unresolved_blocker",
                RemediationHintId: preflight.DomainCode,
                DedupeScopeKey: ProjectDiagnosticScopeKey.Compute(stableSourceHashRef, stablePlanHash)),
            cancellationToken);
    }

    private async Task RecordEarlySourceDiagnosticAsync(
        ProjectSnapshot project,
        string domainCode,
        string summary,
        string iterationPlanState,
        string sourceHashRef,
        CancellationToken cancellationToken)
    {
        var planHash = ReadIterationPlanString(iterationPlanState, "plan_hash");
        var stableSourceHashRef = string.IsNullOrWhiteSpace(sourceHashRef) ? "no-source" : sourceHashRef;
        var stablePlanHash = string.IsNullOrWhiteSpace(planHash) ? "no-plan" : planHash;
        var existing = await _metadataStore.ListCurrentProjectPlanningDiagnosticsAsync(
            new ProjectDiagnosticSpoolQuery("unresolved", project.AccountId, project.ProjectId, "execute-next-goal", domainCode, "P1", 100),
            cancellationToken);
        if (existing.Any(row => HasDiagnosticScope(row.SourceRefsJson, stableSourceHashRef, stablePlanHash)))
        {
            return;
        }

        var sourceRefsJson = JsonSerializer.Serialize(new[]
        {
            new { kind = "sidecar", @ref = "meta/routes/iteration-plan/latest.json" },
            new { kind = "source_hash_ref", @ref = stableSourceHashRef },
            new { kind = "plan_hash", @ref = stablePlanHash }
        });
        await _metadataStore.RecordProjectDiagnosticSpoolEntryAsync(
            new ProjectDiagnosticSpoolCommand(
                project.AccountId,
                project.ProjectId,
                "execute-next-goal",
                domainCode,
                "P1",
                summary,
                JsonSerializer.Serialize(new[] { "meta/routes/iteration-plan/latest.json" }),
                "meta/routes/iteration-plan/latest.json",
                ProjectNameSnapshot: project.Name,
                SourceRefsJson: sourceRefsJson,
                RetentionClass: "unresolved_blocker",
                RemediationHintId: domainCode,
                DedupeScopeKey: ProjectDiagnosticScopeKey.Compute(stableSourceHashRef, stablePlanHash)),
            cancellationToken);
    }

    internal static bool HasDiagnosticScope(string sourceRefsJson, string sourceHashRef, string planHash)
    {
        try
        {
            using var document = JsonDocument.Parse(sourceRefsJson);
            if (document.RootElement.ValueKind != JsonValueKind.Array)
            {
                return false;
            }

            var refs = document.RootElement.EnumerateArray()
                .Where(static item => item.ValueKind == JsonValueKind.Object)
                .Select(static item => new
                {
                    Kind = item.TryGetProperty("kind", out var kind) ? kind.GetString() ?? "" : "",
                    Ref = item.TryGetProperty("ref", out var reference) ? reference.GetString() ?? "" : ""
                })
                .ToArray();
            return refs.Any(item => item.Kind == "source_hash_ref" && item.Ref == sourceHashRef) &&
                   refs.Any(item => item.Kind == "plan_hash" && item.Ref == planHash);
        }
        catch (JsonException)
        {
            return false;
        }
    }

    private static string ReadIterationPlanHash(string stateJson)
    {
        try
        {
            using var document = JsonDocument.Parse(stateJson);
            return document.RootElement.TryGetProperty("plan_hash", out var value) && value.ValueKind == JsonValueKind.String
                ? value.GetString() ?? ""
                : "";
        }
        catch (JsonException)
        {
            return "";
        }
    }

    private static string ReadIterationPlanString(string stateJson, string propertyName)
    {
        try
        {
            using var document = JsonDocument.Parse(stateJson);
            return document.RootElement.TryGetProperty(propertyName, out var value) && value.ValueKind == JsonValueKind.String
                ? value.GetString() ?? ""
                : "";
        }
        catch (JsonException)
        {
            return "";
        }
    }

    private static PrototypeIterationGoalExecutionResult? BuildBlockingEvaluationResult(ProjectIterationSessionDetails details)
    {
        if (details.LatestEvaluation is null)
        {
            return null;
        }

        var decision = details.LatestEvaluation.Decision.Trim().ToLowerInvariant();
        var nextGoal = details.Goals.FirstOrDefault(goal => string.Equals(goal.Status, "pending", StringComparison.Ordinal));
        var goalId = nextGoal?.GoalId ?? "";
        var goalIndex = nextGoal?.GoalIndex ?? details.Session.CurrentGoalIndex;
        var hasMoreGoals = details.Goals.Any(goal => string.Equals(goal.Status, "pending", StringComparison.Ordinal));
        if (string.Equals(decision, "should_refine_plan", StringComparison.Ordinal) &&
            IsStaleJrpgOpeningFirstBoundaryEvaluation(details, nextGoal))
        {
            return null;
        }

        return decision switch
        {
            "should_refine_plan" => new PrototypeIterationGoalExecutionResult(
                details.Session.SessionId,
                goalId,
                "",
                "plan_needs_refinement",
                "当前游戏模块评估建议先重拆计划，系统已停止执行旧目标。请按评估建议重新生成游戏模块。",
                goalIndex,
                hasMoreGoals,
                "plan_needs_refinement"),
            "llm_failed" => new PrototypeIterationGoalExecutionResult(
                details.Session.SessionId,
                goalId,
                "",
                "plan_evaluation_failed",
                "当前游戏模块评估失败，系统已停止执行旧目标。请先修复评估调用并重新评估计划。",
                goalIndex,
                hasMoreGoals,
                "plan_evaluation_failed"),
            "blocked_by_current_goal" => new PrototypeIterationGoalExecutionResult(
                details.Session.SessionId,
                goalId,
                "",
                "blocked_by_current_goal",
                "当前评估显示已有任务阻塞，系统已停止执行下一任务。请先处理当前阻塞项。",
                goalIndex,
                hasMoreGoals,
                "needs_fix"),
            _ => null
        };
    }

    private static bool IsStaleJrpgOpeningFirstBoundaryEvaluation(
        ProjectIterationSessionDetails details,
        ProjectIterationGoalSnapshot? nextGoal)
    {
        if (nextGoal is null)
        {
            return false;
        }

        var openingGoal = details.Goals.FirstOrDefault(goal =>
            ContainsAny(string.Join(" ", goal.Title, goal.Description, goal.AcceptanceHint), "JRPG First Loop: opening context and player objective", "opening context"));
        if (openingGoal is null || !string.Equals(openingGoal.Status, "succeeded", StringComparison.Ordinal))
        {
            return false;
        }

        var fieldGoal = details.Goals.FirstOrDefault(goal =>
            ContainsAny(string.Join(" ", goal.Title, goal.Description, goal.AcceptanceHint), "JRPG First Loop: field navigation and stable control", "field navigation", "stable control", "Start Adventure", "visible MapScene"));
        if (fieldGoal is null)
        {
            return false;
        }

        var evaluationText = string.Join(" ", details.LatestEvaluation?.Reason, details.LatestEvaluation?.Summary);
        return ContainsAny(evaluationText, "Start Adventure", "visible MapScene", "visible map", "stable movement", "acceptance boundary", "step 1");
    }

    private static bool ContainsAny(string? text, params string[] needles)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return false;
        }

        return needles.Any(needle => text.Contains(needle, StringComparison.OrdinalIgnoreCase));
    }

    private async Task<HostedProcessCommand> BuildCodexCommandAsync(
        string prompt,
        string outputPath,
        string model,
        ProjectSnapshot project,
        string runId,
        CancellationToken cancellationToken)
    {
        HostedContextEnvelope? envelope = null;
        if (_contextManifestIssuer is not null)
        {
            var snapshotId = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(string.Join(
                "\n",
                project.ProjectId,
                project.AccountId,
                runId,
                "codex:prototype-iteration-goal",
                prompt)))).ToLowerInvariant();
            envelope = await _contextManifestIssuer.IssueAsync(
                new HostedContextManifestIssue(
                    project.AccountId,
                    project.ProjectId,
                    "codex:prototype-iteration-goal",
                    snapshotId,
                    "prototype-iteration-goal.v1",
                    TimeSpan.FromMinutes(5),
                    prompt,
                    runId,
                    "workspace-write",
                    [project.RepoPath],
                    [outputPath]),
                cancellationToken);
        }

        return await CodexHostedProcessCommandFactory.BuildAsync(new CodexHostedProcessRequest(
            project.RepoPath,
            outputPath,
            prompt,
            model,
            ReasoningEffort,
            OperationKey: "codex:prototype-iteration-goal",
            ContextEnvelope: envelope),
            _contextGatePolicy,
            _contextManifestValidator,
            cancellationToken);
    }

    private async Task<string> ResolveBillingApiKeyNameAsync(string accountId, CancellationToken cancellationToken)
    {
        return await (_keyPoolService?.ResolveKeyNameForAccountAsync(accountId, cancellationToken) ?? Task.FromResult<string?>(null))
               ?? accountId;
    }

    private async Task<AiCodeMirrorRuntimeCredential> ResolveRuntimeCredentialAsync(string accountId, CancellationToken cancellationToken)
    {
        if (_keyPoolService is null)
        {
            return new AiCodeMirrorRuntimeCredential(accountId, null, null);
        }

        var credential = await _keyPoolService.ResolveRuntimeCredentialForAccountAsync(accountId, cancellationToken);
        return credential.BillingKeyName is null && credential.CodexHomePath is null
            ? new AiCodeMirrorRuntimeCredential(accountId, null, null)
            : credential;
    }

    private static string CreateRuntimeOutputPath(string projectRepoPath, string runId)
    {
        var root = Path.Combine(projectRepoPath, "logs", "phase-a-iteration", ".runtime", runId);
        Directory.CreateDirectory(root);
        return Path.Combine(root, "codex-output.txt");
    }

    private static string BuildPrompt(
        ProjectSnapshot project,
        GameTypeRouteProfile routeProfile,
        ProjectIterationSessionSnapshot session,
        ProjectIterationGoalSnapshot goal,
        string projectReadme,
        string projectExecutionGuide,
        PrototypeContractSnapshot prototypeContract,
        string prototypeState,
        string iterationPlanState)
    {
        var platformAcceptanceBlock = PrototypeGoalAcceptancePromptBuilder.Build(project, goal);
        var physicsPolicyBlock = BuildGoalPhysicsPromptBlock(project, session, goal);

        return $"""
            You are running the Phase A execute-next-goal top-level route.
            {PrototypeRouteSkillPolicy.BuildPromptBlock(project)}

            Mandatory rules:
            - RouteProfileId: {routeProfile.ProfileId}
            - RouteSetId: {routeProfile.RouteSetId}
            - ExecutorId: {routeProfile.ExecutorId}
            - Use this game-type executor protocol for the current task only.
            - Execute only the current task. Do not expand into later tasks.
            - Use Prototype Chapter 6 Lite semantics: read recovery context first, execute one step, leave structured route state, and do not create Taskmaster triplets, formal acceptance files, overlays, architecture contracts, or Chapter 6 review pipeline artifacts.
            - Consume Project README, Project Execution Guide, prototype route state, and iteration plan route state below only as read-only recovery context.
            - The Project Execution Guide is the project-level /new recovery protocol. Use it to locate artifacts and restore route context when no conversational memory is available.
            - Use the prototype route state as the baseline implementation and recovery context, not as a repair target.
            - Use the iteration plan route state as the ordered plan contract, not as a repair target.
            - Do not read or use needs-fix state from another step.
            - Unless the current goal explicitly requires it, do not edit PhaseA.Platform/**, PhaseA.Platform.Tests/**, scripts/**, docs/**, runtime/**, or cloud control-plane files.
            - If the current task is a gameplay/Godot/RPG task, repair gameplay files only and verify the gameplay acceptance described by AcceptanceHint.
            - Repository shape for Godot C#: the build project is root-level GodotGame.csproj. Game.Godot/ is a runtime scene/script directory, not a standalone C# project. Do not invoke Game.Godot/Game.Godot.csproj.
            - Main.tscn SOP for prototype goals: root-level VBox, Overlays, and ScreenRoot must exist and default to visible = false. This is mandatory for final/full-playable acceptance and should be preserved by earlier goals.
            - Do not run dotnet build, dotnet test, Godot prewarm, or GdUnit from this route. Local validation commands can write locked obj/bin/.godot files. The platform will run isolated acceptance validation after you finish.
            - Do not launch Godot, game engines, GUI applications, or long-running smoke tests in this cloud route. The platform will run acceptance validation after you finish.
            - Prefer fast code-level validation only. If deeper runtime validation is needed, report it in VERIFY/REMAINING instead of starting a long-running process.
            - Platform route or recovery tests passing does not prove a gameplay task is complete.
            - Prefer the smallest working change that completes this task.
            - Prototype component preference is soft and prototype-only: prefer PrototypeRoot for orchestration, State/Data for data, Systems for gameplay calculation, and View components such as HudView, MapView, BattleView, RewardView, ActorView, or LogView for UI/visual feedback.
            - Treat Godot components as Node/scene responsibility boundaries, not ECS. Do not introduce ECS, EntityComponent, IComponent, or a new framework.
            - Prefer exported NodePath fields or one local binding method for stable scene references instead of repeating long GetNode("CanvasLayer/...") strings across gameplay methods.
            - Inside one prototype, prefer direct method calls, Godot signals, or C# events between local components. Use EventBus only for true cross-route/global notifications or future promotion candidates.
            - When the current goal touches visuals, assets, HUD, maps, battle, rewards, or logs, map the work to component slots such as HudView, MapView, BattleView, RewardView, ActorView, LogView, or InventoryView.
            - If blocked, report the blocker directly instead of modifying unrelated infrastructure.
            - The final answer must be safe for browser users: no paths, command lines, script names, log names, or environment variable names.
            - If this task is too large, complete only the core part and explicitly mark what remains.
            - Browser-facing output must be Simplified Chinese. Keep only machine protocol tokens such as STATUS: completed|needs_fix in English.

            {PrototypeGameplayPromptGuards.BuildCombatPressureGuardPromptBlock()}

            {physicsPolicyBlock}

            Project:
            - ProjectId: {project.ProjectId}
            - Name: {project.Name}
            - GameName: {project.GameName}
            - GameType: {project.GameTypeSource}

            Project README:
            {TrimForPrompt(projectReadme)}

            Project Execution Guide:
            {TrimForPrompt(projectExecutionGuide)}

            {PrototypeContractService.BuildPromptBlock(prototypeContract)}

            Prototype route state:
            {TrimForPrompt(prototypeState)}

            Iteration plan route state:
            {TrimForPrompt(iterationPlanState)}

            Overall game-module objective:
            {session.OverallGoal}

            Current task:
            - GoalIndex: {goal.GoalIndex}
            - Title: {goal.Title}
            - Description: {goal.Description}
            - AcceptanceHint: {goal.AcceptanceHint}

            {platformAcceptanceBlock}

            Output format:
            STATUS: completed|needs_fix
            SUMMARY: 用 2-4 句中文说明当前任务是否完成，以及对用户有什么变化。
            CHANGED: 用 1-3 行中文列出本轮实际完成的改动。
            VERIFY: 用 1-3 行中文说明验证结果。
            REMAINING: 若未完全完成，用中文列出剩余阻塞；若已完成，写 none。
            """;
    }

    private static string BuildGoalInput(
        ProjectIterationSessionSnapshot session,
        ProjectIterationGoalSnapshot goal,
        string projectReadme,
        string projectExecutionGuide,
        PrototypeContractSnapshot prototypeContract,
        string prototypeState,
        string iterationPlanState,
        string now)
    {
        return $"""
            # Iteration Goal Input

            Route: execute-next-goal
            SessionId: {session.SessionId}
            OverallGoal: {session.OverallGoal}
            GoalIndex: {goal.GoalIndex}
            Title: {goal.Title}
            CreatedAtUtc: {now}

            ## Description

            {goal.Description}

            ## Acceptance Hint

            {goal.AcceptanceHint}

            ## Physics Embodiment Policy

            {BuildGoalPhysicsPromptBlock(null, session, goal)}

            ## Project README

            {TrimForPrompt(projectReadme)}

            ## Project Execution Guide

            {TrimForPrompt(projectExecutionGuide)}

            ## Project Prototype Contract

            {TrimForPrompt(PrototypeContractService.BuildPromptBlock(prototypeContract))}

            ## Prototype Route State

            {TrimForPrompt(prototypeState)}

            ## Iteration Plan Route State

            {TrimForPrompt(iterationPlanState)}
            """;
    }

    private static string BuildPrompt(ProjectSnapshot project, ProjectIterationSessionSnapshot session, ProjectIterationGoalSnapshot goal)
    {
        var physicsPolicyBlock = BuildGoalPhysicsPromptBlock(project, session, goal);
        return $"""
            你正在执行积木云 Phase A 的单目标迭代任务。

            Mandatory rules:
            - 这次只处理当前任务，不要顺手扩展到后续任务。
            - 直接围绕当前任务实现，不要先做任务恢复、仓库导览、规则总结或工作流巡检。
            - 除非当前任务明确要求，否则不要读取或总结 AGENTS.md、decision-logs、execution-plans、active-task、session recovery 一类文件。
            - 除非当前任务明确要求，否则不要修改 PhaseA.Platform/**、PhaseA.Platform.Tests/**、scripts/**、docs/** 这些云端控制台与工具链文件。
            - 历史摘要、路由状态和恢复信息只用于定位上下文，不是本轮修复任务。
            - 不要把平台路由、恢复语义、文档、脚本或控制台测试当作玩法任务的完成证据。
            - 如果当前任务是玩法/Godot/RPG 任务，必须围绕 Title、Description、AcceptanceHint 中的玩法验收完成并验证。
            - 优先用最小改动完成任务。
            - 如果被阻塞，直接报告阻塞原因，不要改无关基础设施。
            - 完成后输出面向浏览器用户的简明结果，不要包含路径、命令、脚本名、日志名、环境变量。
            - 如果当前任务过大，只完成最核心的一部分，并明确指出仍未完成的点。
            - 面向浏览器用户的 SUMMARY/CHANGED/VERIFY/REMAINING 必须使用中文；只有 STATUS: completed|needs_fix 这类机器协议值保持英文。

            {PrototypeGameplayPromptGuards.BuildCombatPressureGuardPromptBlock()}

            {physicsPolicyBlock}

            项目：
            - ProjectId: {project.ProjectId}
            - Name: {project.Name}
            - GameName: {project.GameName}
            - GameType: {project.GameTypeSource}

            本次会话总任务：
            {session.OverallGoal}

            当前任务：
            - GoalIndex: {goal.GoalIndex}
            - Title: {goal.Title}
            - Description: {goal.Description}
            - AcceptanceHint: {goal.AcceptanceHint}

            你必须直接围绕这个任务做实现或修正，不要先做任务恢复、工作流巡检、仓库导览、规则总结，除非当前任务明确要求那样做。

            输出格式：
            STATUS: completed|needs_fix
            SUMMARY: 用 2-4 句说明当前任务是否完成，以及对用户有什么变化
            CHANGED: 用 1-3 行列出本轮实际完成的改动
            VERIFY: 用 1-3 行说明如何验证
            REMAINING: 若未完全完成，写出剩余问题；若已完成，写 none
            """;
    }

    private static string BuildGoalPhysicsPromptBlock(ProjectSnapshot? project, ProjectIterationSessionSnapshot session, ProjectIterationGoalSnapshot goal)
    {
        var source = string.Join("\n", session.OverallGoal, goal.Title, goal.Description, goal.AcceptanceHint);
        if (project is not null)
        {
            return PrototypePhysicsRequirementPolicy.BuildPromptBlock(project, source);
        }

        var syntheticProject = new ProjectSnapshot(
            ProjectId: "",
            AccountId: "",
            Name: "",
            GameName: "",
            GameTypeSource: "",
            TemplateRuleId: "",
            LlmBindingRequired: false,
            AllowedWorkflowsJson: "[]",
            BootstrapStatus: "",
            BootstrapError: null,
            WorkspaceId: "",
            WorkspaceRootPath: "",
            RepoPath: "",
            RuntimePath: "",
            MetaPath: "");
        return PrototypePhysicsRequirementPolicy.BuildPromptBlock(syntheticProject, source);
    }

    private static string BuildGoalInput(ProjectIterationSessionSnapshot session, ProjectIterationGoalSnapshot goal, string now)
    {
        return $"""
            # Iteration Goal Input

            SessionId: {session.SessionId}
            OverallGoal: {session.OverallGoal}
            GoalIndex: {goal.GoalIndex}
            Title: {goal.Title}
            CreatedAtUtc: {now}

            ## Description

            {goal.Description}

            ## Acceptance Hint

            {goal.AcceptanceHint}
            """;
    }

    private static string BuildResultLog(
        ProjectIterationSessionSnapshot session,
        ProjectIterationGoalSnapshot goal,
        string runId,
        string model,
        string summary,
        HostedProcessResult codexResult,
        string codexOutput,
        string completedAt)
    {
        return $"""
            # Iteration Goal Result

            SessionId: {session.SessionId}
            GoalId: {goal.GoalId}
            GoalIndex: {goal.GoalIndex}
            RunId: {runId}
            Model: {model}
            CompletedAtUtc: {completedAt}

            ## Goal

            {goal.Title}

            {goal.Description}

            ## Summary

            {summary}

            ## Codex Stdout

            {codexResult.Stdout}

            ## Codex Stderr

            {codexResult.Stderr}

            ## Codex Output

            {codexOutput}
            """;
    }

    private static string BuildAssistantMessage(ProjectIterationGoalSnapshot goal, HostedProcessResult codexResult, string codexOutput)
    {
        var result = !string.IsNullOrWhiteSpace(codexOutput)
            ? codexOutput.Trim()
            : FirstNonEmpty(codexResult.Stdout, codexResult.Stderr, "本轮没有生成公开摘要。");
        var publicResult = PublicChatSanitizer.Sanitize(result);
        if (string.IsNullOrWhiteSpace(publicResult))
        {
            publicResult = "本轮没有生成公开摘要。";
        }

        return $"""
            任务 {goal.GoalIndex} 已执行。

            本轮任务：
            {goal.Title}

            完成报告：
            {publicResult}
            """;
    }

    private static IterationGoalOutcome DetermineGoalOutcome(string publicSummary, HostedProcessResult codexResult, string codexOutput)
    {
        var structuredStatus = ParseStructuredStatus(codexOutput)
            ?? ParseStructuredStatus(codexResult.Stdout)
            ?? ParseStructuredStatus(codexResult.Stderr);

        if (string.Equals(structuredStatus, "needs_fix", StringComparison.OrdinalIgnoreCase))
        {
            return new IterationGoalOutcome("needs_fix", "needs_fix", false);
        }

        if (codexResult.ExitCode != 0)
        {
            return new IterationGoalOutcome("needs_fix", "needs_fix", false);
        }

        var text = string.Join("\n", new[] { codexOutput, codexResult.Stdout, codexResult.Stderr }
                .Where(value => !string.IsNullOrWhiteSpace(value)))
            .Trim()
            .ToLowerInvariant();

        var needsFixMarkers = new[]
        {
            "\u672a\u5b8c\u6210",
            "\u6ca1\u80fd\u5b8c\u6210",
            "\u9700\u8981\u4fee\u590d",
            "\u65e0\u6cd5\u5b8c\u6210\u9a8c\u8bc1",
            "\u6ca1\u80fd\u5b8c\u6210\u91cd\u8dd1\u9a8c\u8bc1",
            "\u5148\u4fee\u590d",
            "\u9a8c\u8bc1\u6ca1\u8dd1\u901a",
            "\u9a8c\u8bc1\u672a\u901a\u8fc7",
            "\u9a8c\u8bc1\u5931\u8d25",
            "\u6d4b\u8bd5\u5931\u8d25",
            "\u88ab\u73b0\u6709\u65e5\u5fd7\u6587\u4ef6\u6743\u9650\u62e6\u4f4f",
            "\u65e0\u6cd5\u5199\u5165",
            "\u6743\u9650\u62e6\u4f4f",
            "failed to write",
            "permission denied",
            "access denied",
            "verification failed",
            "validation failed",
            "test failed",
            "tests failed",
            "could not verify",
            "unable to verify",
            "blocked by",
            "cannot complete",
            "could not complete",
            "not completed"
        };

        if (string.Equals(structuredStatus, "completed", StringComparison.OrdinalIgnoreCase))
        {
            return HasBlockingEvidence(text) || !HasCompletionEvidence(codexOutput)
                ? new IterationGoalOutcome("needs_fix", "needs_fix", false)
                : new IterationGoalOutcome("succeeded", "completed", true);
        }

        if (needsFixMarkers.Any(marker => text.Contains(marker.ToLowerInvariant(), StringComparison.Ordinal)))
        {
            return new IterationGoalOutcome("needs_fix", "needs_fix", false);
        }

        return new IterationGoalOutcome("succeeded", "completed", true);
    }

    private static string AppendAcceptanceValidationSummary(string publicSummary, ProjectIterationGoalSnapshot goal)
    {
        return $"""
            {publicSummary.Trim()}

            平台验收：
            任务 {goal.GoalIndex} 已通过平台验收。当前任务可以进入下一步。
            """;
    }

    private static string AppendAcceptanceValidationEvidence(string codexOutput)
    {
        var prefix = string.IsNullOrWhiteSpace(codexOutput) ? "" : codexOutput.Trim() + Environment.NewLine + Environment.NewLine;
        return prefix + """
            STATUS: completed
            VERIFY: Platform acceptance validation passed for the current gameplay goal.
            REMAINING: none
            """;
    }

    private static string AppendAcceptanceValidationFailure(
        string publicSummary,
        ProjectIterationGoalSnapshot goal,
        PrototypeGoalAcceptanceValidationResult validation)
    {
        var publicDetails = BuildPublicAcceptanceValidationDetails(validation);
        return $"""
            {publicSummary.Trim()}

            平台验收：
            任务 {goal.GoalIndex} 没有通过平台验收，当前任务仍保持需要修复。
            原因：{validation.Reason ?? validation.Status}
            详情：{publicDetails}
            """;
    }

    private static string BuildPublicAcceptanceValidationDetails(PrototypeGoalAcceptanceValidationResult validation)
    {
        if (string.Equals(validation.Reason, "core_tests_failed", StringComparison.OrdinalIgnoreCase) &&
            IsCoreTestPackageReferenceFailure(validation.Details))
        {
            return "核心测试项目缺少测试框架包引用。请先修复 Game.Core.Tests 的 xunit、xunit.runner.visualstudio、FluentAssertions、Microsoft.NET.Test.Sdk 等 PackageReference，再继续玩法任务。";
        }

        var sanitized = PublicChatSanitizer.Sanitize(validation.Details);
        return string.IsNullOrWhiteSpace(sanitized)
            ? "请根据当前平台验收原因修复对应阻塞项。"
            : sanitized;
    }

    private static bool IsCoreTestPackageReferenceFailure(string? details)
    {
        if (string.IsNullOrWhiteSpace(details))
        {
            return false;
        }

        return details.Contains("CS0246", StringComparison.OrdinalIgnoreCase) &&
               (details.Contains("Xunit", StringComparison.OrdinalIgnoreCase) ||
                details.Contains("FluentAssertions", StringComparison.OrdinalIgnoreCase));
    }

    private static string AppendAcceptanceValidationFailureEvidence(
        string codexOutput,
        PrototypeGoalAcceptanceValidationResult validation)
    {
        var prefix = string.IsNullOrWhiteSpace(codexOutput) ? "" : codexOutput.Trim() + Environment.NewLine + Environment.NewLine;
        return $"""
            {prefix}STATUS: needs_fix
            VERIFY: Platform acceptance validation failed for the current gameplay goal.
            REASON: {validation.Reason ?? validation.Status}
            DETAILS: {validation.Details ?? "none"}
            """;
    }

    private static string AppendGodotSmokeValidationSummary(
        string publicSummary,
        ProjectIterationGoalSnapshot goal,
        PrototypeGoalGodotSmokeValidationResult validation)
    {
        return $"""
            {publicSummary.Trim()}

            平台引擎验收：
            任务 {goal.GoalIndex} 已通过 Godot smoke 验证。
            """;
    }

    private static string AppendGodotSmokeValidationFailure(
        string publicSummary,
        PrototypeGoalGodotSmokeValidationResult validation)
    {
        return $"""
            {publicSummary.Trim()}

            平台引擎验收：
            STATUS: needs_fix
            VERIFY: Godot smoke 验证未通过。
            REMAINING: 继续修复当前玩法任务，直到 Godot smoke 验证通过。
            REASON: {validation.Smoke.Reason}
            """;
    }

    private static string AppendGodotSmokeValidationEvidence(string codexOutput)
    {
        var prefix = string.IsNullOrWhiteSpace(codexOutput) ? "" : codexOutput.Trim() + Environment.NewLine + Environment.NewLine;
        return prefix + """
            VERIFY: Godot smoke validation passed for the current gameplay goal.
            REMAINING: none
            """;
    }

    private static bool HasBlockingEvidence(string normalizedText)
    {
        var blockingMarkers = new[]
        {
            "failed to write",
            "permission denied",
            "access denied",
            "verification failed",
            "validation failed",
            "test failed",
            "tests failed",
            "could not verify",
            "unable to verify",
            "blocked by",
            "cannot complete",
            "could not complete",
            "not completed"
        };

        return blockingMarkers.Any(marker => normalizedText.Contains(marker, StringComparison.Ordinal));
    }

    private static IterationGoalOutcome DetermineCompletedOutcome(string codexOutput, HostedProcessResult codexResult)
    {
        return HasCompletionEvidence(codexOutput, codexResult.Stdout, codexResult.Stderr)
                ? new IterationGoalOutcome("succeeded", "completed", true)
                : new IterationGoalOutcome("needs_fix", "needs_fix", false);
    }

    private static bool HasCompletionEvidence(params string?[] values)
    {
        var text = string.Join("\n", values.Where(value => !string.IsNullOrWhiteSpace(value)));
        if (string.IsNullOrWhiteSpace(text))
        {
            return false;
        }

        var normalizedText = text.Trim().ToLowerInvariant();
        if (!normalizedText.Contains("verify:", StringComparison.Ordinal) ||
            !normalizedText.Contains("remaining: none", StringComparison.Ordinal))
        {
            return false;
        }

        var verify = ExtractStructuredField(text, "VERIFY");
        if (string.IsNullOrWhiteSpace(verify))
        {
            return false;
        }

        var remaining = ExtractStructuredField(text, "REMAINING");
        if (!string.Equals(remaining?.Trim(), "none", StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        var normalizedVerify = verify.Trim().ToLowerInvariant();
        var strongVerifyMarkers = new[]
        {
            "pass",
            "passed",
            "green",
            "all green"
        };
        var hasStrongEvidence = strongVerifyMarkers.Any(marker => normalizedVerify.Contains(marker, StringComparison.Ordinal));
        if (!hasStrongEvidence)
        {
            return false;
        }

        var weakVerifyMarkers = new[]
        {
            "todo",
            "not run",
            "not verified",
            "manual check",
            "retry",
            "rerun",
            "should verify",
            "can verify",
            "open the",
            "confirm the"
        };

        return !weakVerifyMarkers.Any(marker => normalizedVerify.Contains(marker, StringComparison.Ordinal));
    }

    private static string? ExtractStructuredField(string value, string fieldName)
    {
        var prefix = fieldName + ":";
        var lines = value.Replace("\r", "").Split('\n');
        for (var index = 0; index < lines.Length; index++)
        {
            var line = lines[index].Trim();
            if (!line.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            var result = line[prefix.Length..].Trim();
            for (var next = index + 1; next < lines.Length; next++)
            {
                var nextLine = lines[next].Trim();
                if (nextLine.Contains(':', StringComparison.Ordinal) &&
                    nextLine.Split(':', 2)[0].All(ch => char.IsLetter(ch) || ch == '_'))
                {
                    break;
                }

                if (!string.IsNullOrWhiteSpace(nextLine))
                {
                    result = string.IsNullOrWhiteSpace(result) ? nextLine : $"{result}\n{nextLine}";
                }
            }

            return result;
        }

        return null;
    }

    private static string? ParseStructuredStatus(string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return null;
        }

        foreach (var rawLine in value.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            if (!rawLine.StartsWith("STATUS:", StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            var status = rawLine["STATUS:".Length..].Trim().ToLowerInvariant();
            if (status is "completed" or "needs_fix")
            {
                return status;
            }
        }

        return null;
    }

    private sealed record IterationGoalOutcome(string GoalStatus, string ResultStatus, bool MarkCompleted);

    private static string FirstNonEmpty(params string?[] values)
    {
        foreach (var value in values)
        {
            if (!string.IsNullOrWhiteSpace(value))
            {
                return value.Length > 6000 ? value[^6000..] : value;
            }
        }

        return "";
    }

    private static string ToSlash(string path)
    {
        return path.Replace('\\', '/');
    }

    private static string TrimForPrompt(string value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return "(empty)";
        }

        var trimmed = value.Trim();
        return trimmed.Length <= 6000 ? trimmed : trimmed[..6000];
    }
}
