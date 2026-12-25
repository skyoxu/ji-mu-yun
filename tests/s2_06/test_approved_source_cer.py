from pathlib import Path

import pytest


@pytest.mark.cer_assertion(
    "S206_MINIMAL_LOCAL_SOURCE_SEAMS_DO_NOT_CLAIM_DOWNSTREAM_COMPLETION_BOUNDARY",
    "S206_MINIMAL_LOCAL_SOURCE_SEAMS_DO_NOT_CLAIM_DOWNSTREAM_COMPLETION_DECISION",
)
def test_minimal_local_source_seams_do_not_claim_downstream_completion():
    """ADR-0061 AD24: inspect the local integration and its delivery boundary."""
    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(
        encoding="utf-8"
    )
    delivery_scope = requirements.split("## Deferred\n", 1)[1].split("\n## ", 1)[0]
    expected_owners = (
        "S2-03A owns real capacity measurements/readiness references",
        "S2-03B cache/queue/game budgets",
        "S2-01/04A/05 own real approved-source consumer/query/copy integration",
        "S2-02 actual provenance connection",
        "S2-06 AC08 contract/denials cannot be deferred with them",
    )
    missing_owners = [clause for clause in expected_owners if clause not in delivery_scope]

    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    inventory = (root / "PhaseA.Platform/Readback/ProjectAssetInventoryService.cs").read_text(
        encoding="utf-8"
    )
    library = (root / "PhaseA.Platform/Readback/ProjectAssetLibraryService.cs").read_text(
        encoding="utf-8"
    )
    query = inventory.partition("public async Task<NodeApprovedSourceQuery> QueryAsync(")[2]
    copy = library.partition("public async Task<NodeApprovedSourceCopy> CopyAsync(")[2]
    query_setup = query.partition("lock(_cacheGate)")[0]
    copy_setup = copy.partition("_metadata.CreateRunAsync(")[0]
    local_contract = {
        "current composition registers the local adapter": (
            "AddSingleton<NodeApprovedSourceReader>" in program
            and "new GameTypeGuideCatalog(options)" in program
        ),
        "current query enforces project scope and verified approval before using cache": (
            "await DemandProjectAsync(" in query_setup
            and "LoadVerified(reference)" in query_setup
            and "lock(_cacheGate)" in query
        ),
        "current copy enforces project scope and verified approval before opening a run": (
            "await DemandProjectAsync(" in copy_setup
            and "LoadVerified(reference)" in copy_setup
            and "_metadata.CreateRunAsync(" in copy
        ),
        "current copy keeps provenance bound to the operation and actual bytes": (
            "record NodeApprovedSourceCopy(NodeApprovedSourceRef SourceRef" in library
            and "new NodeApprovedSourceCopy(reference,relative,actualHash," in copy
        ),
    }
    missing_local_seams = [name for name, implemented in local_contract.items() if not implemented]
    if missing_owners or missing_local_seams:
        print("FAILURE_ID:S206_MINIMAL_LOCAL_SOURCE_SEAMS_DO_NOT_CLAIM_DOWNSTREAM_COMPLETION")
    assert not missing_owners, missing_owners
    assert not missing_local_seams, missing_local_seams


@pytest.mark.cer_assertion(
    "S206_PARSED_OBJECT_AND_FILE_CACHE_TYPES_HAVE_DISTINCT_SCOPE_BOUNDARY",
    "S206_PARSED_OBJECT_AND_FILE_CACHE_TYPES_HAVE_DISTINCT_SCOPE_DECISION",
)
def test_parsed_object_and_file_cache_types_have_distinct_scope():
    """ADR-0061 AD24: inspect the current local cache owner and retained proof limits."""
    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(
        encoding="utf-8"
    )
    inventory = (root / "PhaseA.Platform/Readback/ProjectAssetInventoryService.cs").read_text(
        encoding="utf-8"
    )
    options = (root / "PhaseA.Platform/Configuration/PhaseAPlatformOptions.cs").read_text(
        encoding="utf-8"
    )

    approved_sources = inventory.partition("public sealed partial class NodeApprovedSourceReader")[2]
    query = approved_sources.partition("Task<NodeApprovedSourceQuery> QueryAsync(")[2]
    query, query_found, _ = query.partition("private async Task<ProjectSnapshot>")
    read = approved_sources.partition("private VerifiedSource LoadApproved(")[2]
    process_local_result = (
        query_found
        and "private readonly object _cacheGate" in approved_sources
        and "private byte[]? _cacheKey" in approved_sources
        and "private bool _cachedMatch" in approved_sources
        and "LoadVerified(reference)" in query
        and "_cacheKey=key" in query
        and "_cachedMatch=value.Content.Contains(term,comparison)" in query
        and "return new(_cachedMatch,hit,_cacheKey is null?0:1,1);" in query
    )
    transient_file_bytes = (
        "var bytes=File.ReadAllBytes(path)" in read
        and "var hash=ContentHash(bytes)" in read
        and 'File-byte caching and small parsed-object caching differ' in requirements
        and 'demo files are not bulk KV contents' in requirements
    )
    separate_measurement_and_topology = (
        "Multi-process shared query/KV is optional only after measured need and topology proof"
        in requirements
        and 'NodeTopology != "single_service"' in options
    )
    if not all((process_local_result, transient_file_bytes, separate_measurement_and_topology)):
        print("FAILURE_ID:S206_PARSED_OBJECT_AND_FILE_CACHE_TYPES_HAVE_DISTINCT_SCOPE")
    assert process_local_result and transient_file_bytes
    assert separate_measurement_and_topology


@pytest.mark.cer_assertion(
    "S206_APPROVED_FACTS_ONLY_FLOW_FROM_EXISTING_KNOWLEDGE_OWNER_BOUNDARY",
    "S206_APPROVED_FACTS_ONLY_FLOW_FROM_EXISTING_KNOWLEDGE_OWNER_DECISION",
)
def test_approved_facts_only_flow_from_existing_knowledge_owner():
    """ADR-0061 AD24: inspect the positive approval, read and copy ownership path."""
    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(
        encoding="utf-8"
    )
    inventory = (root / "PhaseA.Platform/Readback/ProjectAssetInventoryService.cs").read_text(
        encoding="utf-8"
    )
    library = (root / "PhaseA.Platform/Readback/ProjectAssetLibraryService.cs").read_text(
        encoding="utf-8"
    )
    approved_reader = inventory.partition("public sealed partial class NodeApprovedSourceReader")[2]
    approval_source = approved_reader.partition("private VerifiedSource LoadApproved(")[2]
    resolved_reference = approved_reader.partition("ResolveAsync(")[2].partition("ReadAsync(")[0]
    copy_path = library.partition("Task<NodeApprovedSourceCopy> CopyAsync(")[2]
    adopted_owner = "Existing approval/maintenance facts select a protected read-only version directory" in requirements
    reads_current_approved_version = (
        "LoadApproved(sourceId)" in resolved_reference
        and "return value.Reference" in resolved_reference
        and "_catalog()" in approval_source
        and "catalog.FindById(id)" in approval_source
        and "var hash=ContentHash(bytes)" in approval_source
        and "return new(new(id,before+\":\"+hash,hash,before),bytes,text)" in approval_source
    )
    derived_copy_stays_under_current_project = (
        "LoadVerified(reference)" in copy_path
        and "Path.Combine(project.RepoPath,relative." in copy_path
        and "new NodeApprovedSourceCopy(reference,relative,actualHash," in copy_path
        and not any(name in approved_reader or name in copy_path
                    for name in ("PublishApprovedVersionAsync(", "ApproveSourceAsync("))
    )
    if not (adopted_owner and reads_current_approved_version and derived_copy_stays_under_current_project):
        print("FAILURE_ID:S206_APPROVED_FACTS_ONLY_FLOW_FROM_EXISTING_KNOWLEDGE_OWNER")
    assert adopted_owner and reads_current_approved_version
    assert derived_copy_stays_under_current_project


