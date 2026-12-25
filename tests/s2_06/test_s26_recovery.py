"""ADR-0061 AD19/20: keep all S26 acceptance assertions and reuse intact Windows observations."""
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import xml.etree.ElementTree as ET

import pytest

WORKSPACE = Path(__file__).resolve().parents[2]
INPUTS = WORKSPACE / "logs/s206-unified-recovery-01/s26-current-controls"
ROOT = INPUTS / "archive-view"


def _s26_checked(path, expected):
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == expected, path
    return raw


CURRENT = WORKSPACE / "logs/pr32-closure16/managed/controls"

def _s26_current_control(name):
    from entry_boundary_evidence import verify_managed_build

    verify_managed_build()
    _check_retained_sources()
    app = WORKSPACE / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
    _s26_checked(app, "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8")
    test = app.with_name("PhaseA.Platform.Tests.dll")
    _s26_checked(test, "309be150463fbd7cfcedc8eabdc720b6d5758e7e65d5a6ca2fce7718aae3320e")
    folder = CURRENT
    assert _s26_checked(folder / "exit.txt", "5feceb66ffc86f38d952786c6d696c79c2dbc239dd4e91b46729d73a27fb57e9").decode("utf-8-sig").strip() == "0"
    trace = _s26_checked(folder / "host.log", "778df30d3c5cc0aea58973a6b0059692fd521c71b7f2e20c9b52e87f326c42aa").decode("utf-8", errors="replace")
    trace = trace.replace(chr(92), "/").casefold()
    for binary in (app, test):
        assert f"adding tpa entry: {binary.as_posix().casefold()}," in trace
    report = ET.fromstring(_s26_checked(folder / "result.trx", "2dea536aa0d0946404afd0da2ca6e1db234ee1113a6f1db4f55a92b8fdcee474"))
    definitions = {node.get("id"): node.find("{*}TestMethod") for node in report.findall(".//{*}UnitTest")}
    (result,) = (row for row in report.findall(".//{*}UnitTestResult")
                 if definitions[row.get("testId")].get("name") == name)
    assert definitions[result.get("testId")].get("className").split(",")[0] == "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests"
    assert result.get("outcome") == "Passed"


def _s26_check_project_creation(_tmp_path, _failure_id):
    _s26_current_control("S26ProjectCreationLeavesOwnershipDenialToMiddleware")


def _s26_check_ordinary_iteration_goal(_tmp_path, _failure_id):
    _s26_current_control("S26OrdinaryOwnerGetsIterationGoalPrerequisiteResult")


@pytest.fixture(autouse=True, scope="module")
def verify_native_originals():
    _check_retained_sources()


def _check_retained_sources():
    raw = _s26_checked(INPUTS / "archive-view-manifest.json", "334b748b32cb3fecaf9dd92f0db902c8f6be2c0563d171c7d56baa68568df515")
    for relative, expected in json.loads(raw).items():
        path = (ROOT / relative).resolve(strict=True)
        assert path.is_relative_to(ROOT)
        _s26_checked(path, expected)
        if relative.startswith("PhaseA.Platform/"):
            # The preserved Windows archive keeps its exact historical sources.
            # The current Program.cs is independently pinned to the PR 32 managed controls.
            if relative == "PhaseA.Platform/Program.cs":
                _s26_checked(WORKSPACE / relative, "f8be9ada22dc3df25da7e601c3bd0b48bb8ae95179441139e8eec6bb9b5562a5")
            else:
                _s26_checked(WORKSPACE / relative, expected)


def _s11_queue_gate_problems(observation):
    modes = {"current", "entry-only", "other-node"}
    families = {"project-creation", "unkeyed", "prototype-creation", "asset-generation", "web-preview"}
    overloads = {
        "execute": (1, 1, 0),
        "execute-start-context": (2, 1, 0),
        "execute-authorized": (3, 1, 1),
        "enter": (1, 0, 0),
        "try-enter": (1, 0, 0),
    }
    rows = observation["observed"]
    identities = {(row["mode"], row["family"], row["overload"]) for row in rows}
    expected = {(mode, family, overload) for mode in modes for family in families for overload in overloads}
    if identities != expected or len(rows) != len(expected):
        raise RuntimeError(f"Missing or duplicate S11 queue observations: {expected - identities}")
    problems = []
    for row in rows:
        mode, family, overload = row["mode"], row["family"], row["overload"]
        if mode == "current":
            allowed = row["denial"] is None and (
                row["result"], row["callbacks"], row["dispatchChecks"]
            ) == overloads[overload]
        else:
            allowed = (
                row["denial"] == {"entry-only": "production_role_disabled", "other-node": "node_binding_unavailable"}[mode]
                and row["result"] is None
                and row["callbacks"] == row["dispatchChecks"] == 0
            )
        if not allowed or any(row[name] for name in (
            "alternateDuringCallback", "alternateQueued", "selectedDepth",
        )):
            problems.append((mode, family, overload, row))
    if not observation["databaseUnchanged"]:
        problems.append("queue controls changed the owned fixture database")
    return problems


