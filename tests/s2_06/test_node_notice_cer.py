from pathlib import Path

import pytest

from test_node_role_closure_cer import s36_policy


@pytest.mark.cer_assertion(
    "S206_NOTICE_ACCEPTANCE_READBACK_PRESERVES_LATER_PRODUCT_PROOF_BOUNDARIES_BOUNDARY",
    "S206_NOTICE_ACCEPTANCE_READBACK_PRESERVES_LATER_PRODUCT_PROOF_BOUNDARIES_DECISION",
)
def test_notice_acceptance_readback_preserves_later_product_proof_boundaries():
    """ADR-0061 AD25: a local notice witness stays within its actual owner and scope."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s84-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeNoticeTests.OrdinaryLocalNoticeScopeObservations"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    row = read_observations(completed, results, method, "S206_S84_LOCAL_NOTICE:")
    before, after = row["before"], row["after"]
    observed = (row["published"] and row["marked"] and before and after
                and before["NoticeId"] == after["NoticeId"] == "s84-local"
                and before["Revision"] == after["Revision"] == 1
                and before["Body"] == after["Body"] == "Ordinary local notice"
                and not before["Read"] and after["Read"] and row["listed"] == [after]
                and row["publisher"].endswith(".CentralNoticePublisher") and row["reader"].endswith(".NodeNoticeReader"))
    contract = (root / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    upstream = ("S2-04C owns full persisted publish/revise/withdraw, inbox/UI and periodic refresh",
                "S3-03 owns authenticated service increments, durable change records, atomic projection/cursor, retries/deduplication",
                "offline continuation, epoch/baseline/watermark/retention/UTC decisions and real cross-host evidence")
    preserve_scope = all(item in contract for item in upstream)
    if not (observed and preserve_scope):
        print("FAILURE_ID:S206_NOTICE_ACCEPTANCE_READBACK_PRESERVES_LATER_PRODUCT_PROOF_BOUNDARIES")
    assert observed and preserve_scope, row
    print({"observed_scope": "ordinary local publish/read", "later_owner_gates": ["S2-04C", "S3-03"]})


from test_node_configuration_cer import s28_native_readback, s28_scope_sources


@pytest.mark.cer_assertion("S206_LOCAL_CONTRACT_REPORT_DOES_NOT_CLAIM_REMOTE_OR_FULL_NOTIFICATION_BOUNDARY", "S206_LOCAL_CONTRACT_REPORT_DOES_NOT_CLAIM_REMOTE_OR_FULL_NOTIFICATION_DECISION")
def test_local_contract_report_does_not_claim_remote_or_full_notification():
    f = s28_scope_sources()
    observed = (s28_native_readback(f, "S84") and s28_native_readback(f, "S35") and "Do not claim these work because local contract tests pass" in f["spec"] and "Later S3-03 owns authenticated service increments" in f["spec"])
    if not observed:
        print("FAILURE_ID:S206_LOCAL_CONTRACT_REPORT_DOES_NOT_CLAIM_REMOTE_OR_FULL_NOTIFICATION")
    assert observed


@pytest.mark.cer_assertion("S206_PUBLICATION_AUTHORITY_AND_OFFLINE_LIMIT_REMAIN_PROTECTED_BOUNDARY", "S206_PUBLICATION_AUTHORITY_AND_OFFLINE_LIMIT_REMAIN_PROTECTED_DECISION")
def test_publication_authority_and_offline_limit_remain_protected():
    f = s28_scope_sources()
    observed = ("CentralNoticePublisher" in f["program"] and "CreateNoticeReader" in f["program"] and "DemandNoticeContext(publication:true)" in f["metadata"] and "offline continuation, epoch/baseline/watermark/retention/UTC decisions and real cross-host evidence" in f["spec"] and s28_native_readback(f, "S84"))
    if not observed:
        print("FAILURE_ID:S206_PUBLICATION_AUTHORITY_AND_OFFLINE_LIMIT_REMAIN_PROTECTED")
    assert observed


from test_node_persistence_cer import s45_current


@pytest.mark.cer_assertion('S206_NORMAL_NOTICE_SURFACE_READS_AND_UPDATES_ONLY_THE_CURRENT_ACCOUNT_KEY_BOUNDARY', 'S206_NORMAL_NOTICE_SURFACE_READS_AND_UPDATES_ONLY_THE_CURRENT_ACCOUNT_KEY_DECISION')
def test_normal_notice_surface_reads_and_updates_only_the_current_account_key(s45_current):
    scope = s45_current["notice"]["readState"]
    assert scope["owner"] != scope["peer"]
    assert scope["wrongHomeDenied"] == ["list", "detail", "count", "mark"]
    assert scope["before"] == scope["afterOther"] == [{
        "Account": scope["owner"], "Notice": "s45-notice", "Revision": 1, "Read": True,
    }]


@pytest.mark.cer_assertion('S206_LOCAL_NOTICE_UPDATE_IS_ATOMIC_WITH_PROJECTION_UNDER_INTERRUPTION_BOUNDARY', 'S206_LOCAL_NOTICE_UPDATE_IS_ATOMIC_WITH_PROJECTION_UNDER_INTERRUPTION_DECISION')
def test_local_notice_update_is_atomic_with_projection_under_interruption(s45_current):
    row = s45_current["notice"]
    assert row["interrupted"] and row["before"] == row["afterInterrupted"]
    assert row["reopened"]["Revision"] == 1 and row["reopened"]["Body"] == "First ordinary notice"
    assert row["afterRetry"]["factRevision"] == row["afterRetry"]["projectionRevision"] == 2
    assert row["latest"]["Revision"] == 2 and row["latest"]["Body"] == "Revised ordinary notice"


@pytest.mark.cer_assertion('S206_NOTICE_FACT_AND_PROJECTION_COMMIT_TOGETHER_CONTROL', 'S206_NOTICE_FACT_AND_PROJECTION_COMMIT_TOGETHER_RESULT')
def test_notice_fact_and_projection_commit_together(s45_current):
    row = s45_current["notice"]
    assert row["afterInterrupted"] == row["before"]
    assert row["afterRetry"] == {"factRevision": 2, "projectionRevision": 2,
                                 "factChange": "s45-change-2", "projectionChange": "s45-change-2"}


@pytest.mark.cer_assertion('S206_NOTICE_READ_KEYS_AND_ATOMIC_STATE_SURVIVE_INTERRUPTION_BOUNDARY', 'S206_NOTICE_READ_KEYS_AND_ATOMIC_STATE_SURVIVE_INTERRUPTION_DECISION')
def test_notice_read_keys_and_atomic_state_survive_interruption(s45_current):
    row = s45_current["notice"]
    states = row["readState"]
    assert states["before"] == states["afterInterrupted"]
    assert [(item["Account"], item["Notice"], item["Revision"]) for item in states["afterInterrupted"]] == [
        (states["owner"], "s45-notice", 1),
    ]
    assert row["reopened"]["Read"] is True and row["latest"]["Read"] is False
    assert row["afterInterrupted"] == row["before"]


@pytest.mark.cer_assertion('S206_NOTICE_UPDATES_KEEP_MONOTONIC_REVISION_AND_INDEPENDENT_READ_STATE_BOUNDARY', 'S206_NOTICE_UPDATES_KEEP_MONOTONIC_REVISION_AND_INDEPENDENT_READ_STATE_DECISION')
def test_notice_updates_keep_monotonic_revision_and_independent_read_state(s45_current):
    row = s45_current["notice"]
    assert row["reopened"]["Revision"] == 1 and row["reopened"]["Read"] is True
    assert row["latest"]["Revision"] == 2 and row["latest"]["Read"] is False
    assert [(item["name"], item["priorRevision"], item["revision"], item["Read"]) for item in row["changes"]] == [
        ("audience", 2, 3, False), ("validity", 3, 4, False),
    ]
    assert row["withdrawal"]["factChange"] == row["withdrawal"]["projectionChange"] == "s45-withdraw-5"


def s31_scoped_native_observation(name):
    """ADR-0061 AD16/25: read the candidate-bound isolated observation."""
    import hashlib
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((root / "logs/s206-unified-recovery-01/s31-current-observations/bound-evidence.v1.json").read_bytes())
    assert manifest["slice"] == "S31" and manifest["formal_q7"] is False
    ref = manifest["observations"][name]
    raw = (root / ref["path"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == ref["sha256"]
    recorded = [line for line in raw.decode("utf-8-sig").splitlines() if line.startswith(ref["prefix"])]
    assert len(recorded) == 1
    observation = json.loads(recorded[0][len(ref["prefix"]):])
    assert observation.get("candidate",observation.get("assemblySha256")) == manifest["candidate"]
    return observation


@pytest.mark.cer_assertion('S206_CENTRAL_NOTICE_FACTS_RETAIN_ALL_AUTHORIZED_FIELDS_BOUNDARY', 'S206_CENTRAL_NOTICE_FACTS_RETAIN_ALL_AUTHORIZED_FIELDS_DECISION')
def test_central_notice_facts_retain_all_authorized_fields():
    observed = s31_scoped_native_observation('notice')
    assert {row["audience"] for row in observed["rows"]} == {"all", "node", "account"}
    assert all(row["posted"] and row["retained"] for row in observed["rows"])
    assert observed["storeSeparateFromWorkspace"] and observed["centralNoticeWriters"] == ["PublishAsync"]


@pytest.mark.cer_assertion('S206_PROTECTED_NOTICE_PERSISTENCE_PRESERVES_EXACT_CENTRAL_FIELDS_BOUNDARY', 'S206_PROTECTED_NOTICE_PERSISTENCE_PRESERVES_EXACT_CENTRAL_FIELDS_DECISION')
def test_protected_notice_persistence_preserves_exact_central_fields():
    observed = s31_scoped_native_observation('notice')
    assert {row["audience"] for row in observed["rows"]} == {"all", "node", "account"}
    assert all(row["posted"] and row["retained"] for row in observed["rows"])
    assert observed["centralNoticeWriters"] == ["PublishAsync"]
    assert observed["readerNoticeWriters"] == observed["projectNoticeWriters"] == []


@pytest.mark.cer_assertion('S206_LOCAL_NOTICE_STORAGE_USES_PROTECTED_PLATFORM_OWNER_BOUNDARY', 'S206_LOCAL_NOTICE_STORAGE_USES_PROTECTED_PLATFORM_OWNER_DECISION')
def test_local_notice_storage_uses_protected_platform_owner():
    observed = s31_scoped_native_observation('notice')
    assert observed["storeSeparateFromWorkspace"]
    assert observed["centralNoticeWriters"] == ["PublishAsync"]
    assert observed["readerNoticeWriters"] == observed["projectNoticeWriters"] == []
    assert observed["productionHostStarts"] == observed["runnerLaunches"] == 0


@pytest.mark.cer_assertion('S206_COMPOSITION_OWNS_NOTICE_PROJECTION_AND_COMPOSITE_IDENTITY_BOUNDARY', 'S206_COMPOSITION_OWNS_NOTICE_PROJECTION_AND_COMPOSITE_IDENTITY_DECISION')
def test_composition_owns_notice_projection_and_composite_identity():
    import sqlite3
    from pathlib import Path

    observed = s31_scoped_native_observation("notice")
    root = Path(__file__).resolve().parents[2]
    db = root / "logs/s206-unified-recovery-01/s31-current-observations/notice/fixture/fixture.sqlite3"
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as connection:
        key = sorted((row[5], row[1]) for row in connection.execute("PRAGMA table_info(node_notice_projections)") if row[5])
        facts = connection.execute("""
            SELECT f.notice_id,f.revision,f.change_revision,f.change_ref,p.node_id,p.source_revision,
                   p.change_revision,p.change_ref,p.is_visible
            FROM notice_facts f JOIN node_notice_projections p ON p.notice_id=f.notice_id
        """).fetchall()
    assert key == [(1, "node_id"), (2, "notice_id")]
    assert len(facts) == 3
    assert all(row[1:4] == row[5:8] and row[4] == "s31-notice-contract" and row[8] == 0 for row in facts)
    assert all(row["posted"] and row["retained"] for row in observed["rows"])
    assert observed["centralNoticeWriters"] == ["PublishAsync"]
    assert observed["readerNoticeWriters"] == observed["projectNoticeWriters"] == []
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    assert "CreateNoticePublisher()" in program and "CreateNoticeReader()" in program



@pytest.fixture(scope="module")
def s57_local_notice():
    """ADR-0061 AD25: measure normal notice behavior in disposable local SQLite."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s57-notice-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    completed = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeNoticeTests.LocalNoticeEligibilityObservations",
            "--logger", "trx", "--results-directory", str(results),
        ],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(
        completed, results, "PhaseA.Platform.Tests.NodeIdentity.NodeNoticeTests.LocalNoticeEligibilityObservations",
        "S206_S57_LOCAL_NOTICE:",
    )


