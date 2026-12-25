from pathlib import Path

import pytest

# Pinned native inputs for the S29 HTTP controls.
S29_INTAKE = Path(__file__).resolve().parents[2] / "logs/pr32-closure13/s47-intake.json"
S29_HTTP = Path(__file__).resolve().parents[2] / "logs/pr32-source-08/pr32-native-81e732/s47-verified"
S29_INTAKE_SHA256 = "f5c58c2f940d8c4dc1589ef8629730750f64fac7fbce6c8e9c56273246786d87"

from test_node_authority_cer import (
    projection_contract_audit,
    s44_central_status_boundary,
)
from test_node_role_closure_cer import (
    _read_s83_startup_observation,
    s36_policy,
    s76_maintenance,
)

@pytest.mark.cer_assertion(
    "S206_MISSING_OR_MISMATCHED_OWNER_STOPS_LOCAL_EFFECTS_WITHOUT_FALLBACK_BOUNDARY",
    "S206_MISSING_OR_MISMATCHED_OWNER_STOPS_LOCAL_EFFECTS_WITHOUT_FALLBACK_DECISION",
)
def test_missing_or_mismatched_owner_stops_local_effects_without_fallback(tmp_path):
    """ADR-0061 AD17/19: inspect protected ownership and ordinary read effects independently."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.S206UnresolvedOwnerReadTests.UnresolvedOwnershipPrecedesOrdinaryLocalRead"
    results = tmp_path / "read"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observations = read_observations(completed, results, case, "S206_S47_UNRESOLVED_OWNER:")
    rows = {row["label"]: row for row in observations}
    denied = {
        "unassigned-project": "project_ownership_mismatch",
        "different-owner": "project_ownership_mismatch",
        "different-node": "node_binding_unavailable",
    }
    assert len(observations) == len(rows) == 4 and set(rows) == {"matching", *denied}
    assert all(row["ownershipUnchanged"] and row["contentUnchanged"] and row["fallbackCalls"] == 0
               for row in observations)
    positive = rows["matching"]
    assert (positive["reads"], positive["result"], positive["denial"]) == (
        1, "ordinary owned S47 read fixture", None,
    )
    for label, expected in denied.items():
        assert (rows[label]["reads"], rows[label]["result"], rows[label]["denial"]) == (0, None, expected), label


@pytest.fixture(scope="module")
def s47_current_path_policy(tmp_path_factory):
    """ADR-0061 AD17/19: verify independently typed ownership facts through the real accessor."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.S206LocalResolutionTests.CurrentLocalFactsGateThePathAdapter"
    results = tmp_path_factory.mktemp("s47-path")
    from tempfile import mkdtemp
    import os
    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s47-path-fixture-", dir=root / "logs"))
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, check=False, capture_output=True, encoding="utf-8", errors="replace",
        timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(completed, results, case, "S206_S47_PATH_POLICY:")


def _assert_s47_resolution(observation):
    reasons = {
        "missing-context": "current_context_required",
        "other-account": "project_ownership_mismatch",
        "historical-home": "current_node_authority_required",
        "missing-projection": "current_node_authority_required",
        "other-project-node": "project_ownership_mismatch",
        "other-actual-node": "node_binding_unavailable",
        "missing-project": "project_ownership_mismatch",
        "administrator-other-node": "node_binding_unavailable",
    }
    rows = {row["label"]: row for row in observation["rows"]}
    assert len(observation["rows"]) == len(rows) == 1 + len(reasons)
    assert set(rows) == {"matching", *reasons}
    assert (rows["matching"]["lookups"], rows["matching"]["denial"]) == (1, None)
    for label, reason in reasons.items():
        assert (rows[label]["lookups"], rows[label]["denial"]) == (0, reason), label


@pytest.mark.cer_assertion(
    "S206_DRAFT_ACTUAL_NODE_POLICY_PRECEDES_PATH_ADAPTER_OUTCOME",
    "S206_DRAFT_ACTUAL_NODE_POLICY_PRECEDES_PATH_ADAPTER_PRESERVED",
)
def test_actual_node_policy_precedes_path_adapter(s47_current_path_policy):
    """Check typed denial and zero path calls together with the matching control."""
    _assert_s47_resolution(s47_current_path_policy)


@pytest.mark.cer_assertion(
    "S206_COMPLETE_VERIFIED_OWNERSHIP_CHAIN_IS_REQUIRED_BEFORE_PATH_RESOLUTION_BOUNDARY",
    "S206_COMPLETE_VERIFIED_OWNERSHIP_CHAIN_IS_REQUIRED_BEFORE_PATH_RESOLUTION_DECISION",
)
def test_complete_verified_ownership_chain_is_required_before_path_resolution(s47_current_path_policy):
    """Check administrator scope and the same protected chain when stamping a new project."""
    _assert_s47_resolution(s47_current_path_policy)
    assert s47_current_path_policy["serverStampedMatchingNode"] is True
    assert s47_current_path_policy["deniedCreate"] == "node_binding_unavailable"
    assert s47_current_path_policy["rejectedRows"] == 0