@pytest.mark.cer_assertion(
    "S206_PROJECT_CLI_DESCRIPTOR_CANNOT_ACQUIRE_TRUSTED_LOCATOR_CAPABILITY_BOUNDARY",
    "S206_PROJECT_CLI_DESCRIPTOR_CANNOT_ACQUIRE_TRUSTED_LOCATOR_CAPABILITY_DECISION",
)
def test_project_cli_descriptor_cannot_acquire_trusted_locator_capability():
    """ADR-0061 AD24: inspect permitted local capabilities and the preserved scope."""
    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(
        encoding="utf-8"
    )
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    inventory = (root / "PhaseA.Platform/Readback/ProjectAssetInventoryService.cs").read_text(
        encoding="utf-8"
    )
    local_registration = program.partition("AddSingleton<NodeApprovedSourceReader>")[2]
    local_registration = local_registration.partition(";")[0]
    reader = inventory.partition("public sealed partial class NodeApprovedSourceReader")[2]
    constructor = reader.partition("internal NodeApprovedSourceReader(")[2].partition("{")[0]
    approved_local_only = (
        "Existing repository Locator is not a project capability" in requirements
        and "This is contract validation, not a full new Phase Locator integration" in requirements
    )
    current_authority_inputs = (
        program.count("AddSingleton<NodeApprovedSourceReader>") == 1
        and "GetRequiredService<NodeProjectMetadata>()" in local_registration
        and "new GameTypeGuideCatalog(options)" in local_registration
        and "NodeProjectMetadata metadata" in constructor
        and "GameTypeGuideCatalog> catalog" in constructor
        and "Locator" not in constructor
        and "Locator" not in local_registration
    )
    if not (approved_local_only and current_authority_inputs):
        print("FAILURE_ID:S206_PROJECT_CLI_DESCRIPTOR_CANNOT_ACQUIRE_TRUSTED_LOCATOR_CAPABILITY")
    assert approved_local_only
    assert current_authority_inputs


@pytest.mark.cer_assertion(
    "S206_AUTHORITY_AND_CURRENT_POINTER_REMAIN_OWNED_PER_LAYER_BOUNDARY",
    "S206_AUTHORITY_AND_CURRENT_POINTER_REMAIN_OWNED_PER_LAYER_DECISION",
)
def test_authority_and_current_pointer_remain_owned_per_layer(tmp_path):
    """ADR-0044/0061: derive a disposable registry from the actual owner paths."""
    import json
    import re

    root = Path(__file__).resolve().parents[2]
    requirements = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    lifecycle = (root / "docs/adr/ADR-0044-knowledge-projection-authority-e2-hosted-context-envelope.md").read_text(encoding="utf-8")
    composition = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8")
    metadata = (root / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8")
    inventory = (root / "PhaseA.Platform/Readback/ProjectAssetInventoryService.cs").read_text(encoding="utf-8")
    library = (root / "PhaseA.Platform/Readback/ProjectAssetLibraryService.cs").read_text(encoding="utf-8")
    binding = (root / "scripts/knowledge_binding.py").read_text(encoding="utf-8")
    pointer_path = "knowledge/indexes/current.json"
    pointer = json.loads((root / pointer_path).read_text(encoding="utf-8"))

    catalogue = inventory.partition("private VerifiedSource LoadApproved(")[2]
    query = inventory.partition("Task<NodeApprovedSourceQuery> QueryAsync(")[2].partition("private async Task<ProjectSnapshot>")[0]
    generation = library.partition("Task<NodeApprovedSourceCopy> CopyAsync(")[2]
    pub = metadata.partition("private async Task<bool> PublishNoticeAsync(")[2]
    pub = pub.partition("private async Task<IReadOnlyList<NodeNotice>> ReadNoticesAsync(")[0]
    audience = metadata.partition("private async Task<IReadOnlyList<NodeNotice>> SelectNoticeRowsAsync(")[2]
    audience = audience.partition("private async Task<bool> MarkNoticeReadAsync(")[0]
    central = re.search(r"INSERT INTO (notice_facts)\(", pub)
    node = re.search(r"JOIN (node_notice_projections) p ON", audience)

    rows = {
        "approved shared source": (
            "GameTypeGuideCatalog",
            ("catalogue version", "content digest"),
            bool("new GameTypeGuideCatalog(options)" in composition
                 and "catalog.FindById(id)" in catalogue
                 and "return new(new(id,before+" in catalogue
                 and "var hash=ContentHash(bytes)" in catalogue),
        ),
        "central publication fact": (
            central[1] if central else "",
            ("notice id", "publication revision"),
            bool(central and "CreateNoticePublisher()" in composition and "change_revision" in pub),
        ),
        "node-local audience": (
            node[1] if node else "",
            ("local node", "projected notice", "source revision"),
            bool(node and "CreateNoticeReader()" in composition and "p.node_id=$node" in audience
                 and "LEFT JOIN notice_read_state" in audience),
        ),
        "private project generation": (
            "ProjectSnapshot",
            ("account", "project", "workspace generation"),
            bool(all(label in query for label in ("accountId", "projectId", "project.WorkspaceId"))
                 and "current.WorkspaceId!=project.WorkspaceId" in generation
                 and "Path.Combine(project.RepoPath,relative." in generation),
        ),
        "toolchain lifecycle": (
            pointer_path,
            ("knowledge generation", "source snapshot"),
            bool(pointer_path in binding and "generation_id" in pointer and "source_snapshot_id" in pointer
                 and pointer["generation_id"] and pointer["source_snapshot_id"]
                 and "are separate lifecycle instances" in lifecycle),
        ),
    }
    fixture = tmp_path / "observed-registry.json"
    fixture.write_text(json.dumps(rows, sort_keys=True), encoding="utf-8")
    observed = json.loads(fixture.read_text(encoding="utf-8"))
    pointer_refs = {row[0] for row in observed.values()}
    scopes = {tuple(row[1]) for row in observed.values()}
    requirements_split = (
        "Node audience projection" in requirements
        and "Publication fact" in requirements
        and "private project index/query cache" in requirements.lower()
    )
    present = all(row[2] for row in observed.values())
    if not (requirements_split and present and len(pointer_refs) == len(scopes) == len(observed)):
        print("FAILURE_ID:S206_AUTHORITY_AND_CURRENT_POINTER_REMAIN_OWNED_PER_LAYER")
    assert requirements_split
    assert present, [name for name, row in observed.items() if not row[2]]
    assert len(pointer_refs) == len(scopes) == len(observed)


@pytest.mark.cer_assertion(
    "S206_CACHE_HITS_DO_NOT_CHANGE_QUEUE_BUDGETS_OR_CURRENT_GUARDS_BOUNDARY",
    "S206_CACHE_HITS_DO_NOT_CHANGE_QUEUE_BUDGETS_OR_CURRENT_GUARDS_DECISION",
)
def test_cache_hits_do_not_change_queue_budgets_or_current_guards():
    """ADR-0061 AD24: compare actual normal cache hit and current queue/lock policy."""
    import os
    import subprocess
    from tempfile import TemporaryDirectory
    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    method = "PhaseA.Platform.Tests.NodeIdentity.ApprovedSourceTests.OrdinaryCacheHitPreservesQueueAndProjectPolicy"
    with TemporaryDirectory(prefix="s64-policy-", dir=root / "logs") as scratch:
        results = Path(scratch) / "results"
        results.mkdir()
        completed = subprocess.run(
            ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
             "--no-restore", "--filter",
             "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.ApprovedSourceTests.OrdinaryCacheHitPreservesQueueAndProjectPolicy",
             "--logger", "trx", "--results-directory", str(results)],
            cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": scratch},
        )
        observed = read_observations(completed, results, method, "S206_S64_CACHE_POLICY:")
    before = observed["before"]
    cache = observed["hit"]
    hit = (
        not observed["miss"]["CacheHit"] and observed["miss"]["Matched"]
        and cache["CacheHit"] and cache["Matched"]
        and 0 < cache["ResidentEntries"] <= cache["EffectiveEntryBound"]
    )
    same_policy = (
        before == observed["after"] and before["lockHeld"] and before["competingWorkBlocked"]
        and before["Running"] and before["QueuedCount"] == 0 and before["queueOwner"] == observed["run"]
        and all(before[name] > 0 for name in ("queueBudget", "gameCreationBudget", "projectCreationBudget"))
    )
    inventory = (root / "PhaseA.Platform/Readback/ProjectAssetInventoryService.cs").read_text(encoding="utf-8")
    query = inventory.partition("Task<NodeApprovedSourceQuery> QueryAsync(")[2].partition("private async Task<ProjectSnapshot>")[0]
    guarded_before_lookup = (
        "DemandProjectAsync(" in query.partition("lock(_cacheGate)")[0]
        and "_metadata.DemandCurrent(" in query.partition("var hit=")[0]
        and "LoadVerified(reference)" in query.partition("lock(_cacheGate)")[0]
    )
    if not (hit and same_policy and guarded_before_lookup):
        print("FAILURE_ID:S206_CACHE_HITS_DO_NOT_CHANGE_QUEUE_BUDGETS_OR_CURRENT_GUARDS")
    assert hit, observed
    assert same_policy, observed
    assert guarded_before_lookup