def s57_notice_versions(items):
    return [(item["NoticeId"], item["Revision"], item["ChangeRevision"], item["ChangeRef"]) for item in items]


@pytest.fixture(scope="module")
def s44_local_revision_and_read_marker():
    """ADR-0061 AD25: read current local notice facts from a fresh, owned fixture."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s44-notice-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeNoticeTests.OrdinaryLocalNoticeRevisionAndReadMarker"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(completed, results, method, "S206_S44_LOCAL_NOTICE:")


@pytest.mark.cer_assertion(
    "S206_SYNCHRONOUS_LOCAL_PROJECTION_USES_CURRENT_CENTRAL_FACT_WITHOUT_REMOTE_CURSOR_BOUNDARY",
    "S206_SYNCHRONOUS_LOCAL_PROJECTION_USES_CURRENT_CENTRAL_FACT_WITHOUT_REMOTE_CURSOR_DECISION",
)
def test_synchronous_local_projection_uses_current_central_fact_without_remote_cursor(s44_local_revision_and_read_marker):
    from datetime import datetime

    row = s44_local_revision_and_read_marker
    assert row["firstPublished"] and row["secondPublished"]
    assert s57_notice_versions([row["original"], row["unread"]]) == [
        ("s44-local", 1, 1, "local-one"), ("s44-local", 2, 2, "local-two"),
    ]
    assert row["unread"]["Body"] == "Maintenance <review window> & notes"
    [projection] = row["projection"]
    assert projection[:-1] == ["s44-local", 2, 2, "local-two", row["node"], 2, 2, "local-two", row["recipient"], 1]
    assert datetime.fromisoformat(projection[-1]) == datetime.fromisoformat(row["expectedExpiry"])
    assert row["schema"]["node_notice_projections"] == [
        "change_ref", "change_revision", "is_visible", "node_id", "notice_id", "source_revision",
    ]


@pytest.mark.cer_assertion(
    "S206_CENTRAL_AND_READER_CONTROLS_HAVE_DISTINCT_NOTICE_OBSERVATIONS_BOUNDARY",
    "S206_CENTRAL_AND_READER_CONTROLS_HAVE_DISTINCT_NOTICE_OBSERVATIONS_DECISION",
)
def test_central_and_reader_controls_have_distinct_notice_observations(s44_local_revision_and_read_marker):
    row = s44_local_revision_and_read_marker
    assert row["secondPublished"] and row["marked"]
    [projection] = row["projection"]
    assert projection[:-1] == ["s44-local", 2, 2, "local-two", row["node"], 2, 2, "local-two", row["recipient"], 1]
    assert row["visible"] == [row["unread"]] and not row["unread"]["Read"]
    assert row["otherBefore"] == row["otherAfter"] == []
    assert row["read"] == {**row["unread"], "Read": True}
    assert row["afterNotice"]["notice_read_state"] == [[row["recipient"], "s44-local", 2, 1]]


@pytest.mark.cer_assertion(
    "S206_GENERATED_NOTICE_PROJECTION_LINKS_SOURCE_AND_STAYS_READ_ONLY_TO_NODE_BOUNDARY",
    "S206_GENERATED_NOTICE_PROJECTION_LINKS_SOURCE_AND_STAYS_READ_ONLY_TO_NODE_DECISION",
)
def test_generated_notice_projection_links_source_and_stays_read_only_to_node(s44_local_revision_and_read_marker):
    row = s44_local_revision_and_read_marker
    control = row["nodeProjection"]
    node = row["node"]
    assert control["localPublished"] and control["otherPublished"]
    assert control["nodeProjections"] == [
        ["s44-local-node", node, 1, 1, "current-node-advisory",
         node, 1, 1, "current-node-advisory", 1],
        ["s44-other-node", "other-fixture-node", 1, 1, "other-node-advisory",
         node, 1, 1, "other-node-advisory", 0],
    ]
    assert s57_notice_versions([control["matchingNode"]]) == [
        ("s44-local-node", 1, 1, "current-node-advisory"),
    ]
    assert control["differentNode"] is None
    assert row["readerMethods"] == ["DetailAsync", "ListAsync", "MarkReadAsync", "UnreadCountAsync"]
    assert len(control["authorityBefore"]) >= 3
    assert control["authorityBefore"] == control["authorityAfter"]


@pytest.mark.cer_assertion(
    "S206_ONLY_TRUSTED_PUBLISHER_DERIVES_LOCAL_NOTICE_SCOPE_BOUNDARY",
    "S206_ONLY_TRUSTED_PUBLISHER_DERIVES_LOCAL_NOTICE_SCOPE_DECISION",
)
def test_only_trusted_publisher_derives_local_notice_scope(s44_local_revision_and_read_marker):
    row = s44_local_revision_and_read_marker
    control = row["nodeProjection"]
    assert control["localPublished"] and control["otherPublished"]
    assert control["readerPublicationDenial"] == "current_admin_required"
    assert control["beforeReaderPublication"] == control["afterReaderPublication"]
    assert control["authorityBefore"] == control["authorityAfter"]
    assert control["matchingNode"]["NoticeId"] == "s44-local-node"
    assert control["differentNode"] is None
    assert row["visible"] == [row["unread"]] and row["otherBefore"] == []
    assert row["projection"][0][4] == row["node"]
    assert row["projection"][0][8] == row["recipient"]


@pytest.mark.cer_assertion(
    "S206_NOTICE_READ_MARKER_IS_NOT_PROJECT_AUDIT_OR_EVIDENCE_BOUNDARY",
    "S206_NOTICE_READ_MARKER_IS_NOT_PROJECT_AUDIT_OR_EVIDENCE_DECISION",
)
def test_notice_read_marker_is_not_project_audit_or_evidence(s44_local_revision_and_read_marker):
    row = s44_local_revision_and_read_marker
    assert row["marked"]
    assert row["beforeNotice"]["notice_read_state"] == []
    assert row["afterNotice"] == {
        **row["beforeNotice"], "notice_read_state": [[row["recipient"], "s44-local", 2, 1]],
    }
    assert len(row["beforeEvidence"]) == len(row["beforeAudit"]) == 1
    assert row["beforeEvidence"] == row["afterEvidence"]
    assert row["beforeAudit"] == row["afterAudit"]


@pytest.mark.cer_assertion(
    "S206_AUTHORIZED_NOTICES_NEVER_STORE_OR_RETURN_CREDENTIAL_DATA_BOUNDARY",
    "S206_AUTHORIZED_NOTICES_NEVER_STORE_OR_RETURN_CREDENTIAL_DATA_DECISION",
)
def test_authorized_notices_never_store_or_return_credential_data(s44_local_revision_and_read_marker):
    row = s44_local_revision_and_read_marker
    assert row["secondPublished"] and row["marked"]
    assert row["schema"] == {
        "notice_facts": ["audience_id", "audience_kind", "body", "change_ref", "change_revision",
                         "is_active", "notice_id", "revision", "valid_from_utc", "valid_until_utc"],
        "node_notice_projections": ["change_ref", "change_revision", "is_visible", "node_id",
                                    "notice_id", "source_revision"],
        "notice_read_state": ["account_id", "is_read", "notice_id", "revision"],
    }
    assert row["visible"] == [row["unread"]]
    assert row["read"] == {
        "NoticeId": "s44-local", "Revision": 2, "Body": "Maintenance <review window> & notes",
        "Read": True, "ChangeRevision": 2, "ChangeRef": "local-two",
    }
    facts = row["afterNotice"]["notice_facts"]
    assert len(facts) == 1 and facts[0][0:3] == ["s44-local", 2, row["read"]["Body"]]
    assert all("independent-control" not in str(value) for value in facts[0])


@pytest.mark.cer_assertion(
    "S206_NOTICE_OUTPUT_IS_INERT_AND_EXPOSES_NO_SECRET_BOUNDARY",
    "S206_NOTICE_OUTPUT_IS_INERT_AND_EXPOSES_NO_SECRET_DECISION",
)
def test_notice_output_is_inert_and_exposes_no_secret(s44_local_revision_and_read_marker):
    row = s44_local_revision_and_read_marker
    assert row["unread"] == {
        "NoticeId": "s44-local", "Revision": 2, "Body": "Maintenance <review window> & notes",
        "Read": False, "ChangeRevision": 2, "ChangeRef": "local-two",
    }
    assert row["visible"] == [row["unread"]]
    assert row["readerMethods"] == ["DetailAsync", "ListAsync", "MarkReadAsync", "UnreadCountAsync"]
    assert len(row["beforeEvidence"]) == len(row["beforeAudit"]) == 1
    assert row["beforeEvidence"] == row["afterEvidence"]
    assert row["beforeAudit"] == row["afterAudit"]
    assert any("independent-control" in value for value in row["beforeAudit"][0] if isinstance(value, str))


def _verify_s57_read_only(row, operation, conditions, failure_id):
    expected = {"notice_facts", "node_notice_projections", "notice_read_state"}
    for condition in conditions:
        key = f"{operation}/{condition}"
        observed = row["checks"].get(key)
        if not observed or set(observed) != expected or not all(observed.values()):
            print(f"FAILURE_ID:{failure_id}")
            pytest.fail(f"{key} changed protected state or lacks its state comparison: {observed}")


@pytest.mark.cer_assertion(
    "S206_LIST_TRACKS_LATEST_NOTICE_ELIGIBILITY_CONTROL",
    "S206_LIST_TRACKS_LATEST_NOTICE_ELIGIBILITY_RESULT",
    "NOTICE_LIST_ROWS_BOUNDARY",
    "NOTICE_LIST_ROWS_RESULT",
)
def test_list_tracks_latest_notice_eligibility(s57_local_notice):
    row = s57_local_notice
    expected = [("all", 1, 1, "all-1"), ("local", 1, 1, "local-1"), ("own", 1, 1, "own-1")]
    latest = [("local", 1, 1, "local-1"), ("own", 2, 2, "own-2")]
    correct = (
        all(row["statuses"]) and s57_notice_versions(row["initial"]) == expected
        and s57_notice_versions(row["finalList"]) == latest
        and s57_notice_versions(row["peerList"]) == [
            ("all", 1, 1, "all-1"), ("local", 1, 1, "local-1"), ("peer", 1, 1, "peer-1"),
        ]
        and row["peerList"] == row["enabledAgain"]
        and row["disabledListRejected"] and row["wrongHomeListRejected"] and row["otherNodeListRejected"]
    )
    if not correct:
        print("FAILURE_ID:S206_LIST_TRACKS_LATEST_NOTICE_ELIGIBILITY")
        print("FAILURE_ID:NOTICE_LIST_ROWS")
    assert correct
    _verify_s57_read_only(row, "list", (
        "owner-initial", "peer-initial", "disabled", "peer-reenabled",
        "wrong-home", "wrong-node", "owner-current",
    ), "NOTICE_LIST_ROWS")


@pytest.mark.cer_assertion("NOTICE_ELIGIBLE_READ_BOUNDARY", "NOTICE_ELIGIBLE_READ_RESULT")
def test_read_requires_all_notice_eligibility_dimensions(s57_local_notice):
    row = s57_local_notice
    observed = {case["label"]: case for case in row["reads"]}
    controls = {"all": ("all", 1), "node": ("local", 1), "account": ("own", 1), "new-revision": ("own", 2)}
    correct = True
    for label, (notice, revision) in controls.items():
        case = observed[label]
        intended = [row["owner"], notice, revision, 1]
        correct &= (
            case["marked"] is True and not case["denied"]
            and case["detail"] is not None and case["detail"]["NoticeId"] == notice
            and case["detail"]["Revision"] == revision
            and intended not in case["before"]
            and sorted(case["before"] + [intended]) == sorted(case["after"])
        )
    for label in ("audience", "node-scope", "expired", "future", "unknown", "withdrawn"):
        case = observed[label]
        correct &= case["marked"] is False and case["detail"] is None and case["before"] == case["after"]
    for label in ("disabled", "wrong-home", "local-owner"):
        case = observed[label]
        correct &= case["denied"] and case["marked"] is None and case["detail"] is None and case["before"] == case["after"]
    stale = observed["stale-revision"]
    repeat = observed["repeat"]
    correct &= (
        stale["marked"] is False and stale["detail"] is not None and stale["detail"]["Revision"] == 2 and stale["before"] == stale["after"]
        and repeat["marked"] is True and repeat["before"] == repeat["after"]
    )
    if not correct:
        print("FAILURE_ID:NOTICE_ELIGIBLE_READ")
    assert correct


@pytest.mark.cer_assertion("NOTICE_CENTRAL_CAPABILITY_BOUNDARY", "NOTICE_CENTRAL_CAPABILITY_RESULT")
def test_notice_writer_requires_central_capability(s57_local_notice):
    row = s57_local_notice
    expected_roles = {"production": "NodeNoticeReader", "project": "NodeProjectMetadata"}
    views = {(entry["label"], entry["role"]): entry for entry in row["capabilityViews"]}
    expected_keys = {(condition, role) for condition in ("default", "configured") for role in expected_roles}
    boundary_held = (
        set(views) == expected_keys and len(row["capabilityViews"]) == len(views)
        and all(
            entry["service"] == expected_roles[role] and entry["productionOnly"]
            and not any(entry[name] for name in (
                "canPublish", "canReplaceProjection", "exposesPublisher", "exposesStore",
            ))
            and entry["stateUnchanged"] and entry["currentRevision"] == 2
            for (_, role), entry in views.items()
        )
        and all(views["configured", role]["bindingUrl"] == "http://127.0.0.1:18157"
                and views["default", role]["bindingUrl"] != views["configured", role]["bindingUrl"]
                for role in expected_roles)
    )
    permitted_control = (
        all(row["statuses"]) and row["writerDenied"] and row["beforeDeniedPublish"] == row["final"]
        and any(item["NoticeId"] == "own" and item["Revision"] == 2 for item in row["finalList"])
    )
    if not boundary_held or not permitted_control:
        print("FAILURE_ID:NOTICE_CENTRAL_CAPABILITY")
    assert boundary_held, views
    assert permitted_control


@pytest.mark.cer_assertion(
    "S206_NORMAL_NOTICE_PUBLISHER_ONLY_RESOLVES_IN_CENTRAL_SCOPE_BOUNDARY",
    "S206_NORMAL_NOTICE_PUBLISHER_ONLY_RESOLVES_IN_CENTRAL_SCOPE_DECISION",
)
def test_normal_notice_publisher_only_resolves_in_central_scope(
    s57_local_notice, s44_local_revision_and_read_marker,
):
    """ADR-0061 AD25: observe central, production, and project scopes separately."""
    capabilities = s57_local_notice["capabilityViews"]
    by_role = {row["role"]: row for row in capabilities if row["label"] == "default"}
    boundary = (
        len([row for row in capabilities if row["label"] == "default"]) == 2
        and set(by_role) == {"production", "project"}
        and by_role["production"]["service"] == "NodeNoticeReader"
        and by_role["project"]["service"] == "NodeProjectMetadata"
        and all(
            row["productionOnly"]
            and not any(row[key] for key in (
                "canPublish", "canReplaceProjection", "exposesPublisher", "exposesStore",
            ))
            and row["stateUnchanged"]
            for row in by_role.values()
        )
    )

    control = s44_local_revision_and_read_marker["nodeProjection"]
    before, after = control["beforeReaderPublication"], control["afterReaderPublication"]
    decision = (
        control["localPublished"] and control["otherPublished"]
        and control["matchingNode"]["NoticeId"] == "s44-local-node"
        and control["readerPublicationDenial"] == "current_admin_required"
        and before["notice_facts"] == after["notice_facts"]
        and before["node_notice_projections"] == after["node_notice_projections"]
        and s57_local_notice["writerDenied"]
        and s57_local_notice["beforeDeniedPublish"] == s57_local_notice["final"]
    )
    if not boundary or not decision:
        print("FAILURE_ID:S206_NORMAL_NOTICE_PUBLISHER_ONLY_RESOLVES_IN_CENTRAL_SCOPE")
    assert boundary, by_role
    assert decision


def test_ordinary_notice_surfaces_all_respect_observed_withdrawal(s57_local_notice):
    row = s57_local_notice
    withdrawal = next(case for case in row["reads"] if case["label"] == "withdrawn")
    assert "all" not in {item["NoticeId"] for item in row["finalList"]}
    assert withdrawal["detail"] is None and withdrawal["marked"] is False
    assert withdrawal["before"] == withdrawal["after"] and row["finalCount"] == 0


@pytest.mark.cer_assertion("S206_COUNT_EXACT_ELIGIBILITY", "S206_COUNT_READ_ONLY")
def test_unread_count_applies_enabled_home_node_audience_and_time_independently(s57_local_notice):
    from datetime import datetime

    row = s57_local_notice
    window = row["countWindow"]
    before, boundary, after = (
        datetime.fromisoformat(window[key]) for key in ("beforeBoundary", "boundary", "afterBoundary")
    )
    correct = (
        row["initialCount"] == 3
        and row["ownerAfterRead"] == 0 and row["peerAfterRead"] == 3
        and row["wrongHomeCountRejected"] and row["otherNodeCountRejected"]
        and row["disabledCountRejected"]
        and before < boundary < after
        and row["finalCount"] == window["afterExpiry"] == 0 and window["inWindow"] == 1
    )
    if not correct:
        print("FAILURE_ID:NOTICE_COUNT_ELIGIBILITY")
    assert correct, window
    _verify_s57_read_only(row, "count", (
        "owner-initial", "owner-read", "peer-unchanged", "wrong-home", "wrong-node",
        "disabled", "owner-current", "before-expiry", "after-expiry",
    ), "NOTICE_COUNT_ELIGIBILITY")


@pytest.mark.cer_assertion("NOTICE_DETAIL_ONE_BOUNDARY", "NOTICE_DETAIL_ONE_RESULT")
def test_detail_matches_one_eligible_notice_revision(s57_local_notice):
    row = s57_local_notice
    expected = {"all", "local", "own"}
    details = row["initialDetails"]
    cases = {case["label"]: case for case in row["reads"]}
    revised = cases["new-revision"]["detail"]
    peer_detail = row["peerDetail"]
    correct = (
        {key for key, value in details.items() if value is not None} == expected
        and peer_detail is not None
        and (peer_detail["NoticeId"], peer_detail["Revision"], peer_detail["Body"])
        == ("peer", 1, "Ordinary notice peer")
        and row["ownerOnlyToPeer"] is None
        and all(
            (details[key]["NoticeId"], details[key]["Revision"], details[key]["Body"], details[key]["Read"])
            == (key, 1, f"Ordinary notice {key}", False) for key in expected
        )
        and all(cases[key]["detail"] is None for key in (
            "expired", "future", "audience", "node-scope", "unknown", "withdrawn",
            "disabled", "wrong-home", "local-owner",
        ))
        and all(cases[key]["denied"] for key in ("disabled", "wrong-home", "local-owner"))
        and revised is not None
        and (revised["NoticeId"], revised["Revision"], revised["ChangeRef"], revised["Body"])
        == ("own", 2, "own-2", "Revised notice")
    )
    if not correct:
        print("FAILURE_ID:NOTICE_DETAIL_ONE")
    assert correct
    _verify_s57_read_only(
        row, "detail", [*(f"initial-{key}" for key in details), *cases, "peer-own", "peer-other-account"],
        "NOTICE_DETAIL_ONE",
    )


def test_notice_read_checks_five_enabled_home_local_audience_time_facts(s57_local_notice):
    row = s57_local_notice
    cases = {case["label"]: case for case in row["reads"]}
    assert cases["account"]["marked"] is True
    assert cases["disabled"]["denied"] and cases["wrong-home"]["denied"] and cases["local-owner"]["denied"]
    for label in ("node-scope", "audience", "expired", "future"):
        assert cases[label]["marked"] is False
        assert cases[label]["before"] == cases[label]["after"]


def test_same_notice_predicate_applies_across_query_count_and_read_with_fresh_revision(s57_local_notice):
    row = s57_local_notice
    listed = {item["NoticeId"] for item in row["initial"]}
    detailed = {key for key, value in row["initialDetails"].items() if value is not None}
    marked = {case["detail"]["NoticeId"] for case in row["reads"][:3] if case["marked"]}
    assert listed == detailed == marked and row["initialCount"] == len(listed)
    assert row["finalCount"] == sum(not item["Read"] for item in row["finalList"])


def test_notice_detail_uses_latest_protected_eligibility(s57_local_notice):
    row = s57_local_notice
    cases = {case["label"]: case for case in row["reads"]}
    assert cases["new-revision"]["detail"]["ChangeRef"] == "own-2"
    assert cases["withdrawn"]["detail"] is None
    assert cases["disabled"]["denied"] and cases["local-owner"]["denied"]


def test_notice_read_state_never_crosses_account_or_revision(s57_local_notice):
    row = s57_local_notice
    keys = {tuple(key) for key in row["final"]["notice_read_state"]}
    assert keys == {
        (row["owner"], "all", 1, 1), (row["owner"], "local", 1, 1),
        (row["owner"], "own", 1, 1), (row["owner"], "own", 2, 1),
    }
    assert all(not item["Read"] for item in row["peerList"])


def test_newly_eligible_accounts_see_active_node_notice(s57_local_notice):
    row = s57_local_notice
    assert row["disabledListRejected"]
    assert s57_notice_versions(row["enabledAgain"]) == [
        ("all", 1, 1, "all-1"), ("local", 1, 1, "local-1"), ("peer", 1, 1, "peer-1"),
    ]


def test_notice_mark_read_transaction_covers_current_eligibility(s57_local_notice):
    row = s57_local_notice
    cases = {case["label"]: case for case in row["reads"]}
    for label in ("stale-revision", "withdrawn", "expired"):
        assert cases[label]["marked"] is False and cases[label]["before"] == cases[label]["after"]
    assert len(cases["new-revision"]["after"]) == len(cases["new-revision"]["before"]) + 1


def test_ordinary_notice_detail_checks_all_five_eligibility_inputs(s57_local_notice):
    row = s57_local_notice
    assert row["initialDetails"]["own"]["NoticeId"] == "own"
    for label in ("peer", "different-node", "expired", "future"):
        assert row["initialDetails"][label] is None
    denied = {case["label"]: case for case in row["reads"] if case["denied"]}
    assert all(denied[label]["detail"] is None for label in ("disabled", "wrong-home", "local-owner"))


def test_notice_list_requires_every_current_local_eligibility_dimension(s57_local_notice):
    row = s57_local_notice
    assert {item["NoticeId"] for item in row["initial"]} == {"all", "local", "own"}
    assert row["disabledListRejected"] and row["wrongHomeListRejected"] and row["otherNodeListRejected"]


def test_notice_read_path_follows_current_projection_and_expiry(s57_local_notice):
    cases = {case["label"]: case for case in s57_local_notice["reads"]}
    for label in ("expired", "withdrawn"):
        assert cases[label]["detail"] is None and cases[label]["marked"] is False
    assert cases["new-revision"]["detail"]["ChangeRevision"] == 2
    assert cases["new-revision"]["marked"] is True


def test_count_is_exact_for_current_notice_rows(s57_local_notice):
    row = s57_local_notice
    for key in ("initial", "final"):
        listed = row["initial"] if key == "initial" else row["finalList"]
        assert row[key + "Count"] == sum(not item["Read"] for item in listed)


def test_known_expiry_is_enforced_during_pending_refresh(s57_local_notice):
    row = s57_local_notice
    expiry = next(case for case in row["reads"] if case["label"] == "expired")
    assert any(projection[1] == "expired" and projection[-1] == 1 for projection in row["published"]["node_notice_projections"])
    assert expiry["detail"] is None and expiry["marked"] is False and expiry["before"] == expiry["after"]


def test_list_returns_only_eligible_notice_revisions(s57_local_notice):
    assert s57_notice_versions(s57_local_notice["finalList"]) == [
        ("local", 1, 1, "local-1"), ("own", 2, 2, "own-2"),
    ]


def test_new_recipient_eligibility_does_not_rewrite_notice_facts(s57_local_notice):
    row = s57_local_notice
    assert row["disabledListRejected"] and row["enabledAgain"]
    assert row["published"]["notice_facts"] == row["afterEligibility"]["notice_facts"]


def test_central_publication_derives_node_audience(s57_local_notice):
    row = s57_local_notice
    projections = {entry[1]: entry for entry in row["published"]["node_notice_projections"]}
    assert projections["local"][0] == projections["different-node"][0] == row["node"]
    assert projections["local"][-1] == 1 and projections["different-node"][-1] == 0


def test_notice_count_uses_current_protected_revision_and_eligibility(s57_local_notice):
    row = s57_local_notice
    assert row["initialCount"] == 3 and row["ownerAfterRead"] == row["finalCount"] == 0
    assert s57_notice_versions(row["finalList"]) == [
        ("local", 1, 1, "local-1"), ("own", 2, 2, "own-2"),
    ]
    assert row["published"] == row["afterQuery"]


def test_mark_read_changes_one_account_notice_revision(s57_local_notice):
    row = s57_local_notice
    case = next(case for case in row["reads"] if case["label"] == "account")
    assert case["marked"] is True
    assert sorted(case["before"] + [[row["owner"], "own", 1, 1]]) == sorted(case["after"])



@pytest.mark.cer_assertion(
    "S206_PROTECTED_COMPOSITION_IS_THE_ONLY_PROJECTOR_SELECTOR_BOUNDARY",
    "S206_PROTECTED_COMPOSITION_IS_THE_ONLY_PROJECTOR_SELECTOR_DECISION",
)
def test_protected_composition_is_the_only_projector_selector(s44_local_revision_and_read_marker):
    """ADR-0061 AD14/25: compare the protected projector binding with its local projection observations."""
    row = s44_local_revision_and_read_marker
    scope = row["nodeProjection"]
    assert scope["localPublished"] and scope["otherPublished"]
    assert scope["readerPublicationDenial"] == "current_admin_required"
    assert scope["beforeReaderPublication"] == scope["afterReaderPublication"]
    assert scope["authorityBefore"] == scope["authorityAfter"]
    assert scope["matchingNode"]["NoticeId"] == "s44-local-node" and scope["differentNode"] is None
    assert {(item[0], item[5], item[-1]) for item in scope["nodeProjections"]} == {
        ("s44-local-node", row["node"], 1), ("s44-other-node", row["node"], 0),
    }
    assert row["readerMethods"] == ["DetailAsync", "ListAsync", "MarkReadAsync", "UnreadCountAsync"]

    root = Path(__file__).resolve().parents[2]
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    registrations = program.split("builder.Services.AddSingleton<CentralNoticePublisher>", 1)[1]
    assert "services.GetRequiredService<PhaseAMetadataStore>().CreateNoticePublisher()" in registrations.split(";", 1)[0]
    assert "builder.Services.AddSingleton<NodeNoticeReader>" in registrations
    assert not any("notice" in line.lower() for line in program.splitlines() if "app.Map" in line)


@pytest.mark.cer_assertion(
    "S206_NOTICE_READ_IS_OWNED_BY_PROTECTED_LOCAL_SERVICE_BOUNDARY",
    "S206_NOTICE_READ_IS_OWNED_BY_PROTECTED_LOCAL_SERVICE_DECISION",
)
def test_notice_read_is_owned_by_protected_local_service(s44_local_revision_and_read_marker):
    """ADR-0061 AD19/25: validate the existing restricted reader with eligible and ineligible local observations."""
    row = s44_local_revision_and_read_marker
    scope = row["nodeProjection"]
    assert row["readerMethods"] == ["DetailAsync", "ListAsync", "MarkReadAsync", "UnreadCountAsync"]
    assert row["secondPublished"] and row["marked"]
    assert row["visible"] == [row["unread"]] and row["otherBefore"] == row["otherAfter"] == []
    assert scope["matchingNode"]["NoticeId"] == "s44-local-node" and scope["differentNode"] is None
    assert row["afterNotice"] == {
        **row["beforeNotice"], "notice_read_state": [[row["recipient"], "s44-local", 2, 1]],
    }
    assert row["beforeEvidence"] and row["afterEvidence"] == row["beforeEvidence"]
    assert row["beforeAudit"] and row["afterAudit"] == row["beforeAudit"]

    root = Path(__file__).resolve().parents[2]
    program = (root / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    registration = program.split("builder.Services.AddSingleton<NodeNoticeReader>", 1)[1].split(";", 1)[0]
    assert "services.GetRequiredService<PhaseAMetadataStore>().CreateNoticeReader()" in registration


@pytest.mark.cer_assertion(
    "S206_LOCAL_NOTICE_EXPIRY_IS_ENFORCED_BY_CURRENT_FACTS_BOUNDARY",
    "S206_LOCAL_NOTICE_EXPIRY_IS_ENFORCED_BY_CURRENT_FACTS_DECISION",
)
def test_local_notice_expiry_is_enforced_by_current_facts(s57_local_notice):
    """ADR-0061 AD25: observe expiry through the synchronous local reader."""
    row = s57_local_notice
    listed = {notice["NoticeId"] for notice in row["initial"]}
    assert listed == {"all", "local", "own"}
    assert row["initialCount"] == sum(not notice["Read"] for notice in row["initial"])
    assert row["initialDetails"]["own"]["NoticeId"] == "own"
    assert row["initialDetails"]["expired"] is None

    cases = {entry["label"]: entry for entry in row["reads"]}
    assert any(projection[1] == "expired" and projection[-1] == 1
               for projection in row["published"]["node_notice_projections"])
    for label in ("expired", "withdrawn"):
        result = cases[label]
        assert result["detail"] is None and not result["marked"]
        assert result["before"] == result["after"]
    assert cases["new-revision"]["detail"]["Revision"] == 2 and cases["new-revision"]["marked"]
    assert {notice["NoticeId"] for notice in row["finalList"]} == {"local", "own"}
    assert row["finalCount"] == sum(not notice["Read"] for notice in row["finalList"])


@pytest.mark.cer_assertion(
    "S206_LOCAL_NOTICE_READS_PRESERVE_AUTHORITY_AND_ORDINARY_WORK_BOUNDARY",
    "S206_LOCAL_NOTICE_READS_PRESERVE_AUTHORITY_AND_ORDINARY_WORK_DECISION",
)
def test_local_notice_reads_preserve_authority_and_ordinary_work(
    s44_local_revision_and_read_marker, s36_policy,
):
    """ADR-0061 AD25: local notice read state has no effect on ordinary work."""
    row = s44_local_revision_and_read_marker
    assert row["marked"] and row["read"]["Read"]
    assert row["otherBefore"] == row["otherAfter"] == []
    assert row["beforeNotice"]["notice_facts"] == row["afterNotice"]["notice_facts"]
    assert row["beforeNotice"]["node_notice_projections"] == row["afterNotice"]["node_notice_projections"]
    assert row["beforeEvidence"] == row["afterEvidence"] and len(row["beforeEvidence"]) == 1
    assert row["beforeAudit"] == row["afterAudit"] and len(row["beforeAudit"]) == 1
    assert row["beforeProjects"] == row["afterProjects"]
    assert row["beforeProjects"] == [["s44-project", row["recipient"], row["node"]]]
    assert row["beforeAuthority"] == row["afterAuthority"]
    assert any(account[0] == row["recipient"] for account in row["beforeAuthority"])

    controls = {decision["name"]: decision for decision in s36_policy["rows"]}
    assert controls["verified"]["executionDenial"] is None and controls["verified"]["callbacks"] == 1
    assert controls["entry"]["executionDenial"] and controls["entry"]["callbacks"] == 0
    assert controls["verified"]["retainedLock"] == s36_policy["secondRun"]

    scope = (Path.cwd() / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8")
    assert "Later S2-04C owns full persisted publish/revise/withdraw, inbox/UI and periodic refresh." in scope
    assert "Later S3-03 owns authenticated service increments" in scope


@pytest.fixture(scope="module")
def s44_notice_effect_observations():
    """ADR-0061 AD25: verify owned local effect observations against the current assembly."""
    import hashlib
    import json

    repo = Path(__file__).resolve().parents[2]
    evidence = repo / "logs/pr32-closure11/notice-current"
    reader = evidence / "notice-effects"
    raw = (reader / "observation.stdout").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == "5aa4de27d4e9feb036eb5b6d0a9494b5a19d7486f188ea94e5c8c2362b816b84"
    permission = (evidence / "notice-acl/observation.stdout").read_bytes()
    assert hashlib.sha256(permission).hexdigest() == "9d70a64139fc31c828bae4f3553f2308206a2194529131f77f66bc3d8694e14b"
    record, permission_record = json.loads(raw), json.loads(permission)
    assembly = repo / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
    assert record["candidateAssembly"] == permission_record["candidateAssembly"] == hashlib.sha256(assembly.read_bytes()).hexdigest()
    assert record["candidateAssembly"] == "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    assert record["planSha256"] == permission_record["planSha256"] == "sha256:59acff635d8235c6e14b7cdd8d54f6be687e60d2546dc4c7b02638aa96656dae"
    assert record["formalQ7"] is False and permission_record["formalQ7"] is False
    assert record["authorizes"] == permission_record["authorizes"] == []
    return reader, record, permission_record


def assert_s44_notice_managed_effects_unchanged(record, permission_record):
    assert record["effectsDuringNotice"] == dict.fromkeys(
        ("Command", "Agent", "RunnerProvisioning", "NoticePublication", "AddonDispatch"), 0
    )
    assert record["positiveControlCounts"] == {
        "Command": 2, "Agent": 1, "RunnerProvisioning": 1, "NoticePublication": 1, "AddonDispatch": 1,
    }
    assert record["protectedWriteCount"] == 0 and record["workspaceUnchanged"]
    assert permission_record["fixturePermissionsUnchanged"]
    assert sorted(permission_record["observedPermissionDescriptors"]) == ["fixture-file", "metadata-file", "workspace"]


@pytest.mark.cer_assertion(
    "S206_DISPLAYING_ORDINARY_NOTICE_TEXT_CREATES_NO_EXECUTION_OR_GRANT_BOUNDARY",
    "S206_DISPLAYING_ORDINARY_NOTICE_TEXT_CREATES_NO_EXECUTION_OR_GRANT_DECISION",
)
def test_displaying_ordinary_notice_text_creates_no_execution_or_grant(s44_notice_effect_observations):
    _, record, permission_record = s44_notice_effect_observations
    try:
        assert record["readbackLiteral"] and record["noticeReadMarkerRows"] == 1
        assert_s44_notice_managed_effects_unchanged(record, permission_record)
    except AssertionError:
        print("FAILURE_ID:S206_DISPLAYING_ORDINARY_NOTICE_TEXT_CREATES_NO_EXECUTION_OR_GRANT")
        raise


@pytest.mark.cer_assertion(
    "S206_NOTICE_BODY_IS_INERT_CREDENTIAL_FREE_CONTENT_BOUNDARY",
    "S206_NOTICE_BODY_IS_INERT_CREDENTIAL_FREE_CONTENT_DECISION",
)
def test_notice_body_is_inert_credential_free_content(s44_notice_effect_observations):
    import hashlib
    import sqlite3

    reader, record, permission_record = s44_notice_effect_observations
    try:
        assert record["readbackLiteral"] and record["privateFixtureValuesExcluded"]
        assert_s44_notice_managed_effects_unchanged(record, permission_record)
        database = reader / "fixture-01/metadata.sqlite3"
        assert hashlib.sha256(database.read_bytes()).hexdigest() == "248f9997155c4f12a7244b7d138b1669eecd47fb356f08e6ab41249375244e9e"
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
            assert connection.execute("SELECT notice_id, body FROM notice_facts").fetchall() == [
                ("maintenance", "Scheduled maintenance on Thursday. Review window: 10:00 to 11:00."),
            ]
            assert connection.execute("SELECT COUNT(*) FROM fixture_authority_writes").fetchone() == (0,)
    except AssertionError:
        print("FAILURE_ID:S206_NOTICE_BODY_IS_INERT_CREDENTIAL_FREE_CONTENT")
        raise
