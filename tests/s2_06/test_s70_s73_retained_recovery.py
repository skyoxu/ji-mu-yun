"""ADR-0061 AD19/20: retained current preview and restore evidence, evaluated against the original assertions."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree

import pytest


ROOT = Path.cwd()
CANDIDATE = "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"
MANIFEST = {"path": "logs/s206-unified-recovery-01/s70-s73-current-binding/retained-witnesses.v2.json", "sha256": "50e76f351ad68a290a0a397d062706658711bab12da2423f2653994b6b659ad3"}


def checked(reference):
    path = (ROOT / reference["path"]).resolve(strict=True)
    assert path.is_relative_to(ROOT)
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == reference["sha256"], path
    return raw


def read_observations(evidence, names):
    assert evidence["candidate"] == CANDIDATE
    observations = {}
    for name in names:
        row = evidence["witnesses"][name]
        assert row["product"]["sha256"] == CANDIDATE
        for key in ("source", "product", "test"):
            checked(row[key])
        if "host" in row:
            trace = checked(row["host"]).decode("utf-8", errors="replace").replace(chr(92), "/").casefold()
            binary_path = Path(row["original_storage"])
            assert binary_path == Path("C:/s206next") / (ROOT / row["test"]["path"]).resolve().relative_to(ROOT)
            assert binary_path.read_bytes() == checked(row["test"])
            assert binary_path.with_name("PhaseA.Platform.dll").read_bytes() == checked(row["product"])
            for binary in (binary_path, binary_path.with_name("PhaseA.Platform.dll")):
                assert f"adding tpa entry: {binary.as_posix().casefold()}," in trace, name
            assert checked(row["exit"]).decode("utf-8-sig").strip() == "0"
        else:
            q7 = json.loads(checked(row["q7"]))
            terminal = json.loads(checked(row["terminal"]))
            assert (q7["slice_id"], q7["status"]) == (row["prior_slice"], "pass")
            assert terminal["predicate_result"] is True and terminal["verification_outcome"] == "pass"
        report = ElementTree.fromstring(checked(row["trace"]))
        definitions = {entry.get("id"): entry for entry in report.findall(".//{*}UnitTest")}
        selected = []
        for result in report.findall(".//{*}UnitTestResult"):
            definition = definitions[result.get("testId")]
            method = definition.find("{*}TestMethod")
            actual = method.get("className").split(",")[0] + "." + method.get("name")
            if actual == row["method"]:
                selected.append((result, definition))
        (result, definition), = selected
        assert Path(definition.get("storage")) == Path(row["original_storage"]), name
        assert (result.get("outcome"), result.get("computerName")) == ("Passed", row["host_name"]), name
        marker = row["marker"]
        (observations[name],) = (
            json.loads(line.strip()[len(marker):])
            for item in result.findall(".//{*}StdOut")
            for line in (item.text or "").splitlines()
            if line.strip().startswith(marker)
        )
    return observations


@pytest.mark.cer_assertion(
    "S206_DRAFT_PACKAGE_AND_PREVIEW_DECISIONS_USE_CURRENT_ROLES_OUTCOME",
    "S206_DRAFT_PACKAGE_AND_PREVIEW_DECISIONS_USE_CURRENT_ROLES_PRESERVED",
)
def test_package_and_preview_decisions_use_current_roles():
    evidence = json.loads(checked(MANIFEST))
    observations = read_observations(evidence, ('ticket-role', 'owned-tickets', 'package-catalog', 'published-content', 'package-create-and-restore', 'preview-role', 'preview-home-dispatch', 'preview-home-publication', 'entry-http'))

    # The positive controls consume the real ticket scopes and bytes, then the
    # same ordinary resources are refused under the independently ineligible roles.
    tickets = observations["owned-tickets"]
    assert tickets["PositiveReads"] == tickets["DeniedRoleOrNodeContexts"] == 2
    role = observations["ticket-role"]
    assert role == {k: True for k in (
        "ownedAssetScope", "ownedPackageScope", "entryAssetIssueDenied", "entryPackageIssueDenied",
        "entryAssetReadDenied", "entryPackageReadDenied", "readScopeReleased", "databaseUnchanged",
    )}
    catalog = observations["package-catalog"]
    assert catalog["SizeBytes"] > 0 and catalog["PreviewStatus"] == "queued"
    assert catalog["OwnerDenial"] == "project_ownership_mismatch"
    assert catalog["NodeDenial"] == "node_binding_unavailable" and catalog["RoleDenial"] == "production_role_disabled"
    content = observations["published-content"]
    assert content["candidate"] == evidence["candidate"]
    assert content["defaultMatchesIndex"] and content["publishedBeforeRead"] and content["contentUnchanged"]
    assert min(content["packageBytesRead"], content["htmlBytesRead"], content["scriptBytesRead"]) > 0
    assert content["Calls"] == 1
    for name, response, count in (
        ("otherOwner", "project_ownership_mismatch", 5),
        ("entryRole", "production_role_disabled", 4),
        ("physicalNode", "node_binding_unavailable", 4),
        ("closed", "production_admission_closed", 5),
    ):
        assert content[name] == [response] * count
    package = observations["package-create-and-restore"]
    assert package["candidate"] == evidence["candidate"] and package["admitted"] and package["publishedGeneration"]
    assert package["Status"] == "succeeded" and package["processCalls"] == package["OwnedLocks"] == 0

    preview = {row["mode"]: row for row in observations["preview-role"]}
    allowed = preview["current-production"]
    assert allowed["admission"] == "queued" and allowed["Calls"] == allowed["published"] == 1
    blocked = preview["closed-before-dispatch"]
    assert not blocked["started"] and blocked["Calls"] == blocked["published"] == 0
    stale = observations["preview-home-dispatch"]
    assert stale["admitted"] and not stale["started"] and stale["denial"] == "current_node_authority_required"
    assert stale["exportCalls"] == stale["artifacts"] == 0
    delayed = [preview["closed-before-publication"], *observations["preview-home-publication"]]
    assert {row["denial"] for row in delayed} == {
        "production_admission_closed", "current_node_authority_required", "current_account_required",
    }
    for row in delayed:
        assert row["Calls"] == 1 and row["ReachedPublicationBoundary"]
        assert row["published"] == row["after"] == row["staging"] == 0

    # Existing normal API requests and the detached Program caller use these
    # same product consumers. Keep their distinct response paths in the check.
    http = observations["entry-http"]
    assert http["session"] == http["allowedAdmin"] == 200
    for route in ("package-list", "package-create", "package-preview", "package-download-ticket", "asset-preview-ticket"):
        assert http["observed"][route] == "role_disabled"
    assert http["retainedRunUnchanged"] and http["projectsUnchanged"] and http["runsUnchanged"]
    previous = (Path("C:/s206next") / "PhaseA.Platform/Program.cs").read_bytes()
    assert sha256(previous).hexdigest() == evidence["program"]["sha256"]
    program = checked({"path": evidence["program"]["path"], "sha256": "3d87fc466e5142b0ba297b5d3583ae894943eed19309571873f8e29555b69273"}).decode("utf-8-sig")
    launch = program.split('app.MapPost("/api/projects/{projectId}/packages/{fileName}/web-preview"', 1)[1]
    launch = launch.split('app.MapGet("/api/system/godot3-web-preview-health"', 1)[0]
    assert launch == previous.decode("utf-8-sig").split(
        'app.MapPost("/api/projects/{projectId}/packages/{fileName}/web-preview"', 1
    )[1].split('app.MapGet("/api/system/godot3-web-preview-health"', 1)[0]
    parts = ("CurrentAccountId(context)", "previews.QueuePreviewAsync(", "SchedulerOwnedWork.Run(",
             "previews.GenerateQueuedPreviewAsync(", "Results.Accepted(")
    offsets = [launch.index(part) for part in parts]
    assert offsets == sorted(offsets)
    assert "Status404NotFound" in launch and "Status423Locked" in launch and "Status429TooManyRequests" in launch
    for route, reader in (("asset-preview", "assets.ReadPreviewAsync("),
                          ("packages/{fileName}", "packages.ReadPackageAsync(")):
        handler = program.split(f'app.MapGet("/projects/{{projectId}}/{route}"', 1)[1].split("\n});", 1)[0]
        stages = ("tickets.IsValid(", "Results.Unauthorized(", "tickets.BeginRead(", reader, "Results.File(")
        offsets = [handler.index(stage) for stage in stages]
        assert offsets == sorted(offsets)
    assert program.count("ApplyWebPreviewCachePolicy(context, result);") >= 2


@pytest.fixture(scope="module")
def s73_current_consumer_observations():
    evidence = json.loads(checked(MANIFEST))
    names = ("preview-role", "preview-home-dispatch", "preview-home-publication",
             "package-create-and-restore", "package-role-before-dispatch", "package-home-before-dispatch",
             "package-role-before-publication", "package-home-before-publication")
    observed = read_observations(evidence, names)
    observed["package-current"] = observed.pop("package-create-and-restore")
    for row in observed.values():
        if isinstance(row, dict) and "candidate" in row:
            assert row["candidate"] == CANDIDATE
    return observed


@pytest.mark.cer_assertion(
    "S206_PREVIEW_AND_PACKAGE_WORK_REEVALUATE_CURRENT_SCOPE_AT_DISPATCH_BOUNDARY",
    "S206_PREVIEW_AND_PACKAGE_WORK_REEVALUATE_CURRENT_SCOPE_AT_DISPATCH_DECISION",
)
def test_preview_and_package_work_reevaluate_current_scope_at_dispatch(s73_current_consumer_observations):
    data = s73_current_consumer_observations
    role = {row["mode"]: row for row in data["preview-role"]}
    preview = role["current-production"]
    restore = data["package-current"]
    assert preview["admission"] == "queued" and preview["started"] and preview["Calls"] == 1
    assert preview["result"] == "succeeded" and preview["published"] == 1
    assert restore["admitted"] and restore["reachedDispatch"] and restore["publishedGeneration"]
    assert restore["Status"] == "succeeded" and restore["OwnedLocks"] == restore["processCalls"] == 0
    stop = role["closed-before-dispatch"]
    assert stop["admission"] == "queued" and not stop["started"]
    assert stop["denial"] == "production_admission_closed" and stop["Calls"] == stop["after"] == stop["published"] == 0
    stale = data["preview-home-dispatch"]
    assert stale["admitted"] and not stale["started"] and not stale["staged"]
    assert stale["denial"] == "current_node_authority_required" and stale["exportCalls"] == stale["artifacts"] == 0
    for mode in ("role-before-dispatch", "home-before-dispatch"):
        row = data[f"package-{mode}"]
        assert row["mode"] == mode and row["waitedBeforeDispatch"] and row["admitted"]
        assert not row["reachedDispatch"] and not row["stagedBeforePublication"] and not row["publishedGeneration"]
        assert row["Status"] == "failed" and row["OwnedLocks"] == row["processCalls"] == 0


@pytest.mark.cer_assertion(
    "S206_DETACHED_PREVIEW_AND_RESTORE_RECHECK_AUTHORITY_AT_PUBLICATION_BOUNDARY",
    "S206_DETACHED_PREVIEW_AND_RESTORE_RECHECK_AUTHORITY_AT_PUBLICATION_DECISION",
)
def test_detached_preview_and_restore_recheck_authority_at_publication(s73_current_consumer_observations):
    data = s73_current_consumer_observations
    preview_roles = {row["mode"]: row for row in data["preview-role"]}
    preview_control = preview_roles["current-production"]
    package_control = data["package-current"]
    assert preview_control["ReachedPublicationBoundary"] and preview_control["published"] == 1
    assert package_control["reachedDispatch"] and package_control["publishedGeneration"] and package_control["Status"] == "succeeded"
    failures = {"closed-before-publication": "production_admission_closed",
                "current-home-mismatch-after-export": "current_node_authority_required",
                "owner-disabled-after-export": "current_account_required"}
    cases = [preview_roles["closed-before-publication"], *data["preview-home-publication"]]
    assert {row["mode"] for row in cases} == set(failures)
    for row in cases:
        assert row["admission"] == "queued" and row["started"] and row["ReachedPublicationBoundary"] and row["Calls"] == 1
        assert row["denial"] == failures[row["mode"]] and row["published"] == row["after"] == row["staging"] == 0
    for mode in ("role-before-publication", "home-before-publication"):
        row = data[f"package-{mode}"]
        assert row["mode"] == mode and row["admitted"] and row["reachedDispatch"] and row["stagedBeforePublication"]
        assert not row["publishedGeneration"] and row["Status"] == "failed" and row["OwnedLocks"] == row["processCalls"] == 0