@pytest.mark.cer_assertion(
    "S206_APPROVAL_AND_COPY_RECEIPT_IS_SCOPED_TO_LOCAL_CONTRACT_BOUNDARY",
    "S206_APPROVAL_AND_COPY_RECEIPT_IS_SCOPED_TO_LOCAL_CONTRACT_DECISION",
)
def test_approval_and_copy_receipt_is_scoped_to_local_contract():
    """ADR-0061 AD24: verify the ordinary local result and persisted receipt fields."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    method = "PhaseA.Platform.Tests.NodeIdentity.ApprovedSourceTests.LocalApprovedSourceCopyReceiptObservations"
    # Preserve the invocation-owned directory for Windows evidence and cleanup review.
    scratch = mkdtemp(prefix="s21-", dir=root / "logs")
    results = Path(scratch) / "results"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
         "--no-restore", "--filter", f"FullyQualifiedName={method}",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": scratch},
    )
    row = read_observations(completed, results, method, "S206_S21_LOCAL_COPY:")
    reference, read, copy = row["reference"], row["read"], row["copy"]
    digest = row["sourceHash"]
    observed_local_copy = (
        read["Reference"] == copy["SourceRef"] == reference
        and read["Content"] == row["content"]
        and digest == read["ContentHash"] == reference["ContentHash"]
        == copy["ActualContentHash"] == row["bytesCopied"]
        and copy["IsOriginal"] and row["editedHash"] != digest
        and row["Status"] == "succeeded" and row["receiptProjectId"] == row["projectId"]
        and row["RunType"] == "approved-source-copy" and row["receipt"] == copy
    )
    receipt_is_local = (
        set(row["receipt"]) == {"SourceRef", "RelativePath", "ActualContentHash", "IsOriginal", "RunId"}
        and set(reference) == {"SourceId", "Version", "ContentHash", "ApprovalRef"}
        and reference["ApprovalRef"]
        and copy["RelativePath"].startswith("Game.Godot/ApprovedSources/")
    )
    specification = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    broader_integration_deferred = "This is contract validation, not a full new Phase Locator integration" in specification
    if not (observed_local_copy and receipt_is_local and broader_integration_deferred):
        print("FAILURE_ID:S206_APPROVAL_AND_COPY_RECEIPT_IS_SCOPED_TO_LOCAL_CONTRACT")
    assert observed_local_copy and receipt_is_local and broader_integration_deferred, row


@pytest.fixture(scope="module")
def s35_local_layers():
    """Observe only normal same-owner local services with disposable SQLite and files."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s35-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.ApprovedSourceTests.FourLocalAuthorityObservations"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(completed, results, method, "S206_S35_LOCAL_LAYERS:")


@pytest.mark.cer_assertion(
    "S206_EACH_AUTHORITY_OWNS_ITS_OWN_CURRENT_CACHE_BOUNDARY",
    "S206_EACH_AUTHORITY_OWNS_ITS_OWN_CURRENT_CACHE_DECISION",
)
def test_each_authority_owns_its_own_current_cache(s35_local_layers):
    """ADR-0044/0061: actual cache, project ownership, run result and toolchain data have distinct owners."""
    from hashlib import sha256
    import json

    root = Path(__file__).resolve().parents[2]
    row = s35_local_layers
    first, hit, changed = (row[key] for key in ("first", "second", "differentInputs"))
    cache = (first["Matched"] and hit["Matched"] and not first["CacheHit"] and hit["CacheHit"]
             and not changed["CacheHit"] and not changed["Matched"]
             and all(item["ResidentEntries"] == item["EffectiveEntryBound"] == 1 for item in (first, hit, changed)))
    shared_hash = row["reference"]["ContentHash"]
    private = (
        row["sourceBytes"] == shared_hash == row["beforeEdit"] == row["copy"]["ActualContentHash"]
        and row["nowPrivate"] != shared_hash
        and row["actualPrivateText"] == "Private edit stays with its owning project."
        and row["ownedAfter"]["WorkspaceId"] == row["workspace"]
        and row["ownedAfter"]["ProjectId"] == row["projectId"]
        and row["ownedAfter"]["AccountId"] == row["owner"]
    )
    runtime, copy_run = row["run"], row["copyRun"]
    runtime_owner = (
        runtime["RunId"] != copy_run["RunId"] == row["copy"]["RunId"]
        and runtime["WorkspaceId"] == copy_run["WorkspaceId"] == row["workspace"]
        and runtime["ProjectId"] == copy_run["ProjectId"] == row["projectId"]
        and runtime["Status"] == copy_run["Status"] == "succeeded"
        and runtime["RunType"] == "s35-local-control" and copy_run["RunType"] == "approved-source-copy"
        and runtime["StdoutText"] == "Independent local result"
        and json.loads(copy_run["EvidenceJson"]) == row["copy"]
    )
    plan_file = root / "execution-plans/2026-12-01-s2-06-s38-split-dependencies/semantic-plan-bundle.v1.json"
    raw = plan_file.read_bytes()
    plan = json.loads(raw)
    native = json.loads((root / "logs/s2-06-continue-q8-20261202/S84/run/canonical-evidence/terminal/stage-result.v2.json").read_bytes())
    toolchain = (
        len([entry for entry in plan["slices"] if entry["slice_id"] == "S35"]) == 1
        and plan["plan_id"] == native["plan_id"]
        and native["plan_hash"] == "sha256:" + sha256(raw).hexdigest()
        and native["predicate_result"] is True and native["stage"] == "terminal"
        and set(("plan_id", "plan_hash", "runtime_edges")).isdisjoint(runtime)
        and set(("RunId", "Status", "ContentHash")).isdisjoint(plan)
    )
    if not (cache and private and runtime_owner and toolchain):
        print("FAILURE_ID:S206_EACH_AUTHORITY_OWNS_ITS_OWN_CURRENT_CACHE")
    assert cache and private and runtime_owner and toolchain, (cache, private, runtime_owner, toolchain)


@pytest.mark.cer_assertion(
    "S206_CURRENT_TWO_LOCAL_SEAMS_DO_NOT_INTRODUCE_NEW_PLATFORM_BOUNDARY",
    "S206_CURRENT_TWO_LOCAL_SEAMS_DO_NOT_INTRODUCE_NEW_PLATFORM_DECISION",
)
def test_current_two_local_seams_do_not_introduce_new_platform(s35_local_layers):
    """ADR-0061 AD24/25: local approval and notice remain independently bounded."""
    root = Path(__file__).resolve().parents[2]
    row = s35_local_layers
    source = (row["read"]["Reference"] == row["copy"]["SourceRef"] == row["reference"]
              and row["copy"]["IsOriginal"] and row["read"]["Content"] == "Shared version in the approved catalog."
              and row["sourceUnavailable"])
    before, after = row["beforeRead"], row["afterRead"]
    notices = (row["published"] and row["scheduled"] and row["marked"] and before and after
               and before["NoticeId"] == after["NoticeId"] == "s35-visible"
               and not before["Read"] and after["Read"] and row["visible"] == [after]
               and row["future"] is None)
    spec = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    maintained_boundary = all(clause in spec for clause in (
        "This is contract validation, not a full new Phase Locator integration",
        "Later S2-04C owns full persisted publish/revise/withdraw, inbox/UI and periodic refresh",
        "Later S3-03 owns authenticated service increments",
        "Do not claim these work because local contract tests pass",
    ))
    if not (source and notices and maintained_boundary):
        print("FAILURE_ID:S206_CURRENT_TWO_LOCAL_SEAMS_DO_NOT_INTRODUCE_NEW_PLATFORM")
    assert source and notices and maintained_boundary