@pytest.fixture(scope="module")
def s47_current_reader_effect(tmp_path_factory):
    """Collect the same ordinary fixture before and after its current authority changes."""
    import os
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.S206PrivateReaderFreshnessTests.PrivateReaderRequiresCurrentCentralStatus"
    results = tmp_path_factory.mktemp("s47-private-fresh")
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180,
        env={**os.environ, "PHASEA_SNAPSHOT_KEY_ROOT": str(results / "snapshot-keys")},
    )
    observations = read_observations(completed, results, case, "S206_S47_PRIVATE_FRESHNESS:")
    rows = {row["state"]: row for row in observations}
    assert len(observations) == len(rows) == 8
    assert all(row["priorReads"] == 1 and row["priorDenial"] is None
               and row["cachedEnabled"] and row["contentUnchanged"]
               and row["externalCalls"] == 0 for row in observations)
    return rows


@pytest.mark.cer_assertion(
    "S206_PRIVATE_READER_USES_CURRENT_TRUSTED_STATE_AT_READ_BOUNDARY",
    "S206_PRIVATE_READER_USES_CURRENT_TRUSTED_STATE_AT_READ_DECISION",
)
def test_private_reader_uses_current_trusted_state_at_read(s47_current_reader_effect):
    rows = s47_current_reader_effect
    reasons = {
        "disabled": "current_account_required",
        "revoked": "current_account_required",
        "expired": "current_account_required",
        "home": "current_node_authority_required",
        "revision": "current_node_authority_required",
    }
    assert (rows["matching"]["reads"], rows["matching"]["denial"]) == (1, None)
    for state, reason in reasons.items():
        assert (rows[state]["reads"], rows[state]["denial"]) == (0, reason), state


@pytest.mark.cer_assertion(
    "S206_PROTECTED_READ_RECHECKS_CURRENT_ROLE_AND_OWNER_AT_EFFECT_BOUNDARY",
    "S206_PROTECTED_READ_RECHECKS_CURRENT_ROLE_AND_OWNER_AT_EFFECT_DECISION",
)
def test_protected_read_rechecks_current_role_and_owner_at_effect(s47_current_reader_effect):
    rows = s47_current_reader_effect
    assert (rows["matching"]["reads"], rows["matching"]["denial"]) == (1, None)
    for state, reason in (
        ("role-stopping", "production_admission_closed"),
        ("other-account", "project_ownership_mismatch"),
        ("home", "current_node_authority_required"),
    ):
        assert (rows[state]["reads"], rows[state]["denial"]) == (0, reason), state


@pytest.mark.cer_assertion(
    "S206_CURRENT_IDENTITY_TUPLE_IS_RECHECKED_BEFORE_FILE_READER_BOUNDARY",
    "S206_CURRENT_IDENTITY_TUPLE_IS_RECHECKED_BEFORE_FILE_READER_DECISION",
)
def test_current_identity_tuple_is_rechecked_before_file_reader(
    s47_current_reader_effect, s47_current_path_policy,
):
    _assert_s47_resolution(s47_current_path_policy)
    rows = s47_current_reader_effect
    assert (rows["matching"]["reads"], rows["matching"]["denial"]) == (1, None)
    for state, reason in (
        ("role-stopping", "production_admission_closed"),
        ("other-account", "project_ownership_mismatch"),
        ("home", "current_node_authority_required"),
        ("revision", "current_node_authority_required"),
    ):
        assert (rows[state]["reads"], rows[state]["denial"], rows[state]["externalCalls"]) == (0, reason, 0)


@pytest.mark.cer_assertion(
    "S206_PROTECTED_WRITE_RECHECKS_EVERY_CURRENT_OWNER_COMPONENT_BOUNDARY",
    "S206_PROTECTED_WRITE_RECHECKS_EVERY_CURRENT_OWNER_COMPONENT_DECISION",
)
def test_protected_write_rechecks_every_current_owner_component(
    s47_current_reader_effect, s47_current_path_policy,
):
    """ADR-0061 AD19: a write rechecks the current binding after acquiring its lock."""
    rows = s47_current_reader_effect
    assert all(row["priorWriteDenial"] is None for row in rows.values())
    assert (rows["matching"]["writeDenial"], rows["matching"]["afterSnapshotFileCount"]) == (None, 2)
    reasons = {
        "disabled": "current_account_required",
        "revoked": "current_account_required",
        "expired": "current_account_required",
        "home": "current_node_authority_required",
        "revision": "current_node_authority_required",
        "role-stopping": "production_admission_closed",
        "other-account": "project_ownership_mismatch",
    }
    assert set(rows) == {"matching", *reasons}
    for state, reason in reasons.items():
        assert (rows[state]["writeDenial"], rows[state]["afterSnapshotFileCount"]) == (reason, 0), state
    _assert_s47_resolution(s47_current_path_policy)
    root = Path(__file__).resolve().parents[2]
    source = (root / "PhaseA.Platform/Workspaces/WorkspaceStorageService.cs").read_text(encoding="utf-8-sig")
    begin = source.index("internal WorkspaceSnapshotRecord CreateSnapshot(")
    section = source[begin:source.index("private void DemandCurrentSnapshotBinding(", begin)]
    lock = section.index("lock (_gate)")
    check = section.index("authorizeBeforeWrite?.Invoke()", lock)
    bind = section.index("DemandCurrentSnapshotBinding(", check)
    publish = section.index("File.WriteAllText(", bind)
    assert lock < check < bind < publish


