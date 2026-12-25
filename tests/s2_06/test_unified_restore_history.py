"""Bind the private restore lifecycle and its consumer inventory."""
import pytest
from pathlib import Path
from test_node_role_closure_cer import (
    s24_current_role_boundaries, local_runner_fence_observation, _s24_actual_family_results, _s24_role_expect,
)

ROOT = Path(__file__).resolve().parents[2]

@pytest.mark.cer_assertion('S206_DRAFT_RESTORE_ATTEMPT_REMAINS_APPEND_ONLY_UNTIL_VERIFIED_PUBLICATION_OUTCOME', 'S206_DRAFT_RESTORE_ATTEMPT_REMAINS_APPEND_ONLY_UNTIL_VERIFIED_PUBLICATION_PRESERVED')

def test_restore_attempt_remains_append_only_until_verified_publication():
    from hashlib import sha256
    import json

    root = Path(__file__).resolve().parents[2]
    index = root / "logs/s206-q8-gap-audit-01/s41-current/current-evidence.json"
    assert sha256(index.read_bytes()).hexdigest() == "d22d6e616e2a6d2450fe92cf14f18499b3e92ab1c143182f151efc0399a14394"
    evidence = json.loads(index.read_bytes())
    assert sha256((root / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll").read_bytes()).hexdigest() == evidence["candidate"]
    data = (root / evidence["path"]).read_bytes()
    assert sha256(data).hexdigest() == evidence["sha256"]
    for name, expected in evidence["sourceOwners"].items():
        assert sha256((root / name).read_bytes()).hexdigest() == expected, name
    text = data.decode("utf-8-sig").strip()
    assert text.startswith("S206_S41_RESTORE_LIFECYCLE:")
    row = json.loads(text.split(":", 1)[1])
    assert row["candidate"] == evidence["candidate"]
    assert row["failed"] == "failed" and row["succeeded"] == "succeeded"
    assert row["failedPointerUnchanged"] and row["priorAttemptPreserved"] and row["failedQuarantined"]
    assert row["noFailedPublication"] and row["verifiedActivation"] and row["fixtureDrainVerified"]
    assert row["failedAttempt"] != row["successfulAttempt"]
    assert row["failedHistory"] == ["1|request|staging", "2|quarantine|quarantined"]
    assert row["publishedHistory"] == ["1|request|staging", "2|publish|published"]
    assert row["verifiedCheckpoints"] == ["staging-written", "post-verification", "history-appended"]
    assert row["hostStarts"] == row["runnerStarts"] == 0

@pytest.mark.cer_assertion(
    "S206_ROLE_CONSUMER_COVERAGE_REQUIRES_EVERY_DISCOVERED_FAMILY_BOUNDARY",
    "S206_ROLE_CONSUMER_COVERAGE_REQUIRES_EVERY_DISCOVERED_FAMILY_DECISION",
)
def test_role_consumer_coverage_requires_every_discovered_family(
    s24_current_role_boundaries, local_runner_fence_observation,
):
    """ADR-0061 AD19/20: verify the bounded role inventory and inherited controls."""
    from test_unified_restore_history import (
        test_restore_attempt_remains_append_only_until_verified_publication as check_generation,
    )

    failure = "S206_ROLE_CONSUMER_COVERAGE_REQUIRES_EVERY_DISCOVERED_FAMILY"
    rows = s24_current_role_boundaries
    scope = (
        ("Program.cs", "entry-identity-and-administration"),
        ("HTTP route", "browser-and-project-routes"),
        ("ProjectCreationService", "project-creation"),
        ("ProjectInitializationService", "initialization-maintenance-and-recovery"),
        ("ProjectCreationRunnerQueue", "queue-overloads-and-shutdown"),
        ("PrototypeWorkflowService", "workflow-chat-gdd-and-skills"),
        ("ArtifactReadbackService", "artifact-and-route-readback"),
        ("ProjectPackageService", "package-tickets-and-detached-preview"),
        ("HandleDurableWorkspaceOperationAsync", "durable-publication-and-restore"),
        ("HostedProcessRunner", "runner-entry-and-owned-admission"),
        ("RunCancellationService", "cancellation-and-verified-cleanup"),
    )
    requirements = (ROOT / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    table = requirements.split("## Existing consumer families\n", 1)[1].split("## Role operation matrix", 1)[0]
    owners = [line.split("|")[1] for line in table.splitlines() if line.startswith("| `")]
    observed = _s24_actual_family_results(rows)
    scope_matches = (
        len(owners) == len(scope)
        and all(owner in line for line, (owner, _) in zip(owners, scope))
        and observed.keys() == {family for _, family in scope}
    )
    _s24_role_expect(scope_matches and all(observed.values()), failure)

    program = (ROOT / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    representative_routes = (
        ("browser-root", "Get", "/", "forbidden"),
        ("browser-ui", "Get", "/ui", "forbidden"),
        ("browser-ui-v2", "Get", "/ui-v2", "forbidden"),
        ("browser-project", "Get", "/projects/{projectId}", "forbidden"),
        ("chat-send", "Post", "/api/projects/{projectId}/chat", "role_disabled"),
        ("workflow-intent", "Post", "/api/projects/{projectId}/workflow-route/intent", "role_disabled"),
        ("snapshot-restore", "Post", "/api/projects/{projectId}/restores", "role_disabled"),
        ("run-read", "Get", "/api/runs/{runId}", "role_disabled"),
        ("run-cancel-ordinary", "Post", "/api/runs/{runId}/cancel", "role_disabled"),
    )
    _s24_role_expect(
        all(
            f'app.Map{method}("{path}",' in program and rows["http"]["observed"].get(name) == denial
            for name, method, path, denial in representative_routes
        ),
        failure,
    )
    lease = local_runner_fence_observation
    before, current = lease["firstLease"], lease["secondLease"]
    _s24_role_expect(
        lease["firstAcquired"] and lease["blockedByExistingOwner"] and lease["released"]
        and lease["secondAcquired"] and lease["stoppingDenied"] and lease["stillHeld"]
        and before is not None and current is not None
        and 0 < before["Fence"] < current["Fence"]
        and lease["persistedLease"] == current,
        failure,
    )
    try:
        check_generation()
    except AssertionError:
        print("FAILURE_ID:" + failure)
        raise