@pytest.fixture(scope="module")
def s17_ordinary_eligibility():
    """Run the actual local policies over two valid owners of disposable private data."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s17-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.ApprovedSourceTests.OrdinaryProjectAndSnapshotEligibilityObservations"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    row = read_observations(completed, results, method, "S206_S17_ELIGIBILITY:")
    decisions = {(item["actor"], item["resource"]): item for item in row["decisions"]}
    shared = {item["actor"]: item["read"] for item in row["reads"]}
    assert row["distinctOwners"] == row["distinctWorkspaces"] == 2
    assert len(row["decisions"]) == 4 and set(decisions) == {("a", "a"), ("a", "b"), ("b", "a"), ("b", "b")}
    assert len(row["reads"]) == 2 and set(shared) == {"a", "b"}
    return decisions, shared, row["sourceHash"]


@pytest.mark.cer_assertion("PRIVATE_SNAPSHOT_POLICY_BOUNDARY", "PRIVATE_SNAPSHOT_POLICY_RESULT")
def test_snapshot_policy_is_owner_local_with_approved_read(s17_ordinary_eligibility):
    decisions, shared, digest = s17_ordinary_eligibility
    own = all(decisions[actor, actor]["snapshotEligible"]
              and decisions[actor, actor]["readPayload"] == f"Private fixture material for {actor}"
              for actor in ("a", "b"))
    denied = all(not item["snapshotEligible"] and item["readPayload"] is None
                 for (actor, owner), item in decisions.items() if actor != owner)
    common = shared["a"] == shared["b"] and shared["a"]["ContentHash"] == digest
    if not (own and denied and common):
        print("FAILURE_ID:PRIVATE_SNAPSHOT_POLICY")
    assert own and denied and common, decisions


@pytest.mark.cer_assertion("PRIVATE_PROJECT_POLICY_BOUNDARY", "PRIVATE_PROJECT_POLICY_RESULT")
def test_private_project_policy_keeps_shared_read_independent(s17_ordinary_eligibility):
    decisions, shared, digest = s17_ordinary_eligibility
    eligible = {key for key, item in decisions.items() if item["projectEligible"]}
    common = (shared["a"]["Reference"] == shared["b"]["Reference"]
              and shared["a"]["ContentHash"] == shared["b"]["ContentHash"] == digest)
    if eligible != {("a", "a"), ("b", "b")} or not common:
        print("FAILURE_ID:PRIVATE_PROJECT_POLICY")
    assert eligible == {("a", "a"), ("b", "b")} and common, decisions


@pytest.mark.cer_assertion(
    "S206_PRIVATE_PROJECT_ENTITLEMENT_REMAINS_OWNER_LOCAL_IN_BOTH_DIRECTIONS_BOUNDARY",
    "S206_PRIVATE_PROJECT_ENTITLEMENT_REMAINS_OWNER_LOCAL_IN_BOTH_DIRECTIONS_DECISION",
)
def test_private_project_entitlement_remains_owner_local_in_both_directions(s17_ordinary_eligibility):
    decisions, shared, digest = s17_ordinary_eligibility
    orthogonal = (
        all(item["projectEligible"] == (actor == owner)
            and (item["readPayload"] is not None) == (actor == owner)
            for (actor, owner), item in decisions.items())
        and all(item["Content"] == "Approved read-only version for two ordinary owners."
                and item["ContentHash"] == digest
                for item in shared.values())
    )
    if not orthogonal:
        print("FAILURE_ID:S206_PRIVATE_PROJECT_ENTITLEMENT_REMAINS_OWNER_LOCAL_IN_BOTH_DIRECTIONS")
    assert orthogonal, decisions


@pytest.mark.cer_assertion(
    "S206_PRIVATE_ENTITLEMENTS_STAY_SCOPED_TO_OWNER_ACROSS_THREE_RESOURCE_CLASSES_BOUNDARY",
    "S206_PRIVATE_ENTITLEMENTS_STAY_SCOPED_TO_OWNER_ACROSS_THREE_RESOURCE_CLASSES_DECISION",
)
def test_private_entitlements_stay_scoped_to_owner_across_three_resource_classes():
    """AD24: project, snapshots, and a genuine local inventory cache retain private ownership."""
    import json
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s6-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.ApprovedSourceTests.OrdinaryPrivateInventoryEntitlements"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    row = read_observations(completed, results, method, "S206_S17_ELIGIBILITY:")
    decisions = row["decisions"]
    inventory = {item["Label"]: item for item in row["inventories"]}
    shared = {item["actor"]: item["read"] for item in row["reads"]}
    assert len(decisions) == 4 and len(inventory) == len(shared) == 2, row
    private = all(item["projectEligible"] == item["snapshotEligible"] == (item["actor"] == item["resource"])
                  and (item["readPayload"] is not None) == (item["actor"] == item["resource"])
                  for item in decisions)
    own_caches = all(
        item["read"] == item["refreshed"] and item["read"]["CanReadInventory"]
        and item["read"]["ProjectId"] == item["ProjectId"]
        and item["beforeRead"] == item["afterRead"]
        and len(item["runs"]) == 1 and item["runs"][0]["Status"] == "succeeded"
        and json.loads(item["runs"][0]["EvidenceJson"])["reason"] == "no_generation_candidates"
        for item in inventory.values()
    )
    separate = (inventory["a"]["beforeRead"] != inventory["b"]["beforeRead"]
                and inventory["a"]["WorkspaceId"] != inventory["b"]["WorkspaceId"]
                and shared["a"] == shared["b"] and shared["a"]["ContentHash"] == row["sourceHash"])
    if not (private and own_caches and separate):
        print("FAILURE_ID:S206_PRIVATE_ENTITLEMENTS_STAY_SCOPED_TO_OWNER_ACROSS_THREE_RESOURCE_CLASSES")
    assert private and own_caches and separate, row


@pytest.mark.cer_assertion(
    "S206_CACHE_DESCRIPTORS_DO_NOT_GRANT_OTHER_OPERATIONAL_AUTHORITY_BOUNDARY",
    "S206_CACHE_DESCRIPTORS_DO_NOT_GRANT_OTHER_OPERATIONAL_AUTHORITY_DECISION",
)
def test_cache_descriptors_do_not_grant_other_operational_authority():
    """AD24: protected authority comes from its own current inputs before normal service effects."""
    import json

    from test_node_authority_cer import read_s46_authority_projection

    root = Path(__file__).resolve().parents[2]
    row = read_s46_authority_projection()
    lease = row["held"]
    normal_authority = (
        row["eligible"] and row["unavailable"] is None
        and row["noLease"] is None and lease
        and lease["leaseId"] == row["run"] and lease["projectId"] == row["projectId"]
        and lease["accountId"] == row["account"] and lease["fence"] > 0
        and not row["route"]["canContinue"] and "current_route_state_missing" in row["route"]["blockers"]
    )

    def source(path):
        return (root / path).read_text(encoding="utf-8-sig")

    owner_sources = {
        "account-home": source("PhaseA.Platform/Data/PhaseAMetadataStore.cs").split(
            "Task<NodeAccountProjection?> GetCurrentNodeProjectionAsync", 1)[1].split(
            "Task<IReadOnlyList<AdminUserListItem>> ListAccountsAsync", 1)[0],
        "resource-commitment": source("PhaseA.Platform/Data/PhaseAMetadataStore.cs").split(
            "Task<bool> TryAcquireRunnerLockAsync", 1)[1].split("Task ReleaseRunnerLockAsync", 1)[0],
        "current-route-result": source("PhaseA.Platform/Workspaces/RouteRecoveryAuthorityResolver.cs").split(
            "RouteRecoveryAuthoritySnapshot Resolve(", 1)[1].split("private static string? ReadSource", 1)[0],
        "recovery": source("PhaseA.Platform/Workspaces/RestoreService.cs").split(
            "private RestoreAttempt RestoreCore(", 1)[1].split("var staging =", 1)[0],
        "acceptance": source(".agents/skills/quick-dev-tdd-adapter/tools/coverage_predicates.py"),
    }
    authority_inputs = {
        "account-home": ("ResolveAccountByTokenHashAsync", "a.home_node_id", "JOIN node_binding"),
        "resource-commitment": ("INSERT OR IGNORE INTO runner_locks", "INSERT INTO runner_leases"),
        "current-route-result": ("ValidRouteSource", "HasCurrentGoalState", "HasCurrentBlocker", "blockers.Count == 0"),
        "recovery": ("DemandAuthoritativeLease", "DemandCurrentRuntimeCredential"),
        "acceptance": ("terminal predecessor set does not match slices", "validate_runtime_closure"),
    }
    cache_is_descriptive = all("NodeApprovedSourceQuery" not in text and "asset-inventory-cache.json" not in text
                               for text in owner_sources.values())
    owners_consume_current_inputs = all(all(marker in owner_sources[owner] for marker in markers)
                                       for owner, markers in authority_inputs.items())
    observed = json.loads((root / "logs/s2-06-continue-q8-20261202-s17/current-native-proofs.v1.json").read_bytes())
    s84 = observed["native_pass_pairs"]["S84"]["terminal"]
    prior = json.loads((root / s84["path"]).read_bytes())
    current_acceptance = prior["plan_hash"] == observed["plan"]["sha256"] and prior["predicate_result"] is True
    if not (normal_authority and cache_is_descriptive and owners_consume_current_inputs and current_acceptance):
        print("FAILURE_ID:S206_CACHE_DESCRIPTORS_DO_NOT_GRANT_OTHER_OPERATIONAL_AUTHORITY")
    assert normal_authority and cache_is_descriptive and owners_consume_current_inputs and current_acceptance


@pytest.fixture(scope="module")
def s93_local_source():
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s93-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.ApprovedSourceTests.OrdinaryApprovedSourceVersionMatrix"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    result = read_observations(completed, results, method, "S206_S17_ELIGIBILITY:")
    case = result["sourceMatrix"]
    assert case is not None and result["distinctOwners"] == result["distinctWorkspaces"] == 2
    return result, case


def _s93_assert(condition, failure_id, observed):
    if not condition:
        print("FAILURE_ID:" + failure_id)
    assert condition, observed


def _s93_same_owned_copy(case):
    edited = case["edited"]
    return (
        edited == case["editedRecorded"] and edited["IsOriginal"] is False
        and edited["SourceRef"] == case["before"]["Reference"]
        and edited["ActualContentHash"] == case["independentlyEdited"]
        and case["editedRunProject"] == case["project"] and case["editedRunStatus"] == "succeeded"
        and edited["RunId"] in case["ownRuns"] and edited["RunId"] != case["firstCopy"]["RunId"]
    )


def _s93_shared_read(case):
    from hashlib import sha256

    first, second = case["before"], case["secondRead"]
    return (first == second and first["ContentHash"] == first["Reference"]["ContentHash"]
            == sha256(first["Content"].encode("utf-8")).hexdigest())


def _s93_private_scope(result):
    decisions, inventories = result["decisions"], result["inventories"]
    private_policy = {(row["actor"], row["owner"]): row["eligible"] for row in result["privatePolicy"]}
    by_owner = {(row["actor"], row["resource"]): row for row in decisions}
    by_project = {row["Label"]: row for row in inventories}
    return (
        len(by_owner) == 4 and len(decisions) == 4 and set(by_project) == {"a", "b"}
        and private_policy == {("a", "a"): True, ("a", "b"): False, ("b", "a"): False, ("b", "b"): True}
        and all(row["projectEligible"] == row["snapshotEligible"] == (actor == resource)
                and (row["readPayload"] is not None) == (actor == resource)
                for (actor, resource), row in by_owner.items())
        and all(row["read"]["CanReadInventory"] and row["read"]["ProjectId"] == row["ProjectId"]
                and row["beforeRead"] == row["afterRead"] for row in by_project.values())
        and by_project["a"]["WorkspaceId"] != by_project["b"]["WorkspaceId"]
        and by_project["a"]["beforeRead"] != by_project["b"]["beforeRead"]
    )




def _s93_product_key_shape():
    root = Path(__file__).resolve().parents[2]
    source = (root / "PhaseA.Platform/Readback/ProjectAssetInventoryService.cs").read_text(encoding="utf-8-sig")
    owner = source.split("public sealed partial class NodeApprovedSourceReader", 1)[1]
    key = owner.split("var key=SHA256.HashData", 1)[1].split("var hit=", 1)[0]
    return all(name in key for name in (
        "reference.SourceId", "reference.Version", "reference.ContentHash", "reference.ApprovalRef",
        "implementation", "term", "accountId", "projectId", "project.WorkspaceId", "project.RepoPath", "revision",
    ))


def _s93_declared_source_capability():
    root = Path(__file__).resolve().parents[2]
    source = (root / "PhaseA.Platform/Readback/ProjectAssetInventoryService.cs").read_text(encoding="utf-8-sig")
    copy = (root / "PhaseA.Platform/Readback/ProjectAssetLibraryService.cs").read_text(encoding="utf-8-sig")
    return all(marker in source for marker in (
        "Func<PhaseA.Platform.Prototypes.GameTypeGuideCatalog>", "catalog.FindById(id)",
        "Task<NodeApprovedSourceRead> ReadAsync", "source_not_in_protected_approved_catalog",
    )) and "await DemandProjectAsync(accountId,projectId,true,cancellationToken)" in copy


def _s93_reference_denied(case, names):
    return all(case["unavailable"][name] != "accepted" for name in names)


@pytest.mark.cer_assertion("S206_EDITABLE_COPY_READBACK_REPORTS_ITS_ACTUAL_VERSION_AND_RUN_BOUNDARY", "S206_EDITABLE_COPY_READBACK_REPORTS_ITS_ACTUAL_VERSION_AND_RUN_DECISION")
def test_editable_copy_readback_reports_its_actual_version_and_run(s93_local_source):
    result, case = s93_local_source
    initial = case["firstCopy"]
    edited = case["edited"]
    observed = (
        _s93_same_owned_copy(case)
        and initial["IsOriginal"] and initial["RunId"] in case["ownRuns"]
        and initial["SourceRef"] == case["before"]["Reference"]
        and initial["RelativePath"] == edited["RelativePath"]
        and initial["ActualContentHash"] == case["firstOriginal"] == case["before"]["ContentHash"]
        and result["sourceHash"] == case["originalAfterUpdate"] == case["before"]["ContentHash"]
        and edited["ActualContentHash"] != initial["ActualContentHash"]
    )
    _s93_assert(observed, "S206_EDITABLE_COPY_READBACK_REPORTS_ITS_ACTUAL_VERSION_AND_RUN", case)


@pytest.mark.cer_assertion("S206_APPROVED_SOURCE_CACHE_HITS_KEEP_CURRENT_REFERENCE_CHECKS_BOUNDARY", "S206_APPROVED_SOURCE_CACHE_HITS_KEEP_CURRENT_REFERENCE_CHECKS_DECISION")
def test_approved_source_cache_hits_keep_current_reference_checks(s93_local_source):
    _, case = s93_local_source
    observed = (
        not case["cold"]["CacheHit"] and case["warm"]["CacheHit"] and case["warm"]["Matched"]
        and _s93_reference_denied(case, ("missingSource", "missingApproval", "invalidHash", "missingScope", "backingUnavailable"))
    )
    _s93_assert(observed, "S206_APPROVED_SOURCE_CACHE_HITS_KEEP_CURRENT_REFERENCE_CHECKS", case)


@pytest.mark.cer_assertion("S206_OWNED_EDIT_KEEPS_ACTUAL_PROVENANCE_THROUGH_NEW_SOURCE_VERSION_BOUNDARY", "S206_OWNED_EDIT_KEEPS_ACTUAL_PROVENANCE_THROUGH_NEW_SOURCE_VERSION_DECISION")
def test_owned_edit_keeps_actual_provenance_through_new_source_version(s93_local_source):
    _, case = s93_local_source
    observed = (
        _s93_same_owned_copy(case) and case["firstAfterUpdate"] == case["independentlyEdited"]
        and case["newRead"]["Reference"]["Version"] != case["edited"]["SourceRef"]["Version"]
    )
    _s93_assert(observed, "S206_OWNED_EDIT_KEEPS_ACTUAL_PROVENANCE_THROUGH_NEW_SOURCE_VERSION", case)


@pytest.mark.cer_assertion("S206_GLOBAL_SOURCE_UPDATE_LEAVES_EXISTING_PRIVATE_EDITS_INTACT_BOUNDARY", "S206_GLOBAL_SOURCE_UPDATE_LEAVES_EXISTING_PRIVATE_EDITS_INTACT_DECISION")
def test_global_source_update_leaves_existing_private_edits_intact(s93_local_source):
    _, case = s93_local_source
    observed = (
        case["firstAfterUpdate"] == case["independentlyEdited"] != case["firstOriginal"]
        and case["secondAfterUpdate"] == case["secondOriginal"] == case["originalAfterUpdate"]
        and case["newRead"]["ContentHash"] == case["newSourceDigest"] != case["originalAfterUpdate"]
    )
    _s93_assert(observed, "S206_GLOBAL_SOURCE_UPDATE_LEAVES_EXISTING_PRIVATE_EDITS_INTACT", case)


@pytest.mark.cer_assertion("S206_APPROVED_QUERY_AND_COPY_FAIL_HONESTLY_EVEN_WITH_WARM_CACHE_BOUNDARY", "S206_APPROVED_QUERY_AND_COPY_FAIL_HONESTLY_EVEN_WITH_WARM_CACHE_DECISION")
def test_approved_query_and_copy_fail_honestly_even_with_warm_cache(s93_local_source):
    _, case = s93_local_source
    observed = (
        case["warm"]["CacheHit"] and case["recovered"]["CacheHit"]
        and _s93_reference_denied(case, ("missingRef", "invalidHash", "missingScope", "invalidCopy", "unavailableCopyScope", "backingUnavailable"))
        and set(case["ownRuns"]) == {case["firstCopy"]["RunId"], case["edited"]["RunId"]}
    )
    _s93_assert(observed, "S206_APPROVED_QUERY_AND_COPY_FAIL_HONESTLY_EVEN_WITH_WARM_CACHE", case)


@pytest.mark.cer_assertion("S206_APPROVED_CACHE_RECENT_HIT_STILL_CHECKS_CURRENT_VISIBILITY_BOUNDARY", "S206_APPROVED_CACHE_RECENT_HIT_STILL_CHECKS_CURRENT_VISIBILITY_DECISION")
def test_approved_cache_recent_hit_still_checks_current_visibility(s93_local_source):
    _, case = s93_local_source
    observed = (
        case["oldKeyWasWarm"]["CacheHit"] and case["priorVersion"] == "approved_source_reference_changed_or_unapproved"
        and _s93_reference_denied(case, ("missingScope", "backingUnavailable")) and not case["refreshed"]["CacheHit"]
    )
    _s93_assert(observed, "S206_APPROVED_CACHE_RECENT_HIT_STILL_CHECKS_CURRENT_VISIBILITY", case)


@pytest.mark.cer_assertion("S206_CURRENT_APPROVED_QUERY_CHECKS_SCOPE_VERSION_AND_INTEGRITY_BEFORE_DATA_BOUNDARY", "S206_CURRENT_APPROVED_QUERY_CHECKS_SCOPE_VERSION_AND_INTEGRITY_BEFORE_DATA_DECISION")
def test_current_approved_query_checks_scope_version_and_integrity_before_data(s93_local_source):
    _, case = s93_local_source
    observed = (
        _s93_shared_read(case) and not case["cold"]["CacheHit"] and case["warm"]["CacheHit"]
        and _s93_reference_denied(case, ("missingSource", "missingApproval", "missingScope", "invalidHash", "missingVersion", "backingUnavailable"))
    )
    _s93_assert(observed, "S206_CURRENT_APPROVED_QUERY_CHECKS_SCOPE_VERSION_AND_INTEGRITY_BEFORE_DATA", case)


@pytest.mark.cer_assertion("S206_INDEPENDENT_COPY_EDIT_KEEPS_TRUTHFUL_PROVENANCE_BOUNDARY", "S206_INDEPENDENT_COPY_EDIT_KEEPS_TRUTHFUL_PROVENANCE_DECISION")
def test_independent_copy_edit_keeps_truthful_provenance(s93_local_source):
    _, case = s93_local_source
    observed = (
        _s93_same_owned_copy(case) and case["differentPaths"]
        and case["secondAfterUpdate"] == case["secondOriginal"] == case["originalAfterUpdate"]
        and case["firstAfterUpdate"] == case["independentlyEdited"] != case["secondAfterUpdate"]
    )
    _s93_assert(observed, "S206_INDEPENDENT_COPY_EDIT_KEEPS_TRUTHFUL_PROVENANCE", case)


@pytest.mark.cer_assertion("S206_APPROVED_CACHE_KEYS_CAPTURE_ALL_DIMENSIONS_AND_PRESERVE_PRIVATE_NAMESPACES_BOUNDARY", "S206_APPROVED_CACHE_KEYS_CAPTURE_ALL_DIMENSIONS_AND_PRESERVE_PRIVATE_NAMESPACES_DECISION")
def test_approved_cache_keys_capture_all_dimensions_and_preserve_private_namespaces(s93_local_source):
    result, case = s93_local_source
    observed = (
        _s93_private_scope(result) and case["warm"]["CacheHit"] and _s93_product_key_shape()
        and case["changedTerm"]["Matched"] is False and case["changedImplementation"]["Matched"] is True
        and all(not case[name]["CacheHit"] and case[name]["ResidentEntries"] == case[name]["EffectiveEntryBound"] == 1
                for name in ("cold", "changedTerm", "changedImplementation", "otherOwner", "refreshed"))
        and _s93_reference_denied(case, ("invalidHash", "missingApproval"))
    )
    _s93_assert(observed, "S206_APPROVED_CACHE_KEYS_CAPTURE_ALL_DIMENSIONS_AND_PRESERVE_PRIVATE_NAMESPACES", case)


@pytest.mark.cer_assertion("S206_PRIVATE_CACHE_SCOPE_DENIES_BOTH_NONOWNER_DIRECTIONS_BOUNDARY", "S206_PRIVATE_CACHE_SCOPE_DENIES_BOTH_NONOWNER_DIRECTIONS_DECISION")
def test_private_cache_scope_denies_both_nonowner_directions(s93_local_source):
    result, case = s93_local_source
    observed = (
        _s93_private_scope(result) and _s93_shared_read(case)
    )
    _s93_assert(observed, "S206_PRIVATE_CACHE_SCOPE_DENIES_BOTH_NONOWNER_DIRECTIONS", case)


@pytest.mark.cer_assertion("S206_APPROVED_SOURCE_SELECTOR_USES_ONLY_TYPED_IMMUTABLE_REFERENCE_BOUNDARY", "S206_APPROVED_SOURCE_SELECTOR_USES_ONLY_TYPED_IMMUTABLE_REFERENCE_DECISION")
def test_approved_source_selector_uses_only_typed_immutable_reference(s93_local_source):
    _, case = s93_local_source
    observed = (
        _s93_shared_read(case) and case["before"]["Reference"]["SourceId"] == "rpg"
        and _s93_reference_denied(case, ("missingSource", "missingRef", "missingVersion", "missingApproval"))
    )
    _s93_assert(observed, "S206_APPROVED_SOURCE_SELECTOR_USES_ONLY_TYPED_IMMUTABLE_REFERENCE", case)


@pytest.mark.cer_assertion("S206_APPROVED_SOURCE_SEAM_STAYS_SMALL_AND_ACCOUNT_SCOPED_CONTROL", "S206_APPROVED_SOURCE_SEAM_STAYS_SMALL_AND_ACCOUNT_SCOPED_RESULT")
def test_approved_source_seam_stays_small_and_account_scoped(s93_local_source):
    result, case = s93_local_source
    observed = (
        _s93_shared_read(case) and _s93_private_scope(result) and _s93_same_owned_copy(case)
        and _s93_declared_source_capability() and case["differentPaths"] and case["firstCopy"]["SourceRef"] == case["secondCopy"]["SourceRef"]
    )
    _s93_assert(observed, "S206_APPROVED_SOURCE_SEAM_STAYS_SMALL_AND_ACCOUNT_SCOPED", case)


@pytest.mark.cer_assertion("S206_APPROVED_REFERENCE_REQUIRES_PROTECTED_IDENTITY_VERSION_AND_INTEGRITY_BOUNDARY", "S206_APPROVED_REFERENCE_REQUIRES_PROTECTED_IDENTITY_VERSION_AND_INTEGRITY_DECISION")
def test_approved_reference_requires_protected_identity_version_and_integrity(s93_local_source):
    _, case = s93_local_source
    observed = (
        _s93_shared_read(case) and _s93_reference_denied(case, ("missingSource", "missingRef", "missingVersion", "missingApproval", "invalidHash"))
        and case["priorVersion"] == "approved_source_reference_changed_or_unapproved"
    )
    _s93_assert(observed, "S206_APPROVED_REFERENCE_REQUIRES_PROTECTED_IDENTITY_VERSION_AND_INTEGRITY", case)


@pytest.mark.cer_assertion("S206_APPROVED_BYTES_AND_EDITED_COPY_HAVE_SEPARATE_TRUTHFUL_IDENTITIES_BOUNDARY", "S206_APPROVED_BYTES_AND_EDITED_COPY_HAVE_SEPARATE_TRUTHFUL_IDENTITIES_DECISION")
def test_approved_bytes_and_edited_copy_have_separate_truthful_identities(s93_local_source):
    _, case = s93_local_source
    observed = (
        _s93_same_owned_copy(case)
        and case["originalAfterUpdate"] == case["firstOriginal"] == case["before"]["ContentHash"] != case["independentlyEdited"]
    )
    _s93_assert(observed, "S206_APPROVED_BYTES_AND_EDITED_COPY_HAVE_SEPARATE_TRUTHFUL_IDENTITIES", case)


@pytest.mark.cer_assertion("S206_APPROVED_IMMUTABLE_SOURCE_SHARES_ONLY_READ_VERSION_BOUNDARY", "S206_APPROVED_IMMUTABLE_SOURCE_SHARES_ONLY_READ_VERSION_DECISION")
def test_approved_immutable_source_shares_only_read_version(s93_local_source):
    result, case = s93_local_source
    observed = (
        _s93_shared_read(case) and _s93_private_scope(result) and case["differentPaths"]
        and case["before"]["ContentHash"] == case["originalAfterUpdate"] == case["secondAfterUpdate"]
    )
    _s93_assert(observed, "S206_APPROVED_IMMUTABLE_SOURCE_SHARES_ONLY_READ_VERSION", case)


@pytest.mark.cer_assertion("APPROVED_COPY_ACTUAL_HASH_BOUNDARY", "APPROVED_COPY_ACTUAL_HASH_RESULT")
def test_edited_copy_reports_its_own_byte_identity(s93_local_source):
    """ADR-0061. Check each result against its own pre-edit baseline."""
    from hashlib import sha256
    result, case = s93_local_source
    approved = case["before"]["Reference"]["ContentHash"]
    original = sha256(case["before"]["Content"].encode("utf-8")).hexdigest()
    observed = (
        _s93_same_owned_copy(case) and case["edited"]["ActualContentHash"] == case["firstAfterUpdate"]
        and case["firstAfterUpdate"] != case["secondAfterUpdate"] == case["originalAfterUpdate"]
        and case["originalAfterUpdate"] == original == approved == result["sourceHash"]
        and case["secondAfterUpdate"] == case["secondOriginal"] == case["secondCopy"]["ActualContentHash"] == approved
        and case["edited"]["ActualContentHash"] == case["independentlyEdited"] != approved
        and case["edited"]["SourceRef"]["ContentHash"] == approved
    )
    _s93_assert(observed, "APPROVED_COPY_ACTUAL_HASH", case)


@pytest.mark.cer_assertion("S206_EDITED_COPY_REGISTERS_ACTUAL_HASH_AND_KEEPS_ORIGINAL_INDEPENDENT_BOUNDARY", "S206_EDITED_COPY_REGISTERS_ACTUAL_HASH_AND_KEEPS_ORIGINAL_INDEPENDENT_DECISION")
def test_edited_copy_registers_actual_hash_and_keeps_original_independent(s93_local_source):
    _, case = s93_local_source
    observed = (
        _s93_same_owned_copy(case) and case["firstAfterUpdate"] == case["independentlyEdited"]
        and case["secondAfterUpdate"] == case["secondOriginal"] == case["originalAfterUpdate"] == case["before"]["ContentHash"]
    )
    _s93_assert(observed, "S206_EDITED_COPY_REGISTERS_ACTUAL_HASH_AND_KEEPS_ORIGINAL_INDEPENDENT", case)


@pytest.mark.cer_assertion("S206_COPY_CHECKS_CURRENT_SOURCE_APPROVAL_HASH_SCOPE_AND_VISIBILITY_BOUNDARY", "S206_COPY_CHECKS_CURRENT_SOURCE_APPROVAL_HASH_SCOPE_AND_VISIBILITY_DECISION")
def test_copy_checks_current_source_approval_hash_scope_and_visibility(s93_local_source):
    _, case = s93_local_source
    observed = (
        _s93_reference_denied(case, ("invalidCopy", "unapprovedCopy", "unavailableCopyScope"))
        and case["priorCopy"] == "approved_source_reference_changed_or_unapproved"
        and set(case["ownRuns"]) == {case["firstCopy"]["RunId"], case["edited"]["RunId"]}
        and case["firstCopy"]["ActualContentHash"] == case["firstOriginal"] == case["before"]["ContentHash"]
    )
    _s93_assert(observed, "S206_COPY_CHECKS_CURRENT_SOURCE_APPROVAL_HASH_SCOPE_AND_VISIBILITY", case)


def _s63_current_inventory_reads():
    """Check actual cache responses separately from the project eligibility matrix."""
    import hashlib
    import json

    root = Path(__file__).resolve().parents[2]
    record = (root / "logs/pr32-7a1810e17/private-inventory-63/exit.json").read_bytes()
    assert hashlib.sha256(record).hexdigest() == "a7a70638010a00ad3edb91d8bdc30b2ba17b5cb6ec6d802de8dee8ff02e90d9d"
    receipt = json.loads(record)
    assert receipt["exit"] == 0 and receipt["formalQ7"] is False
    for key in ("source", "observer", "output", "product"):
        ref = receipt[key]
        path = (root / ref["path"]).resolve()
        assert path.is_relative_to(root)
        data = path.read_bytes()
        assert "sha256:" + hashlib.sha256(data).hexdigest() == ref["sha256"]
        if key == "output":
            facts = json.loads(data)
    assert facts["assembly"] == "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    assert receipt["product"]["sha256"] == "sha256:" + facts["assembly"]
    assert hashlib.sha256((root / "PhaseA.Platform/bin/PR32/net8.0/PhaseA.Platform.dll").read_bytes()).hexdigest() == facts["assembly"]
    rows = facts["privateReads"]
    assert len(rows) == 4 and {(r["actor"], r["owner"]) for r in rows} == {
        ("a", "a"), ("a", "b"), ("b", "a"), ("b", "b")
    }
    for item in rows:
        own = item["actor"] == item["owner"]
        assert item["returned"] is own and item["readable"] is own and item["matches"] is own
        assert item["denied"] is (not own) and item["before"] == item["after"]
    shared = facts["sharedReads"]
    assert len(shared) == 2 and {r["actor"] for r in shared} == {"a", "b"}
    assert all(r["ContentHash"] == facts["approvedDigest"] for r in shared)
    return facts["approvedDigest"]


@pytest.mark.cer_assertion("PRIVATE_CACHE_SCOPE_BOUNDARY", "PRIVATE_CACHE_SCOPE_RESULT")
def test_private_cache_entitlements_are_owner_partitioned(s93_local_source):
    try:
        approved_hash = _s63_current_inventory_reads()
    except AssertionError:
        print("FAILURE_ID:PRIVATE_CACHE_SCOPE")
        raise
    result, case = s93_local_source
    decisions = {(item["actor"], item["owner"]): item["eligible"] for item in result["privatePolicy"]}
    observed = (
        _s93_private_scope(result) and _s93_shared_read(case)
        and decisions == {("a", "a"): True, ("a", "b"): False, ("b", "a"): False, ("b", "b"): True}
        and case["before"]["ContentHash"] == case["secondRead"]["ContentHash"] == approved_hash
    )
    _s93_assert(observed, "PRIVATE_CACHE_SCOPE", decisions)


@pytest.mark.cer_assertion("ONE_IMMUTABLE_SHARED_VERSION_BOUNDARY", "ONE_IMMUTABLE_SHARED_VERSION_RESULT")
def test_both_owners_read_one_immutable_approved_version(s93_local_source):
    _, case = s93_local_source
    import re

    root = Path(__file__).resolve().parents[2]
    owners = ("ProjectAssetInventoryService.cs", "ProjectAssetLibraryService.cs")
    operations = set()
    for owner in owners:
        text = (root / "PhaseA.Platform/Readback" / owner).read_text(encoding="utf-8-sig")
        reader = text.split("public sealed partial class NodeApprovedSourceReader", 1)[1]
        operations.update(re.findall(r"public\s+async\s+Task<[^>]+>\s+(\w+)\(", reader))
    reference = case["before"]["Reference"]
    observed = (
        _s93_shared_read(case)
        and all(reference[field] for field in ("SourceId", "Version", "ContentHash", "ApprovalRef"))
        and operations == {"ResolveAsync", "ReadAsync", "QueryAsync", "CopyAsync"}
        and case["firstCopy"]["SourceRef"] == case["secondCopy"]["SourceRef"] == reference
        and case["originalAfterUpdate"] == reference["ContentHash"]
    )
    _s93_assert(observed, "ONE_IMMUTABLE_SHARED_VERSION", (reference, operations))


@pytest.mark.cer_assertion(
    "S206_HOST_MEMORY_KEY_PRESERVES_ALL_APPROVED_QUERY_DIMENSIONS_BOUNDARY",
    "S206_HOST_MEMORY_KEY_PRESERVES_ALL_APPROVED_QUERY_DIMENSIONS_DECISION",
)
def test_host_memory_key_preserves_all_approved_query_dimensions(s93_local_source):
    _, case = s93_local_source
    transitions = {name: case[name] for name in (
        "cold", "warm", "changedTerm", "changedImplementation", "otherOwner", "refreshed"
    )}
    observed = (
        _s93_product_key_shape() and _s93_declared_source_capability()
        and {name for name, state in transitions.items() if state["CacheHit"]} == {"warm"}
        and all(state["ResidentEntries"] == state["EffectiveEntryBound"] == 1 for state in transitions.values())
        and transitions["changedTerm"]["Matched"] is False
        and transitions["changedImplementation"]["Matched"] is True
        and _s93_reference_denied(case, ("invalidHash", "missingApproval", "missingScope"))
    )
    _s93_assert(observed, "S206_HOST_MEMORY_KEY_PRESERVES_ALL_APPROVED_QUERY_DIMENSIONS", transitions)


@pytest.fixture(scope="module")
def s49_local_source():
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s49-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.ApprovedSourceTests.OrdinaryApprovedSourceOwnerAndGeneration"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observed = read_observations(completed, results, method, "S206_S17_ELIGIBILITY:")
    assert observed["distinctOwners"] == observed["distinctWorkspaces"] == 2
    return observed


@pytest.mark.cer_assertion(
    "S206_PRIVATE_CACHE_OWNER_KEY_INCLUDES_ACCOUNT_PROJECT_AND_GENERATION_BOUNDARY",
    "S206_PRIVATE_CACHE_OWNER_KEY_INCLUDES_ACCOUNT_PROJECT_AND_GENERATION_DECISION",
)
def test_private_cache_owner_key_includes_account_project_and_generation(s49_local_source):
    case = s49_local_source["generations"]
    misses = ("initial", "secondMiss", "primaryAfterOtherOwner", "alternateMiss",
              "oldGenerationMiss", "generationMiss")
    hits = ("initialHit", "secondHit", "alternateHit", "oldGenerationHit", "generationHit")
    passed = (
        _s93_private_scope(s49_local_source)
        and all(case[name]["Matched"] and not case[name]["CacheHit"] for name in misses)
        and all(case[name]["Matched"] and case[name]["CacheHit"] for name in hits)
        and all(case[name]["ResidentEntries"] == case[name]["EffectiveEntryBound"] == 1
                for name in (*misses, *hits))
        and case["workspaceIdBefore"] == case["workspaceIdAfter"]
        and case["generationBefore"] != case["generationAfter"]
        and case["activePathMatches"] and case["newCacheAbsent"]
        and case["oldCacheBefore"] == case["oldCacheAfter"]
        and case["newCacheAfterWrite"] == case["newCacheAfterRead"]
        and case["newInventory"] == case["cachedInventory"]
        and case["newInventory"]["CanReadInventory"]
        and case["catalogBefore"] == case["catalogAfter"] == case["version"]["ApprovalRef"]
        and case["sourceBefore"] == case["sourceAfter"] == case["version"]["ContentHash"]
    )
    _s93_assert(passed, "S206_PRIVATE_CACHE_OWNER_KEY_INCLUDES_ACCOUNT_PROJECT_AND_GENERATION", case)


@pytest.mark.cer_assertion(
    "S206_APPROVED_SOURCE_CHANGE_DOES_NOT_INVALIDATE_UNRELATED_PROJECTS_BOUNDARY",
    "S206_APPROVED_SOURCE_CHANGE_DOES_NOT_INVALIDATE_UNRELATED_PROJECTS_DECISION",
)
def test_approved_source_change_does_not_invalidate_unrelated_projects(s49_local_source):
    case = s49_local_source["sourceMatrix"]
    before, after = case["independentBefore"], case["independentAfter"]
    passed = (
        bool(before) and before == after
        and before["RunId"] == case["independentAcceptanceId"]
        and before["ProjectId"] == case["independentProjectId"] != case["project"]
        and before["Status"] == "succeeded"
        and case["independentRunsBefore"] == case["independentRunsAfter"]
        and case["requiresValidationBefore"] is False and case["requiresValidationAfter"] is False
        and case["priorVersion"] == case["priorCopy"] == "approved_source_reference_changed_or_unapproved"
        and case["before"]["Reference"]["Version"] != case["newRead"]["Reference"]["Version"]
        and case["newSourceDigest"] == case["newRead"]["ContentHash"]
        and case["firstAfterUpdate"] == case["independentlyEdited"]
        and case["originalAfterUpdate"] == case["before"]["ContentHash"]
    )
    _s93_assert(passed, "S206_APPROVED_SOURCE_CHANGE_DOES_NOT_INVALIDATE_UNRELATED_PROJECTS", case)


@pytest.mark.cer_assertion(
    "S206_TWO_ORDINARY_OWNERS_READ_SAME_APPROVED_VERSION_ONLY_BOUNDARY",
    "S206_TWO_ORDINARY_OWNERS_READ_SAME_APPROVED_VERSION_ONLY_DECISION",
)
def test_two_ordinary_owners_read_same_approved_version_only(s49_local_source):
    rows = {row["Label"]: row for row in s49_local_source["generations"]["descriptors"]}
    passed = (
        set(rows) == {"a", "b"} and rows["a"]["privateDescriptor"] != rows["b"]["privateDescriptor"]
        and all(row["selectionRejection"] == "source_not_in_protected_approved_catalog"
                for row in rows.values())
        and _s93_shared_read(s49_local_source["sourceMatrix"])
        and rows["a"]["own"] == rows["b"]["own"] == s49_local_source["sourceMatrix"]["before"]
    )
    _s93_assert(passed, "S206_TWO_ORDINARY_OWNERS_READ_SAME_APPROVED_VERSION_ONLY", rows)


@pytest.mark.cer_assertion(
    "S206_SHARED_APPROVED_BYTES_ARE_READ_ONLY_AND_PRIVATE_CATEGORIES_STAY_SCOPED_BOUNDARY",
    "S206_SHARED_APPROVED_BYTES_ARE_READ_ONLY_AND_PRIVATE_CATEGORIES_STAY_SCOPED_DECISION",
)
def test_shared_approved_bytes_are_read_only_and_private_categories_stay_scoped(s49_local_source):
    case = s49_local_source["sourceMatrix"]
    passed = (
        _s93_shared_read(case) and _s93_private_scope(s49_local_source)
        and _s93_same_owned_copy(case) and case["differentPaths"]
        and case["firstOriginal"] == case["secondOriginal"] == case["originalAfterUpdate"]
        and case["firstAfterUpdate"] != case["secondAfterUpdate"] == case["secondOriginal"]
    )
    _s93_assert(passed, "S206_SHARED_APPROVED_BYTES_ARE_READ_ONLY_AND_PRIVATE_CATEGORIES_STAY_SCOPED", case)