@pytest.mark.cer_assertion(
    "S206_STAMPED_OWNER_AND_INDIRECT_LOOKUP_SHARE_SERVER_AUTHORITY_BOUNDARY",
    "S206_STAMPED_OWNER_AND_INDIRECT_LOOKUP_SHARE_SERVER_AUTHORITY_DECISION",
)
def test_stamped_owner_and_indirect_lookup_share_server_authority(tmp_path, s47_current_path_policy):
    """ADR-0061 AD19: bind the new server-side stamp and current indirect readers."""
    import json
    from hashlib import sha256
    from runpy import run_path

    from test_node_authority import (
        test_local_actual_home_guards_all_named_resource_class_decisions as check_local_consumers,
    )

    assert s47_current_path_policy["serverStampedMatchingNode"] is True
    assert s47_current_path_policy["rejectedRows"] == 0
    local = tmp_path / "local"
    local.mkdir()
    check_local_consumers(local)

    repository = Path(__file__).resolve().parents[2]
    witnesses = repository / "logs/pr32-source-08/pr32-native-81e732/s47-verified"
    evidence = witnesses
    verifier = witnesses / "verify_http_cases.py"
    assert sha256(verifier.read_bytes()).hexdigest() == (
        "29ff5bef8b0f01b02a48165d01905971fba74a7b1979e7a773b1bb5dbbaa7472"
    )
    raw = (evidence / "result.json").read_bytes()
    assert sha256(raw).hexdigest() == "435691cab673c1df6c4647e9eaa809b9101e6c3ee8664c3212cdd0296cba4863"
    summary = json.loads(raw.decode("utf-8-sig"))
    candidate = repository / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll"
    assert summary["candidate"] == sha256(candidate.read_bytes()).hexdigest()
    assert summary["machine"] == "CHATGPT"
    assert summary["native"] is summary["httpControlsVerified"] is summary["cleanupVerified"] is True
    assert summary["processExited"] is True and summary["testExit"] == 0
    assert summary["runnerRegistrations"] == summary["runnerLaunches"] == summary["workspaceRegistrations"] == 0
    assert summary["error"] is summary["cleanupError"] is None
    validators = run_path(str(verifier))
    actual = [validators["inspect_case"](evidence / "results", reader, owned)
              for reader, owned in validators["HTTP"]]
    assert len(actual) == 8 and actual == summary["observations"]

    root = Path(__file__).resolve().parents[2] / "PhaseA.Platform"
    source = (root / "Readback/ArtifactReadbackService.cs").read_text(encoding="utf-8-sig")
    artifact = source.split("public async Task<ArtifactReadResult?> ReadArtifactForAccountAsync(", 1)[1].split(
        "private static bool IsBrowserReadableArtifact", 1
    )[0]
    run = source.split("public async Task<RunSnapshot?> GetRunForAccountAsync(", 1)[1].split(
        "public async Task<IReadOnlyList<ArtifactSnapshot>>", 1
    )[0]
    assert (artifact.index("GetArtifactAsync(artifactId,") <
            artifact.index("GetProjectSnapshotAsync(artifact.ProjectId,") <
            artifact.index("project.AccountId, accountId") <
            artifact.index("return ReadArtifact("))
    assert (run.index("GetRunSnapshotAsync(runId,") <
            run.index("GetProjectSnapshotAsync(run.ProjectId,") <
            run.index("project.AccountId, accountId") <
            run.index(": run;"))


@pytest.mark.cer_assertion(
    "S206_RESTRICTED_LOCAL_RESOURCE_CAPABILITIES_ARE_OWNED_BY_VERIFIED_CONTEXT_BOUNDARY",
    "S206_RESTRICTED_LOCAL_RESOURCE_CAPABILITIES_ARE_OWNED_BY_VERIFIED_CONTEXT_DECISION",
)
def test_restricted_local_resource_capabilities_are_owned_by_verified_context(tmp_path, projection_contract_audit):
    """ADR-0061 AD17/19: compare ordinary read capability with the current restricted composition."""
    import subprocess
    from trx_support import read_observations

    method = "PhaseA.Platform.Tests.NodeIdentity.S47OwnedReadback.FourOrdinaryReadConsumersShareTheCurrentPhysicalNodeDecision"
    results = tmp_path / "scope"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    runtime = read_observations(completed, results, method, "S206_R13_OWNED_READBACK:")
    categories = ("project", "run", "package", "snapshot")
    assert runtime["eligible"] == dict.fromkeys(categories, True)
    assert runtime["mismatched"] == runtime["withoutContext"] == dict.fromkeys(categories, False)
    assert runtime["unchangedFixture"] and runtime["externalProcessCalls"] == 0

    report = projection_contract_audit
    surfaces = {surface["name"]: surface for surface in report["ordinarySurfaces"]}
    projection = report["routeProjectionDependencies"]
    assert projection == ["NodeAccountProjectionReader"]
    scope_types = {"NodeProjectMetadata", "NodeOperationGuard", "ArtifactReadbackService", *projection}
    assert report["centralStoreRegistered"] and scope_types <= surfaces.keys()
    for name in scope_types:
        scope = surfaces[name]
        assert scope["registeredAsDistinctService"] and not scope["convertibleToCentralAuthority"], name
        assert not scope["publicBroadTypes"] and not scope["publicProtectedOperationNames"], name