def test_s26_native_owner_http_originals_preserve_observed_controls():
    """Bind observed production reads to the tested build and retained Windows artifacts."""
    package = ROOT / "logs/s26/native-owner-http"
    originals = package / "originals"
    result_bytes = (originals / "result.json").read_bytes()
    trx_bytes = (originals / "scope.trx").read_bytes()
    coverage_bytes = (originals / "coverage.cobertura.xml").read_bytes()
    manifest_bytes = (originals / "package-manifest.json").read_bytes()
    product = ROOT / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
    manifest = json.loads(manifest_bytes)
    result = json.loads(result_bytes)
    case, = result["observations"]
    routes = {
        "session", "project-list", "project-runs", "run", "workflow", "packages",
        "gdd", "ordinary-artifact", "workbench", "project-page",
    }

    assert sha256(result_bytes).hexdigest() == "c6157df9a7913bc1a358f7b609675683f226e94a9a60c93c3cafa5c240067e00"
    assert sha256(manifest_bytes).hexdigest() == "97f69fdce02605d49e22263abe74575df177045f8b7a48aa0cd0ec9138dffc35"
    assert sha256(trx_bytes).hexdigest() == case["trxSha256"] == "dbc956b5227776ff4342689b0ab9b4884323e94d78f099bff70c70923b301085"
    assert sha256(coverage_bytes).hexdigest() == case["coverageSha256"] == "968b55c598fc27a7bc8a3d1f772e0adf7ebfdeac7532d203dd40d74bcc1766f6"
    assert manifest["slice_id"] == "S26"
    assert manifest["plan_sha256"] == "ed89f0a690966f6f80667f0af2265bae204e09b79bb847293379fe49ed51a3e9"
    assert manifest["candidate_assembly_sha256"] == result["candidate"] == sha256(product.read_bytes()).hexdigest()
    assert manifest["cases"] == [case["case"]] == ["OwnerControl"]
    assert result["machine"] == manifest["isolated_machine"] == "CHATGPT"
    assert result["native"] and result["processExited"] and result["testExit"] == 0
    assert result["cleanupVerified"] and result["httpControlsVerified"]
    assert result["workspaceRegistrations"] == result["runnerRegistrations"] == 1
    assert result["runnerLaunches"] == 0 and result["formalQ7"] is False

    namespaces = {"trx": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
    report = ET.fromstring(trx_bytes)
    test_result, = report.findall("./trx:Results/trx:UnitTestResult", namespaces)
    assert test_result.get("outcome") == "Passed"
    assert test_result.get("testName") == manifest["exact_test"] + ".OwnerControl"
    stdout = test_result.findtext("./trx:Output/trx:StdOut", namespaces=namespaces)
    prefix = "S206_S26_NATIVE_OWNER_HTTP:"
    raw_readback, = (line.strip()[len(prefix):] for line in stdout.splitlines() if line.strip().startswith(prefix))
    observed = json.loads(raw_readback)
    assert observed == case["ownerReadback"]
    assert observed["candidate"] == result["candidate"] and observed["host"] == "CHATGPT"
    assert observed["fixtureUnchanged"] and observed["registrationCleanupReturned"]
    assert observed["managedNetworkConnections"] == 0
    assert observed["responses"] == dict.fromkeys(routes, 200)

    coverage = ET.fromstring(coverage_bytes)
    reader_line, = coverage.findall(
        ".//class[@name='PhaseA.Platform.Readback.ArtifactReadbackService']/lines/line[@number='680']"
    )
    assert int(reader_line.get("hits")) == case["protectedReadHits"] == 1


def test_s26_denial_originals_record_workflow_transport_failure():
    """Reconcile the baseline failure with the exact native process and coverage attachments."""
    originals = ROOT / "logs/s26/native-denial-http/originals"
    summary_bytes = (originals / "result.json").read_bytes()
    manifest_bytes = (originals / "package-manifest.json").read_bytes()
    assert sha256(summary_bytes).hexdigest() == "a4c716a5ab1de8604d53607bdf875b3846cd4276c08798836286c1c5fb8d97a8"
    assert sha256(manifest_bytes).hexdigest() == "3fe8dfc770ce63ee1bec75b1c35c1280d7d7119afdaa3cf07304682339ef31ce"
    summary = json.loads(summary_bytes)
    manifest = json.loads(manifest_bytes)
    assert summary["candidate"] == manifest["candidate_assembly_sha256"]
    assert summary["machine"] == manifest["isolated_machine"] == "CHATGPT"
    assert summary["processExited"] and summary["testExit"] == 0
    assert summary["cleanupVerified"] and summary["httpObservationsCaptured"]
    assert summary["runnerLaunches"] == 0 and summary["compatibleDenialsVerified"] is False
    assert summary["formalQ7"] is False

    namespaces = {"trx": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
    expected = {"project-runs", "workflow", "chat-history", "packages", "gdd", "run"}
    assert [row["case"] for row in summary["observations"]] == manifest["cases"]
    for row in summary["observations"]:
        case = row["case"]
        trx = (originals / case / "scope.trx").read_bytes()
        coverage = (originals / case / "coverage.cobertura.xml").read_bytes()
        assert sha256(trx).hexdigest() == row["trxSha256"]
        assert sha256(coverage).hexdigest() == row["coverageSha256"]
        test, = ET.fromstring(trx).findall("./trx:Results/trx:UnitTestResult", namespaces)
        assert test.get("outcome") == "Passed" and test.get("testName") == manifest["exact_test"] + "." + case
        prefix = "S206_S26_NATIVE_DENIAL_HTTP:"
        stdout = test.findtext("./trx:Output/trx:StdOut", namespaces=namespaces)
        readback, = (line.strip()[len(prefix):] for line in stdout.splitlines() if line.strip().startswith(prefix))
        measured = json.loads(readback)
        assert measured["host"] == "CHATGPT" and measured["candidate"] == summary["candidate"]
        assert measured["scenario"] == case and measured["responses"] == row["responses"]
        assert measured["fixtureUnchanged"] and measured["registrationCleanupReturned"] and measured["networkCalls"] == 0
        broken = {"workflow"} if case in {"WrongHome", "WrongNode"} else set()
        assert set(row["incompatible"]) == broken
        assert row["responses"].keys() == expected
        for route, response in row["responses"].items():
            assert response == (
                {"status": 500, "noStore": True, "error": "workflow_route_failed"} if route in broken
                else {"status": 404, "noStore": True, "error": "project_not_found"}
            )


def test_s26_workflow_native_repair_preserves_owner_and_denial():
    """Reconcile the repaired workflow route with its sealed Windows run and binary."""
    originals = ROOT / "logs/s26/native-workflow-repair/originals"
    summary_bytes = (originals / "result.json").read_bytes()
    manifest_bytes = (originals / "package-manifest.json").read_bytes()
    assert sha256(summary_bytes).hexdigest() == "6273dc792c10efa719478919fe3cc6da696b5beb924c38cb5c52e26256a5870b"
    assert sha256(manifest_bytes).hexdigest() == "f3f9231d270c401cc5e8d1ed030e5fd37318d2f85f4677892e6cb1a688f31509"
    summary, manifest = json.loads(summary_bytes), json.loads(manifest_bytes)
    product = ROOT / "PhaseA.Platform.Tests/bin/S26Compat/net8.0/PhaseA.Platform.dll"
    assert summary["candidate"] == manifest["candidate_assembly_sha256"] == sha256(product.read_bytes()).hexdigest()
    assert summary["machine"] == manifest["isolated_machine"] == "CHATGPT"
    assert summary["native"] and summary["processExited"] and summary["testExit"] == 0
    assert summary["cleanupVerified"] and summary["httpObservationsCaptured"] and summary["workflowContractVerified"]
    assert summary["runnerRegistrations"] == summary["workspaceRegistrations"] == 3
    assert summary["runnerLaunches"] == 0 and summary["formalQ7"] is False

    namespace = {"trx": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
    assert [row["case"] for row in summary["observations"]] == manifest["cases"] == [
        "OwnerControl", "WrongHome", "WrongNode",
    ]
    for row in summary["observations"]:
        case = row["case"]
        trx = (originals / case / "scope.trx").read_bytes()
        coverage = (originals / case / "coverage.cobertura.xml").read_bytes()
        assert sha256(trx).hexdigest() == row["trxSha256"]
        assert sha256(coverage).hexdigest() == row["coverageSha256"]
        unit, = ET.fromstring(trx).findall("./trx:Results/trx:UnitTestResult", namespace)
        assert unit.get("outcome") == "Passed"
        assert unit.get("testName") == manifest["exact_test"] + "." + case
        stdout = unit.findtext("./trx:Output/trx:StdOut", namespaces=namespace)
        prefix = "S206_S26_NATIVE_WORKFLOW_HTTP:"
        record, = (line.strip()[len(prefix):] for line in stdout.splitlines() if line.strip().startswith(prefix))
        native = json.loads(record)
        assert native["candidate"] == summary["candidate"] and native["host"] == "CHATGPT"
        assert native["scenario"] == case and native["responses"] == row["responses"]
        assert native["fixtureUnchanged"] and native["registrationCleanupReturned"] and native["networkCalls"] == 0
        assert not row["incompatible"]
        owner = case == "OwnerControl"
        assert row["responses"] == {"workflow": {
            "status": 200 if owner else 404,
            "noStore": True,
            "ownedProjectMatched": owner,
            "error": None if owner else "project_not_found",
        }}


def _s26_archived_managed_rows(filename, digest, prefix):
    """Read passing, uniquely identified .NET records from the verified run."""
    path = ROOT / "logs/s26" / filename
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise RuntimeError(f"S26 managed evidence changed: {filename}")
    ns = {"trx": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
    report = ET.fromstring(raw)
    names = set()
    for row in report.findall("./trx:Results/trx:UnitTestResult", ns):
        stdout = row.findtext("./trx:Output/trx:StdOut", default="", namespaces=ns)
        observations = [line.strip()[len(prefix):] for line in stdout.splitlines() if line.strip().startswith(prefix)]
        if not observations:
            continue
        name = row.get("testName")
        if len(observations) != 1 or row.get("outcome") != "Passed" or name in names:
            raise RuntimeError(f"S26 ambiguous or unsuccessful managed evidence: {filename}: {name}")
        names.add(name)
        yield name.rsplit("NodeRoleClosureTests.", 1)[-1], json.loads(observations[0])


def _s26_check_observation(condition, failure_id, detail):
    if not condition:
        print("FAILURE_ID:" + failure_id)
    assert condition, detail


def _s26_remaining_routes():
    native = ROOT / "logs/s26/native-remaining-http"
    previous = native / "failed-62b65aca0034-359d3d52"
    current = native / "repaired-originals"
    input_path = current / "candidate-package.json"
    if not input_path.is_file():
        raise RuntimeError("S26 needs the original Windows results for the repaired creation route.")

    # The unchanged owner and other-account paths retain their original raw witness.
    # The changed rejection path is measured on the repaired candidate.
    package = json.loads(input_path.read_bytes())
    manifest_bytes = (current / "package-manifest.json").read_bytes()
    assert sha256(manifest_bytes).hexdigest() == package["manifest_sha256"]
    manifest = json.loads(manifest_bytes)
    summary = json.loads((current / "result.json").read_bytes())
    for name, expected in package["changed_sources"].items():
        assert sha256((ROOT / name).read_bytes()).hexdigest() == expected
    assert summary["candidate"] == manifest["candidate_assembly_sha256"] == package["candidate_assembly_sha256"]
    assert manifest["plan_sha256"] == package["plan_sha256"]
    assert [row["case"] for row in summary["observations"]] == manifest["cases"] == ["WrongHome", "WrongNode"]
    assert summary["machine"] == manifest["isolated_machine"] == "CHATGPT"
    assert summary["native"] and summary["processExited"] and summary["testExit"] == 0
    assert summary["cleanupVerified"] and summary["httpObservationsCaptured"] and summary["remainingRouteContractsVerified"]
    assert summary["workspaceRegistrations"] == summary["runnerRegistrations"] == 2
    assert summary["runnerLaunches"] == 0 and summary["formalQ7"] is False

    previous_manifest_bytes = (previous / "package-manifest.json").read_bytes()
    assert sha256(previous_manifest_bytes).hexdigest() == "57c0ef1a16bccb89449550e69d2c68208c5315c2e46133acf72d807bf1188fab"
    previous_manifest = json.loads(previous_manifest_bytes)
    original_successes = {
        "OwnerControl": "de7fa6beea34aa15d385420af4d858d71c959dac9a9217734a0fc99a869ee16d",
        "WrongAccount": "eebdb7662da338f5e57f51e189ba0533f11aac51891765463d119ff72002ee26",
    }
    owner_statuses = {
        "snapshot": 202, "snapshot-restore": 202, "workspace-acl-repair": 202,
        "package-download-ticket": 200, "package-preview": 404, "run-cancel-ordinary": 200,
        "project-create": 400, "workflow-intent": 200, "chat-send": 200, "skill-action": 200,
    }
    for case, trx_digest in original_successes.items():
        _s26_validate_native_route_case(previous, previous_manifest, case, trx_digest, owner_statuses)
    for row in summary["observations"]:
        readback = _s26_validate_native_route_case(current, manifest, row["case"], row["trxSha256"], owner_statuses)
        assert not row["incompatible"] and row["responses"] == readback["responses"]
        assert readback["coverageSha256"] == row["coverageSha256"]
    return set(owner_statuses)


def _s26_validate_native_route_case(directory, manifest, case, trx_digest, owner_statuses):
    namespace = {"trx": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
    prefix = "S206_S26_NATIVE_RETAINED_ROUTES_HTTP:"
    case_dir = directory / "results" / case
    trx = (case_dir / "scope.trx").read_bytes()
    assert sha256(trx).hexdigest() == trx_digest
    report = ET.fromstring(trx)
    deployment, = report.findall(".//trx:Deployment", namespace)
    attachment, = (
        item.get("href") for item in report.findall(".//trx:Collector//trx:A", namespace)
        if item.get("href", "").endswith("coverage.cobertura.xml")
    )
    coverage_path = case_dir.joinpath(deployment.get("runDeploymentRoot"), "In", *PureWindowsPath(attachment).parts)
    assert coverage_path.resolve().is_relative_to(case_dir.resolve())
    coverage = coverage_path.read_bytes()
    assert ET.fromstring(coverage).tag == "coverage"
    unit, = report.findall("./trx:Results/trx:UnitTestResult", namespace)
    assert unit.get("outcome") == "Passed" and unit.get("testName") == f"{manifest['exact_test']}.{case}"
    stdout = unit.findtext("./trx:Output/trx:StdOut", namespaces=namespace)
    payload, = (line.strip()[len(prefix):] for line in stdout.splitlines() if line.strip().startswith(prefix))
    observed = json.loads(payload)
    assert observed["scenario"] == case and observed["host"] == "CHATGPT"
    assert observed["candidate"] == manifest["candidate_assembly_sha256"]
    assert observed["protectedNoteUnchanged"] and observed["cancellationResultVerified"]
    assert observed["registrationCleanupReturned"] and observed["networkCalls"] == 0
    assert observed["ownerOrdinaryEffectsVerified"] == (case == "OwnerControl")
    assert observed["denialSideEffectsAbsent"] == (case != "OwnerControl")
    assert observed["responses"].keys() == owner_statuses.keys()
    for route, expected in owner_statuses.items():
        allowed = case == "OwnerControl" or (case == "WrongAccount" and route == "project-create")
        response = observed["responses"][route]
        assert response["status"] == (expected if allowed else 404) and response["noStore"]
        if not allowed:
            assert response["responseCode"] in {"project_not_found", "run_not_found"}
        elif route == "project-create":
            assert response["responseCode"] == "game_name_required"
        elif route == "package-preview":
            assert response["responseCode"] == "package_not_found"
    return {"responses": observed["responses"], "coverageSha256": sha256(coverage).hexdigest()}


@pytest.mark.cer_assertion(
    "S206_EACH_ROUTE_FAMILY_DEMANDS_ROLE_AND_PHYSICAL_OWNER_BOUNDARY",
    "S206_EACH_ROUTE_FAMILY_DEMANDS_ROLE_AND_PHYSICAL_OWNER_DECISION",
)
def test_each_route_family_demands_role_and_physical_owner(tmp_path):
    """Use original HTTP results and distinguish missing route coverage from a failed guard."""
    failure = "S206_EACH_ROUTE_FAMILY_DEMANDS_ROLE_AND_PHYSICAL_OWNER"
    test_s26_native_owner_http_originals_preserve_observed_controls()
    test_s26_denial_originals_record_workflow_transport_failure()
    test_s26_workflow_native_repair_preserves_owner_and_denial()
    evidence, = _s26_archived_managed_rows(
        "s26-workflow-transport-green.trx",
        "c5190af23d9a68efbefa1a1852125eb09a6e6c638b33d180fa221d5f16a5d592",
        "S206_S26_ENTRY_HTTP_ROLES:",
    )
    name, entry = evidence
    expected_entry = {
        "browser-root": "forbidden",
        "browser-ui": "forbidden",
        "browser-ui-v2": "forbidden",
        "browser-project": "forbidden",
        **dict.fromkeys((
            "project-create", "project-read", "chat-send", "workflow-read", "workflow-intent",
            "skill-action", "run-read", "run-cancel-ordinary", "snapshot", "snapshot-restore",
            "workspace-acl-repair", "package-list", "package-create", "package-restore",
            "package-preview", "package-download-ticket", "asset-preview-ticket",
        ), "role_disabled"),
    }
    _s26_check_observation(
        name == "S26RoutingAndAdministrationDoNotGrantProduction"
        and entry["session"] == entry["allowedAdmin"] == 200
        and entry["ordinaryAdminDenied"] == 403
        and all(entry["observed"].get(route) == decision for route, decision in expected_entry.items())
        and all(entry[key] for key in ("retainedRunUnchanged", "projectsUnchanged", "runsUnchanged")),
        failure, "Observed entry-only HTTP admission or central routing control differs.",
    )

    old_root = ROOT / "logs/s26/native-denial-http/originals"
    old = json.loads((old_root / "result.json").read_bytes())
    fixed_root = ROOT / "logs/s26/native-workflow-repair/originals"
    fixed = json.loads((fixed_root / "result.json").read_bytes())
    owner_root = ROOT / "logs/s26/native-owner-http/originals"
    owner, = json.loads((owner_root / "result.json").read_bytes())["observations"]
    allowed = set(owner["ownerReadback"]["responses"])
    owners_by_route = {
        name for name in allowed
        if all(row["responses"].get(name, {}).get("status") == 404 for row in old["observations"])
    }
    fixed_modes = {case["case"]: case["responses"]["workflow"]["status"] for case in fixed["observations"]}
    if fixed_modes == {"OwnerControl": 200, "WrongHome": 404, "WrongNode": 404}:
        owners_by_route.add("workflow")
    _s26_check_project_creation(tmp_path, "S206_ROUTE_ERROR_COMPATIBILITY_BREAK")
    owners_by_route.update(_s26_remaining_routes())
    required_families = {
        "browser/project reads": {"project-runs"},
        "creation/import HTTP": {"project-create"},
        "workflow/chat/skill writes": {"workflow-intent", "chat-send", "skill-action"},
        "artifact/run reads": {"run"},
        "package/ticket/preview HTTP": {"packages", "package-download-ticket", "package-preview"},
        "durable snapshot/restore/ACL HTTP": {"snapshot", "snapshot-restore", "workspace-acl-repair"},
        "ordinary cancellation HTTP": {"run-cancel-ordinary"},
    }
    missing = {family: sorted(routes - owners_by_route)
               for family, routes in required_families.items() if not routes <= owners_by_route}
    if missing:
        raise RuntimeError(f"S26 missing normal-owner and independent mismatch HTTP evidence: {missing}")


@pytest.mark.cer_assertion(
    "S206_WORKFLOW_SERVICES_CHECK_ACTIVE_OWNER_BEFORE_WORK_BOUNDARY",
    "S206_WORKFLOW_SERVICES_CHECK_ACTIVE_OWNER_BEFORE_WORK_DECISION",
)
def test_workflow_services_check_active_owner_before_work(tmp_path):
    """Verify the archived .NET guard outcomes before requesting complete service proof."""
    failure = "S206_WORKFLOW_SERVICES_CHECK_ACTIVE_OWNER_BEFORE_WORK"
    green = (
        "s26-workflow-transport-green.trx",
        "c5190af23d9a68efbefa1a1852125eb09a6e6c638b33d180fa221d5f16a5d592",
    )
    home = (
        "s26-current-home-services.trx",
        "c226ee5c7add7286a4e412d99105f6e4bb8fb62b842c82ca21d28c7ef472682b",
    )
    adjacent = (
        "s26-adjacent-boundaries.trx",
        "e6cb5b25c2f3a5aa4ce0e97a3443bd18f5145d038fe2c3476afc0a5b5aa57cae",
    )
    entry, = _s26_archived_managed_rows(*adjacent, "S206_S24_WORKFLOW_AND_CONTENT_ROLES:")
    control, = _s26_archived_managed_rows(*green, "S206_S26_CURRENT_OWNER_CONSUMER_CONTROLS:")
    observations = [
        ("production_role_disabled", entry[1]),
        *(("node_binding_unavailable" if "PhysicalNode" in name else "project_ownership_mismatch", row)
          for name, row in _s26_archived_managed_rows(*green, "S206_S26_WORKFLOW_OWNER_ADMISSION:")),
        *(("current_node_authority_required", row)
          for _, row in _s26_archived_managed_rows(*home, "S206_S26_WORKFLOW_OWNER_ADMISSION:")),
    ]
    modes = {"production_role_disabled", "node_binding_unavailable",
             "project_ownership_mismatch", "current_node_authority_required"}
    boundary_names = {
        "workflow-run", "workflow-queue", "workflow-gdd", "workflow-repair", "workflow-validate",
        "workflow-validate-skeleton", "workflow-progress", "quick-fix", "ui-optimization",
        "iteration-goal", "feedback-iteration", "gdd-create", "gdd-read", "gdd-outline-read",
        "gdd-outline-export", "question-form", "skill-action", "chat", "route-artifacts",
    }
    if len(observations) != len(modes) or {mode for mode, _ in observations} != modes:
        raise RuntimeError("S26 direct workflow evidence does not include every fixture authority mode.")
    for mode, row in observations:
        _s26_check_observation(
            row["decisions"] == dict.fromkeys(boundary_names, mode)
            and row["ownedRouteReadControl"] and row["fixtureDatabaseUnchanged"]
            and all(row[key] == 0 for key in ("seederCalls", "runnerCalls", "modelCalls", "networkCalls")),
            failure, f"Observed workflow effects or authority result differ under {mode}.",
        )
    expectations = {"entry-only": "production_role_disabled", "other-node": "node_binding_unavailable",
                    "other-account": "project_ownership_mismatch", "other-home": "current_node_authority_required"}
    consumers = dict((row["scenario"], row)
                     for _, row in _s26_archived_managed_rows(*home, "S206_S26_COMMAND_AND_READBACK_ADMISSION:"))
    if consumers.keys() != expectations.keys():
        raise RuntimeError("S26 direct consumer evidence does not include every fixture authority mode.")
    for scenario, expected in expectations.items():
        row = consumers[scenario]
        _s26_check_observation(
            row["decisions"] == dict.fromkeys(
                ("prototype-tdd", "prototype-scene", "chapter2-bootstrap", "artifact-readback", "package-list", "preview-queue"),
                expected,
            ) and row["fixtureDatabaseUnchanged"] and row["fixtureWorkspaceUnchanged"]
            and row["seederCalls"] == row["runnerCalls"] == 0,
            failure, f"Observed command/readback effects or authority result differ under {scenario}.",
        )
    _, observed = control
    _s26_check_observation(
        observed["decisions"] == dict.fromkeys(("prototype-tdd", "prototype-scene", "chapter2-bootstrap"), "succeeded")
        and all(observed[key] for key in ("readbackOwned", "packageListOwned", "previewValidated", "runnerLockReleased"))
        and observed["processSubstituteCalls"] == observed["seederCalls"] == 3,
        failure, "Existing authorized command and readback controls differ.",
    )

    _, creation = next(_s26_archived_managed_rows(*adjacent, "S206_S3_CREATION_ADMISSION:"))
    _, queue = next(_s26_archived_managed_rows(*adjacent, "S206_S11_QUEUE_OWNER_MATRIX:"))
    _, durable = next(_s26_archived_managed_rows(*adjacent, "S206_S24_DURABLE_RUNNER_ROLES:"))
    creation_modes = {row["mode"]: row for row in creation["decisions"]}
    _s26_check_observation(
        creation["ownedProject"] and creation["matchedPhysicalOwner"]
        and creation["imported"] == "succeeded" and creation["codexCalls"] == 1
        and creation["retainedAfterHttp"]
        and creation["createRoleDenial"] == creation["importRoleDenial"] == "role_disabled"
        and creation_modes.keys() == {"role", "home", "node"}
        and all(row["effectsUnchanged"] and row["capacityStillAvailable"] for row in creation_modes.values())
        and not _s11_queue_gate_problems(queue)
        and durable["dispatch"] == 403 and durable["ownedSnapshotControl"]
        and durable["fixturePathsAndBytesUnchanged"] and durable["readbackCalls"] == 0,
        failure, "Observed creation, queue or durable service control is inconsistent.",
    )

    _, prerequisites = next(_s26_archived_managed_rows(
        "s26-ordinary-workflow-controls-v5.trx",
        "d6e8df80357e7fd2fb679ce4792d2a6c0e3aed008fa7ef1647eb91d94259be11",
        "S206_S26_ORDINARY_WORKFLOW_CONTROLS:",
    ))
    expected_prerequisites = {
        "workflow-run": "missing_required_fields",
        "workflow-queue": "missing_required_fields",
        "workflow-gdd": "gdd_not_found",
        "workflow-repair": "prototype_repair_not_available",
        "workflow-validate": "prototype_validation_not_available",
        "workflow-validate-skeleton": "prototype_validation_not_available",
        "workflow-progress": "idle",
        "quick-fix": "prototype_not_ready",
        "ui-optimization": "project_busy",
        "feedback-iteration": "prototype_not_ready",
    }
    _s26_check_observation(
        prerequisites["controls"] == expected_prerequisites
        and prerequisites["seederCalls"] == 1
        and all(prerequisites[key] == 0 for key in ("runnerCalls", "modelCalls", "networkCalls")),
        failure, "Ordinary owner prerequisite controls or the observed effects differ.",
    )

    _, gdd = next(_s26_archived_managed_rows(
        "vdd-iteration-goal/owner-gdd-controls.trx",
        "da0b4ed24f645966b37201b0a82d22f27ae2df34cebe8ae0622039710e11f29d",
        "S206_S26_ORDINARY_GDD_CONTROLS:",
    ))
    _s26_check_observation(
        gdd["projectMatched"] and gdd["outlineTitle"] == "Ordinary Project Outline"
        and gdd["markdownPath"] == "docs/gdd/GDD.md" and gdd["creation"] == "project_busy"
        and all(gdd[key] == 0 for key in ("seederCalls", "runnerCalls", "modelCalls", "networkCalls")),
        failure, "Ordinary owner GDD controls or the observed effects differ.",
    )

    _, content = next(_s26_archived_managed_rows(
        "vdd-iteration-goal/owner-offline-content-controls.trx",
        "2510842b7470b87904ffd48c7abd6a7d61c4adcf0edbb6af43a615a8c5e9ed1d",
        "S206_S26_ORDINARY_OFFLINE_CONTENT_CONTROLS:",
    ))
    _s26_check_observation(
        content["chat"] == content["skillAction"] == "succeeded"
        and content["questionForm"] == "ready" and content["formSource"] == "fallback"
        and content["formProjectMatched"]
        and content["purposes"] == ["project-chat", "skill-action", "gdd-question-form"]
        and content["seederCalls"] == 2 and content["modelSubstituteCalls"] == 3
        and content["runnerCalls"] == content["networkCalls"] == 0,
        failure, "Ordinary owner content controls or the observed effects differ.",
    )

    _s26_check_ordinary_iteration_goal(tmp_path, "S206_SERVICE_ALLOWED_CONTROL_INCOMPATIBLE")
    permitted_workflow_controls = set(expected_prerequisites) | {
        "gdd-create", "gdd-outline-read", "gdd-outline-export", "chat", "skill-action", "question-form", "iteration-goal",
    }
    if all(row["ownedRouteReadControl"] for _, row in observations):
        permitted_workflow_controls.add("route-artifacts")
    if all(row["fixtureDatabaseUnchanged"] for mode, row in observations if mode != "production_role_disabled"):
        # The matching non-entry .NET cases read an owned GDD before the guard perturbation.
        permitted_workflow_controls.add("gdd-read")
    missing = boundary_names - permitted_workflow_controls
    if missing:
        raise RuntimeError("S26 missing permitted service controls at effect boundaries: " + ", ".join(sorted(missing)))