@pytest.mark.cer_assertion(
    "S206_COPIED_UNTRUSTED_CONTENT_PRESERVES_EXISTING_OWNED_EDIT_SCOPE_BOUNDARY",
    "S206_COPIED_UNTRUSTED_CONTENT_PRESERVES_EXISTING_OWNED_EDIT_SCOPE_DECISION",
)
def test_copied_untrusted_content_preserves_existing_owned_edit_scope(tmp_path):
    """ADR-0061 AD19/24: inspect owned edits to independent copies of ordinary fixture resources."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.S206CopiedContentScopeTests.ApprovedContentCopiesRetainOrdinaryEditScope"
    results = tmp_path / "copy"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    row = read_observations(completed, results, case, "S206_S47_COPIED_CONTENT:")
    cases = row["observations"]
    assert len(cases) == 4 and {case["category"] for case in cases} == {
        "agents", "skill", "configuration", "evidence",
    }
    assert set(row["available"]) == {"ResolveAsync", "ReadAsync", "QueryAsync", "CopyAsync"}
    for observation in cases:
        assert all(observation[name] for name in (
            "sameInitialCopy", "localEditRetained", "sourceUnchanged", "owned", "authorityUnchanged",
        )), observation["category"]


@pytest.fixture(scope="module")
def s47_native_artifact_scope():
    """Verify the current S47 Windows witness against the attached case artifacts."""
    import json
    from hashlib import sha256
    from xml.etree import ElementTree

    repository = Path(__file__).resolve().parents[2]
    evidence = repository / "logs/pr32-source-08/pr32-native-81e732/s44-verified"
    raw = (evidence / "result.json").read_bytes()
    assert sha256(raw).hexdigest() == "1f54c00f4661d5b2ebd604535f4b593e070fe5dfe501c056e92afd008a1e8956"
    summary = json.loads(raw.decode("utf-8-sig"))
    current = repository / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
    candidate = sha256(current.read_bytes()).hexdigest()
    assert summary["candidate"] == candidate and summary["machine"] == "CHATGPT"
    assert summary["native"] and summary["cleanupVerified"] and summary["httpControlsVerified"]
    assert summary["processExited"] and summary["testExit"] == 0 and summary["runnerLaunches"] == 0
    failures = {"WrongAccount", "WrongHome", "WrongNode", "WrongRole"}
    expected = failures | {"OwnerControl"}
    cases = {row["case"]: row for row in summary["observations"]}
    assert set(cases) == expected and len(summary["observations"]) == len(expected)

    output = {}
    for name, case in cases.items():
        directory = evidence / "results" / name
        report = (directory / "scope.trx").read_bytes()
        assert sha256(report).hexdigest() == case["trxSha256"]
        trx = ElementTree.fromstring(report)
        [row] = trx.findall(".//{*}UnitTestResult")
        assert row.attrib["outcome"] == "Passed"
        assert row.attrib["testName"] == "PhaseA.Platform.Tests.S44NativeScope." + name
        prefix = "S44_NATIVE_SCOPE:"
        [observation] = [
            json.loads(line[len(prefix):])
            for line in (row.findtext(".//{*}StdOut") or "").splitlines()
            if line.startswith(prefix)
        ]
        assert observation["candidate"] == candidate and observation["host"] == "CHATGPT"
        assert observation["case"] == name and observation["fixtureUnchanged"]
        assert observation["managedNetworkConnections"] == 0
        mode = "entry" if name == "WrongRole" else "production"
        assert observation["scope"] == f"disposable-{mode}-role-testserver"
        [deployment] = trx.findall(".//{*}Deployment")
        [attachment] = [
            item.attrib["href"] for collector in trx.findall(".//{*}Collector")
            if collector.attrib.get("uri", "").lower() == "datacollector://microsoft/coverletcodecoverage/1.0"
            for item in collector.findall(".//{*}A")
            if item.attrib.get("href", "").endswith("coverage.cobertura.xml")
        ]
        coverage = (directory / deployment.attrib["runDeploymentRoot"] / "In" / attachment.replace(chr(92), "/")).resolve(strict=True)
        assert coverage.is_relative_to(directory.resolve(strict=True))
        coverage_bytes = coverage.read_bytes()
        assert sha256(coverage_bytes).hexdigest() == case["coverageSha256"]
        [reader] = [
            line for cls in ElementTree.fromstring(coverage_bytes).findall(".//class")
            if cls.attrib["name"] == "PhaseA.Platform.Readback.ArtifactReadbackService"
            and cls.attrib["filename"].replace(chr(92), "/").endswith("/ArtifactReadbackService.cs")
            for line in cls.findall("lines/line") if line.attrib["number"] == "680"
        ]
        hits = int(reader.attrib["hits"])
        assert hits == case["protectedReadHits"] == (1 if name == "OwnerControl" else 0)
        if name == "OwnerControl":
            assert observation["status"] == 200
        else:
            output[name] = observation, hits
    return output


@pytest.mark.cer_assertion(
    "S206_PRIVACY_PRESERVING_ERRORS_KEEP_EXISTING_ROLE_MAPPING_BOUNDARY",
    "S206_PRIVACY_PRESERVING_ERRORS_KEEP_EXISTING_ROLE_MAPPING_DECISION",
)
def test_privacy_preserving_errors_keep_existing_role_mapping(
    s44_central_status_boundary, s47_native_artifact_scope
):
    """ADR-0061 AD19/23: retain distinct safe self, unavailable resource and administrative responses."""
    session = s44_central_status_boundary
    valid, unavailable = session["session"], session["unavailableSession"]
    assert valid["status"] == 200 and valid["account"] == session["owner"]
    assert unavailable["status"] == 409 and unavailable["code"] == "node_binding_unavailable"
    assert unavailable["account"] is unavailable["node"] is unavailable["home"] is None
    assert unavailable["detailFields"] == ["operation"] and unavailable["requestIdPresent"]

    control = session["diagnostic"]
    assert control["status"] == 200 and control["scope"] == "single_node_test"
    assert set(control["fields"]) == {"nodeId", "bindingVersion", "initializationScope"}
    assert session["ordinaryDiagnostic"]["status"] == 403
    assert session["ordinaryDiagnostic"]["error"] == "admin_required"
    for row in (valid, unavailable, control, session["ordinaryDiagnostic"]):
        assert row["noStore"] and not row["privateMarkerPresent"]

    negative_reads = s47_native_artifact_scope
    assert set(negative_reads) == {"WrongAccount", "WrongHome", "WrongNode", "WrongRole"}
    for result, hits in negative_reads.values():
        assert result["denial"] == result["absent"]
        assert result["denial"]["status"] in {403, 404} and result["denial"]["noStore"]
        assert hits == 0

    program = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    route = program.split('app.MapGet("/api/session",', 1)[1].split('app.MapGet("/api/account/active-run",', 1)[0]
    assert route.index("GetCurrentNodeProjectionAsync(") < route.index("statusCode: 409") < route.index("Results.Ok(")
    assert not any(name in route for name in ("ArtifactReadbackService", "GetProjectSnapshotAsync", "RepoPath", "File."))


@pytest.mark.cer_assertion(
    "S206_UNINITIALIZED_OR_INCONSISTENT_SELF_GETS_SAFE_409_BEFORE_ANY_FILE_ACCESS_BOUNDARY",
    "S206_UNINITIALIZED_OR_INCONSISTENT_SELF_GETS_SAFE_409_BEFORE_ANY_FILE_ACCESS_DECISION",
)
def test_uninitialized_or_inconsistent_self_gets_safe_409_before_any_file_access(
    s44_central_status_boundary, s47_current_path_policy
):
    """ADR-0061 AD19/23: pair self-route responses with the local path counter."""
    import json
    from hashlib import sha256

    root = Path(__file__).resolve().parents[2]
    observation = root / "logs/pr32-7a1810e17/installation-observations/s45-unified-absent-owner-legacy/witness.stdout"
    raw = observation.read_bytes()
    assert sha256(raw).hexdigest() == "1fdbfd8d8204cb9948b2a413f1f4fc6089345fc55fe64100741b40eac97870c4"
    prefix = "S206_ENTRY_WITNESS:"
    [text] = [row[len(prefix):] for row in raw.decode("utf-8-sig").splitlines() if row.startswith(prefix)]
    uninitialized = json.loads(text)
    candidate = sha256((root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll").read_bytes()).hexdigest()
    assert uninitialized["assemblySha256"] == candidate
    assert uninitialized["mode"] == "legacy" and uninitialized["sessionPass"]
    assert uninitialized["sessionStatus"] == 409 and uninitialized["typedCode"] == "node_binding_unavailable"
    assert uninitialized["noStore"] and uninitialized["retainedUnchanged"]
    assert uninitialized["diagnosticOperation"] == "read_current_session"
    assert set(uninitialized["sessionFields"]) == {"code", "details", "error", "message", "requestId"}
    assert not uninitialized["ordinaryQueueRegistered"] and not uninitialized["restoreRegistered"]

    current = s44_central_status_boundary
    assert current["session"] == current["restoredSession"] and current["session"]["status"] == 200
    inconsistent = current["unavailableSession"]
    assert inconsistent["status"] == 409 and inconsistent["code"] == "node_binding_unavailable"
    assert inconsistent["noStore"] and not inconsistent["privateMarkerPresent"]
    assert inconsistent["detailFields"] == ["operation"]
    assert current["diagnostic"]["status"] == 200 and not current["diagnostic"]["privateMarkerPresent"]
    assert set(current["diagnostic"]["fields"]) == {"nodeId", "bindingVersion", "initializationScope"}
    assert current["ordinaryDiagnostic"]["status"] == 403
    _assert_s47_resolution(s47_current_path_policy)


@pytest.mark.cer_assertion(
    "S206_PROJECTION_FILE_READBACK_AND_LOGS_EXCLUDE_CREDENTIAL_MATERIAL_BOUNDARY",
    "S206_PROJECTION_FILE_READBACK_AND_LOGS_EXCLUDE_CREDENTIAL_MATERIAL_DECISION",
)
def test_projection_file_readback_and_logs_exclude_credential_material(tmp_path):
    """ADR-0061 AD14/17/19: compare protected synthetic canaries with three ordinary surfaces."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.S206ReadbackPrivacyTests.OrdinaryProjectionArtifactAndLogsExcludePrivateFixtureValues"
    results = tmp_path / "privacy"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    row = read_observations(completed, results, case, "S206_S47_READBACK_PRIVACY:")
    assert set(row["projectionFields"]) == {"AccountId", "AuthorityRevision", "HomeNodeId", "IsEnabled"}
    assert set(row["ownedFileFields"]) == {"ArtifactId", "ArtifactType", "RelativePath", "Summary", "Content", "ContentType"}
    assert all(row[name] for name in (
        "projectionOwn", "projectionPrivateValuesAbsent", "fileOwn", "filePrivateValuesAbsent",
        "ordinaryLogObserved", "logPrivateValuesAbsent",
    ))


@pytest.mark.cer_assertion(
    "S206_ACTIVATION_REQUIRES_FRESH_CENTRAL_DECISION_AND_HOME_REVISION_BOUNDARY",
    "S206_ACTIVATION_REQUIRES_FRESH_CENTRAL_DECISION_AND_HOME_REVISION_DECISION",
)
def test_activation_requires_fresh_central_decision_and_home_revision(tmp_path):
    """ADR-0061 AD17/19/21: prior admission does not substitute for current activation."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.S206ActivationFreshnessTests.ActivationRequiresCurrentCentralAuthority"
    results = tmp_path / "activation"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observations = read_observations(completed, results, case, "S206_S47_ACTIVATION_FRESHNESS:")
    rows = {row["state"]: row for row in observations}
    reasons = {
        "disabled": "current_account_required",
        "revoked": "current_account_required",
        "expired": "current_account_required",
        "home": "current_node_authority_required",
        "revision": "current_node_authority_required",
    }
    assert len(rows) == len(observations) == 6 and set(rows) == {"matching", *reasons}
    assert all(row["cacheEnabled"] and row["contentUnchanged"] for row in observations)
    valid = rows["matching"]
    assert valid["denial"] is None and valid["generationActivated"] and valid["committed"] and valid["lockReleased"]
    assert not valid["pointerUnchanged"]
    for state, reason in reasons.items():
        row = rows[state]
        assert row["denial"] == reason and not row["generationActivated"] and not row["committed"], state
        assert all(row[name] for name in ("projectUnchanged", "runUnchanged", "pointerUnchanged", "lockRetained")), state


@pytest.mark.cer_assertion(
    "S206_ORDINARY_TEST_SESSION_AND_PROJECT_USE_PRESERVE_SAME_PHYSICAL_HOME_BOUNDARY",
    "S206_ORDINARY_TEST_SESSION_AND_PROJECT_USE_PRESERVE_SAME_PHYSICAL_HOME_DECISION",
)
def test_ordinary_test_session_and_project_use_preserve_same_physical_home(tmp_path):
    """ADR-0061 AD15/16/19: compare current entry and project identity on one owned node."""
    import subprocess
    from trx_support import read_observations

    case = "PhaseA.Platform.Tests.NodeIdentity.S206SessionHomeTests.EntrySessionAndOwnedProjectRetainPhysicalHome"
    results = tmp_path / "home"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=Path(__file__).resolve().parents[2], shell=False, check=False,
        capture_output=True, encoding="utf-8", errors="replace", timeout=180,
    )
    row = read_observations(completed, results, case, "S206_S47_SESSION_HOME:")
    assert row == {
        "sessionStable": True,
        "sessionOwned": True,
        "sessionAtPhysicalHome": True,
        "projectStable": True,
        "projectOwned": True,
        "entryRoles": "entry",
        "projectRoles": "production",
    }


@pytest.mark.cer_assertion(
    "S206_PROJECT_LOCK_POLICY_REQUIRES_CURRENT_LOCAL_ROLE_AND_OWNER_BOUNDARY",
    "S206_PROJECT_LOCK_POLICY_REQUIRES_CURRENT_LOCAL_ROLE_AND_OWNER_DECISION",
)
def test_project_lock_policy_requires_current_local_role_and_owner(s36_policy):
    """ADR-0061 AD17/19/20: compare owned lease eligibility and preserve the existing guard."""
    observations = s36_policy["rows"]
    cases = {case["name"]: case for case in observations}
    assert len(cases) == len(observations)
    first, current = s36_policy["firstLease"], s36_policy["secondLease"]
    assert s36_policy["firstAcquired"] and s36_policy["secondAcquired"]
    assert s36_policy["existingLockPreserved"] and first["Fence"] < current["Fence"]
    assert first["LeaseId"] == s36_policy["firstRun"]
    assert current["LeaseId"] == s36_policy["secondRun"]
    eligible = cases["verified"]
    assert eligible["lease"] == current and eligible["leaseDenial"] is None and eligible["callbacks"] == 1
    denials = {
        "entry": "production_role_disabled",
        "node": "node_binding_unavailable",
        "home": "current_node_authority_required",
    }
    for label, denial in denials.items():
        row = cases[label]
        assert row["lease"] is None and row["leaseDenial"] == denial and row["callbacks"] == 0, label
    assert {row["retainedLock"] for row in observations} == {current["LeaseId"]}


@pytest.fixture(scope="module")
def s47_entry_http():
    """Run the ordinary entry-role HTTP matrix against this candidate."""
    return _read_s83_startup_observation(
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24EntryOnlyBrowserAndHttpObservations",
        "S206_S24_ENTRY_HTTP_ROLES:",
    )


@pytest.mark.cer_assertion(
    "S206_ENTRY_ONLY_MISMATCH_NEVER_SEEDS_OR_CREATES_PROJECT_BOUNDARY",
    "S206_ENTRY_ONLY_MISMATCH_NEVER_SEEDS_OR_CREATES_PROJECT_DECISION",
)
def test_entry_only_mismatch_never_seeds_or_creates_project(s76_maintenance, s47_entry_http):
    """ADR-0061 AD19/20: compare normal route, seed and bootstrap outcomes in owned fixtures."""
    http = s47_entry_http
    assert http["observed"]["project-create"] == "role_disabled"
    assert http["projectsUnchanged"] and http["runsUnchanged"]

    creation = _read_s83_startup_observation(
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24DirectCreationAndMaintenanceUseCurrentRole",
        "S206_S24_WORKSPACE_ROLE:",
    )
    assert creation["creationDenied"] and creation["entryMaintenanceDenied"]
    assert creation["entrySeederCalls"] == 0 and creation["authorizedSeederCalls"] == 1
    entry, production = s76_maintenance["entry"], s76_maintenance["production"]
    assert entry["decisions"]["seed"] == entry["decisions"]["bootstrap-dispatch"] == "production_role_disabled"
    assert entry["directSeedCount"] == entry["totalSeedCount"] == entry["processCalls"] == 0
    assert entry["bootstrapAfterDispatch"] == entry["before"][1] == "initial"
    assert production["decisions"]["seed"] == production["decisions"]["bootstrap-dispatch"] == "admitted"
    assert production["totalSeedCount"] > production["directSeedCount"] > 0
    assert production["bootstrapAfterDispatch"] == "succeeded"


@pytest.mark.cer_assertion(
    "S206_RESTRICTED_WORKSPACE_AND_ACTIVATION_SERVICES_EXPOSE_ONLY_SCOPED_OPERATIONS_BOUNDARY",
    "S206_RESTRICTED_WORKSPACE_AND_ACTIVATION_SERVICES_EXPOSE_ONLY_SCOPED_OPERATIONS_DECISION",
)
def test_restricted_workspace_and_activation_services_expose_only_scoped_operations(
    projection_contract_audit, s36_policy,
):
    """ADR-0061 AD19/21: keep the ordinary lock and activation operations scoped."""
    surfaces = {surface["name"]: surface for surface in projection_contract_audit["ordinarySurfaces"]}
    for name in ("NodeProjectMetadata", "NodeOperationGuard"):
        surface = surfaces[name]
        assert surface["registeredAsDistinctService"] and not surface["convertibleToCentralAuthority"]
        assert not surface["publicBroadTypes"] and not surface["publicProtectedOperationNames"]

    cases = {case["name"]: case for case in s36_policy["rows"]}
    assert s36_policy["existingLockPreserved"] and cases["verified"]["lease"] == s36_policy["secondLease"]
    assert cases["verified"]["callbacks"] == 1
    for name in ("entry", "node", "home"):
        assert cases[name]["lease"] is None and cases[name]["callbacks"] == 0

    activation = _read_s83_startup_observation(
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11RestoreActivationOwnerGate",
        "S206_S11_RESTORE_ACTIVATION_GATE:",
    )
    assert activation["currentActivated"] and activation["ownedWorkspaceRetained"]
    assert activation["committedStatus"] == "succeeded" and activation["released"]
    assert {case["mode"] for case in activation["denied"]} == {"other-node", "production-stopping"}
    for case in activation["denied"]:
        assert all(case[key] for key in ("workspaceUnchanged", "runUnchanged", "activationUnchanged", "leaseRetained"))

    # Read the implementation to verify ordering without exercising an unregistered destination.
    root = Path(__file__).resolve().parents[2]
    restore = (root / "PhaseA.Platform/Workspaces/RestoreService.cs").read_text(encoding="utf-8-sig")
    entry = restore.split("private RestoreAttempt RestoreCore(", 1)[1].split(
        "private static FileStream AcquireCrossProcessCoordination(", 1
    )[0]
    before_coordination, coordination, _ = entry.partition("AcquireCrossProcessCoordination(")
    assert coordination
    destination_is_checked = "RequireCurrentRestoreDestination(" in before_coordination
    if not destination_is_checked:
        print("FAILURE_ID:S206_RESTRICTED_WORKSPACE_AND_ACTIVATION_SERVICES_EXPOSE_ONLY_SCOPED_OPERATIONS")
    assert destination_is_checked, "Restore coordination requires a verified current destination."


@pytest.mark.cer_assertion(
    "S206_PUBLICATION_USES_COMPLETE_CURRENT_OWNERSHIP_EQUALITY_BOUNDARY",
    "S206_PUBLICATION_USES_COMPLETE_CURRENT_OWNERSHIP_EQUALITY_DECISION",
)
def test_publication_uses_complete_current_ownership_equality(s47_current_path_policy):
    """ADR-0061 AD19/21: verify current candidate-bound publication observations."""
    import json
    from hashlib import sha256

    root = Path(__file__).resolve().parents[2]
    evidence = root / "logs/pr32-source-08/pr32-native-81e732/s47"
    binary = root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll"
    candidate = sha256(binary.read_bytes()).hexdigest()

    def publication_observation(evidence_path, digest):
        raw = (evidence / evidence_path).read_bytes()
        assert sha256(raw).hexdigest() == digest
        observed = json.loads(raw)
        assert observed["candidateAssemblySha256"] == candidate
        assert observed["formalQ7"] is False
        return observed["cases"]

    counters = {
        row["name"]: row for row in publication_observation(
            "o47/result.json",
            "46320c5ce7779477b99090fcb657941642117fc950ea4f9cd68512788fd017dc",
        )
    }
    reasons = {"account-home": "current_node_authority_required", "project-node": "project_ownership_mismatch"}
    assert counters.keys() == reasons.keys()
    for name, reason in reasons.items():
        row = counters[name]
        assert row["publishAttempts"] == 1 and row["publishDenial"] == reason
        assert row["publicationEffects"] == row["publishingRequests"] == row["publishingConnections"] == 0
        assert row["retained"] is True and row["authorityRowsReassigned"] is False

    revisions = {
        row["mode"]: row for row in publication_observation(
            "p47/result.json",
            "23746125adf49acb69a3eb740a9c6855255a00a54997002a800601d28cead335",
        )
    }
    assert revisions["current"]["publicationDecision"] == "Published" and revisions["current"]["published"]
    for name in ("projection-disabled", "projection-stale"):
        row = revisions[name]
        assert row["checks"] == 2 and row["reachedStaging"] and row["testedThroughEffectGuard"]
        assert row["projectedDecision"] == "current_node_authority_required"
        assert row["publicationDecision"] == "Quarantined" and not row["published"] and row["stateRetained"]

    roles = {
        row["mode"]: row for row in publication_observation(
            "r47/result.json",
            "4f78f159d46e6938ae22ff53b38a2bba7b91b2a2526501b7957a1c0b8f974408",
        )
    }
    assert roles["current"]["decision"] == "Published" and roles["current"]["published"]
    denied = roles["role-disabled"]
    assert denied["checks"] == 2 and denied["reachedAfterStaging"] and denied["disabled"]
    assert denied["decision"] == "Quarantined" and not denied["published"]
    assert denied["originalUnchanged"] and denied["activeProjectUnchanged"] and denied["ownedLeaseRetained"]
    _assert_s47_resolution(s47_current_path_policy)


@pytest.mark.cer_assertion(
    "S206_ENTRY_ROLE_ONLY_ROUTES_OWNED_HOME_AND_DENIES_PRODUCTION_FAMILIES_BOUNDARY",
    "S206_ENTRY_ROLE_ONLY_ROUTES_OWNED_HOME_AND_DENIES_PRODUCTION_FAMILIES_DECISION",
)
def test_entry_role_only_routes_owned_home_and_denies_production_families(s47_current_reader_effect, s47_entry_http):
    """ADR-0061 AD19/20: verify the entry HTTP matrix and current local ownership guards."""
    observation = _read_s83_startup_observation(
        "PhaseA.Platform.Tests.NodeIdentity.S206SessionHomeTests.EntrySessionAndOwnedProjectRetainPhysicalHome",
        "S206_S47_SESSION_HOME:",
    )
    assert observation["sessionOwned"] and observation["sessionAtPhysicalHome"] and observation["sessionStable"]
    assert observation["projectOwned"] and observation["projectStable"]
    assert (observation["entryRoles"], observation["projectRoles"]) == ("entry", "production")

    entry = s47_entry_http
    assert (entry["session"], entry["allowedAdmin"], entry["ordinaryAdminDenied"]) == (200, 200, 403)
    for name in (
        "project-create", "project-read", "chat-send", "workflow-intent", "snapshot", "snapshot-restore",
        "package-list", "package-create", "package-restore", "run-read", "run-cancel-ordinary",
    ):
        assert entry["observed"][name] == "role_disabled", name
    assert entry["projectsUnchanged"] and entry["runsUnchanged"] and entry["retainedRunUnchanged"]
    home = s47_current_reader_effect["home"]
    assert home["homeFamilyDenials"] == dict.fromkeys(
        ("create", "read", "write", "run", "package", "restore"), "current_node_authority_required"
    )
    assert home["reads"] == home["afterSnapshotFileCount"] == home["externalCalls"] == 0
    assert home["contentUnchanged"]
