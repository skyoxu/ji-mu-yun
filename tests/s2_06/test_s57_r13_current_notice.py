"""Focused S2-06 acceptance checks for normal local notices (ADR-0061 AD16/19/25)."""

from collections import Counter
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
from tempfile import mkdtemp

import pytest

from test_node_authority_cer import (
    s57_local_authority,
    test_home_gate_precedes_execution_dispatch as check_home_dispatch,
    test_stale_projection_is_refreshed_or_rejected_locally as check_fresh_projection,
)
from test_node_notice_cer import (
    s57_local_notice,
    s57_notice_versions,
    test_detail_matches_one_eligible_notice_revision as check_exact_details,
    test_list_tracks_latest_notice_eligibility as check_current_list,
    test_read_requires_all_notice_eligibility_dimensions as check_exact_read_keys,
    test_unread_count_applies_enabled_home_node_audience_and_time_independently as check_count_controls,
)
from trx_support import read_observations


@contextmanager
def report_failure(marker):
    try:
        yield
    except AssertionError:
        print(f"FAILURE_ID:{marker}")
        raise


def read_cases(observation):
    rows = observation["reads"]
    cases = {row["label"]: row for row in rows}
    assert len(cases) == len(rows)
    return cases


def notice_keys(notices):
    return {(notice["NoticeId"], notice["Revision"]) for notice in notices}


@pytest.mark.cer_assertion(
    "S206_STALE_PROJECTION_IS_REFRESHED_OR_REJECTED_LOCALLY_CONTROL",
    "S206_STALE_PROJECTION_IS_REFRESHED_OR_REJECTED_LOCALLY_RESULT",
)
def test_current_projection_is_used_or_access_denied(s57_local_authority):
    with report_failure("S206_STALE_PROJECTION_IS_REFRESHED_OR_REJECTED_LOCALLY"):
        check_fresh_projection(s57_local_authority)


@pytest.mark.cer_assertion(
    "S206_HOME_GATE_PRECEDES_EXECUTION_DISPATCH_CONTROL",
    "S206_HOME_GATE_PRECEDES_EXECUTION_DISPATCH_RESULT",
)
def test_home_is_verified_before_dispatch(s57_local_authority):
    with report_failure("S206_HOME_GATE_PRECEDES_EXECUTION_DISPATCH"):
        check_home_dispatch(s57_local_authority)


@pytest.mark.cer_assertion(
    "S206_UNREAD_COUNT_APPLIES_ENABLED_HOME_NODE_AUDIENCE_AND_TIME_INDEPENDENTLY_BOUNDARY",
    "S206_UNREAD_COUNT_APPLIES_ENABLED_HOME_NODE_AUDIENCE_AND_TIME_INDEPENDENTLY_DECISION",
)
def test_count_uses_each_current_eligibility_dimension(s57_local_notice):
    with report_failure("S206_UNREAD_COUNT_APPLIES_ENABLED_HOME_NODE_AUDIENCE_AND_TIME_INDEPENDENTLY"):
        check_count_controls(s57_local_notice)
        assert notice_keys(s57_local_notice["initial"]) == {("all", 1), ("local", 1), ("own", 1)}
        assert notice_keys(s57_local_notice["peerList"]) == {("all", 1), ("local", 1), ("peer", 1)}
        assert s57_local_notice["initialCount"] == sum(not row["Read"] for row in s57_local_notice["initial"])


@pytest.mark.cer_assertion(
    "S206_NOTICE_READ_CHECKS_FIVE_ENABLED_HOME_LOCAL_AUDIENCE_TIME_FACTS_BOUNDARY",
    "S206_NOTICE_READ_CHECKS_FIVE_ENABLED_HOME_LOCAL_AUDIENCE_TIME_FACTS_DECISION",
)
def test_mark_read_requires_current_eligibility(s57_local_notice):
    with report_failure("S206_NOTICE_READ_CHECKS_FIVE_ENABLED_HOME_LOCAL_AUDIENCE_TIME_FACTS"):
        check_exact_read_keys(s57_local_notice)


@pytest.mark.cer_assertion(
    "S206_NOTICE_DETAIL_USES_LATEST_PROTECTED_ELIGIBILITY_BOUNDARY",
    "S206_NOTICE_DETAIL_USES_LATEST_PROTECTED_ELIGIBILITY_DECISION",
)
def test_detail_uses_current_notice_revision_and_body(s57_local_notice):
    with report_failure("S206_NOTICE_DETAIL_USES_LATEST_PROTECTED_ELIGIBILITY"):
        check_exact_details(s57_local_notice)


@pytest.mark.cer_assertion(
    "S206_ORDINARY_NOTICE_DETAIL_CHECKS_ALL_FIVE_ELIGIBILITY_INPUTS_BOUNDARY",
    "S206_ORDINARY_NOTICE_DETAIL_CHECKS_ALL_FIVE_ELIGIBILITY_INPUTS_DECISION",
)
def test_detail_applies_all_five_current_inputs(s57_local_notice):
    with report_failure("S206_ORDINARY_NOTICE_DETAIL_CHECKS_ALL_FIVE_ELIGIBILITY_INPUTS"):
        check_exact_details(s57_local_notice)


@pytest.mark.cer_assertion(
    "S206_NOTICE_READ_STATE_NEVER_CROSSES_ACCOUNT_OR_REVISION_BOUNDARY",
    "S206_NOTICE_READ_STATE_NEVER_CROSSES_ACCOUNT_OR_REVISION_DECISION",
)
def test_read_state_is_account_and_revision_local(s57_local_notice):
    with report_failure("S206_NOTICE_READ_STATE_NEVER_CROSSES_ACCOUNT_OR_REVISION"):
        row = s57_local_notice
        cases = read_cases(row)
        earlier = (row["owner"], "own", 1, 1)
        revised = (row["owner"], "own", 2, 1)
        for label in ("audience", "stale-revision"):
            case = cases[label]
            assert case["marked"] is False and case["after"] == case["before"]
        before = Counter(map(tuple, cases["new-revision"]["before"]))
        after = Counter(map(tuple, cases["new-revision"]["after"]))
        assert before[earlier] == 1 and before[revised] == 0
        assert after == before + Counter([revised])
        assert all(not notice["Read"] for notice in row["peerList"])


@pytest.mark.cer_assertion(
    "S206_NEWLY_ELIGIBLE_ACCOUNTS_SEE_ACTIVE_NODE_NOTICE_CONTROL",
    "S206_NEWLY_ELIGIBLE_ACCOUNTS_SEE_ACTIVE_NODE_NOTICE_RESULT",
)
def test_reenabled_recipient_sees_current_publications(s57_local_notice):
    with report_failure("S206_NEWLY_ELIGIBLE_ACCOUNTS_SEE_ACTIVE_NODE_NOTICE"):
        row = s57_local_notice
        assert row["disabledListRejected"]
        expected = [("all", 1, 1, "all-1"), ("local", 1, 1, "local-1"), ("peer", 1, 1, "peer-1")]
        assert s57_notice_versions(row["peerList"]) == expected
        assert s57_notice_versions(row["enabledAgain"]) == expected
        assert row["published"]["notice_facts"] == row["afterEligibility"]["notice_facts"]


@pytest.mark.cer_assertion(
    "S206_NEW_RECIPIENT_ELIGIBILITY_DOES_NOT_REWRITE_NOTICE_FACTS_BOUNDARY",
    "S206_NEW_RECIPIENT_ELIGIBILITY_DOES_NOT_REWRITE_NOTICE_FACTS_DECISION",
)
def test_recipient_change_preserves_central_publication(s57_local_notice):
    with report_failure("S206_NEW_RECIPIENT_ELIGIBILITY_DOES_NOT_REWRITE_NOTICE_FACTS"):
        row = s57_local_notice
        assert row["disabledListRejected"] and row["ownerOnlyToPeer"] is None
        assert notice_keys(row["enabledAgain"]) == {("all", 1), ("local", 1), ("peer", 1)}
        for table in ("notice_facts", "node_notice_projections"):
            assert row["published"][table] == row["afterEligibility"][table]


@pytest.mark.cer_assertion(
    "S206_NOTICE_MARK_READ_TRANSACTION_COVERS_CURRENT_ELIGIBILITY_BOUNDARY",
    "S206_NOTICE_MARK_READ_TRANSACTION_COVERS_CURRENT_ELIGIBILITY_DECISION",
)
def test_mark_read_transaction_changes_only_current_key(s57_local_notice):
    with report_failure("S206_NOTICE_MARK_READ_TRANSACTION_COVERS_CURRENT_ELIGIBILITY"):
        check_exact_read_keys(s57_local_notice)


@pytest.mark.cer_assertion(
    "S206_NOTICE_LIST_REQUIRES_EVERY_CURRENT_LOCAL_ELIGIBILITY_DIMENSION_BOUNDARY",
    "S206_NOTICE_LIST_REQUIRES_EVERY_CURRENT_LOCAL_ELIGIBILITY_DIMENSION_DECISION",
)
def test_list_checks_all_current_inputs(s57_local_notice):
    with report_failure("S206_NOTICE_LIST_REQUIRES_EVERY_CURRENT_LOCAL_ELIGIBILITY_DIMENSION"):
        check_current_list(s57_local_notice)


@pytest.mark.cer_assertion(
    "S206_NOTICE_READ_PATH_FOLLOWS_CURRENT_PROJECTION_AND_EXPIRY_BOUNDARY",
    "S206_NOTICE_READ_PATH_FOLLOWS_CURRENT_PROJECTION_AND_EXPIRY_DECISION",
)
def test_read_uses_current_projection_and_expiry(s57_local_notice):
    with report_failure("S206_NOTICE_READ_PATH_FOLLOWS_CURRENT_PROJECTION_AND_EXPIRY"):
        check_exact_read_keys(s57_local_notice)
        cases = read_cases(s57_local_notice)
        for label in ("expired", "withdrawn"):
            assert cases[label]["detail"] is None and cases[label]["before"] == cases[label]["after"]
        assert cases["new-revision"]["detail"]["ChangeRef"] == "own-2"


@pytest.mark.cer_assertion(
    "S206_KNOWN_EXPIRY_IS_ENFORCED_DURING_PENDING_REFRESH_BOUNDARY",
    "S206_KNOWN_EXPIRY_IS_ENFORCED_DURING_PENDING_REFRESH_DECISION",
)
def test_known_expiry_takes_effect_with_visible_projection(s57_local_notice):
    with report_failure("S206_KNOWN_EXPIRY_IS_ENFORCED_DURING_PENDING_REFRESH"):
        row = s57_local_notice
        expired = read_cases(row)["expired"]
        assert any(item[1] == "expired" and item[-1] == 1 for item in row["published"]["node_notice_projections"])
        assert ("expired", 1) not in notice_keys(row["initial"])
        assert row["initialCount"] == len(row["initial"]) == 3
        assert row["initialDetails"]["expired"] is None
        assert expired["detail"] is None and expired["marked"] is False and expired["before"] == expired["after"]
        assert row["published"] == row["afterQuery"]


@pytest.fixture(scope="module")
def ordinary_notice_surfaces():
    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s57-r13-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    completed = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S57OrdinaryNoticeFreshnessTests.CurrentNoticeSurfacesAgree",
            "--logger", "trx",
            "--results-directory", str(results),
        ],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(
        completed, results, "PhaseA.Platform.Tests.NodeIdentity.S57OrdinaryNoticeFreshnessTests.CurrentNoticeSurfacesAgree",
        "S206_S57_FRESH_NOTICE:",
    )


@pytest.fixture(scope="module")
def ordinary_notice_projections():
    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s57-r13-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    completed = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S57OrdinaryNoticeFreshnessTests.LocalProjectionKeepsCentralIdentityAndNodeAudience",
            "--logger", "trx",
            "--results-directory", str(results),
        ],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(
        completed, results, "PhaseA.Platform.Tests.NodeIdentity.S57OrdinaryNoticeFreshnessTests.LocalProjectionKeepsCentralIdentityAndNodeAudience",
        "S206_S57_LOCAL_AUDIENCE:",
    )


@pytest.mark.cer_assertion(
    "S206_ORDINARY_NOTICE_SURFACES_ALL_RESPECT_OBSERVED_WITHDRAWAL_BOUNDARY",
    "S206_ORDINARY_NOTICE_SURFACES_ALL_RESPECT_OBSERVED_WITHDRAWAL_DECISION",
)
def test_withdrawal_removes_previously_unread_notice(ordinary_notice_surfaces):
    with report_failure("S206_ORDINARY_NOTICE_SURFACES_ALL_RESPECT_OBSERVED_WITHDRAWAL"):
        assert ordinary_notice_surfaces["beforeWithdrawal"] == 1
        assert ordinary_notice_surfaces["afterWithdrawal"] == 0
        assert {row[1] for row in ordinary_notice_surfaces["before"]["reads"]} == {"current"}


@pytest.mark.cer_assertion(
    "S206_SAME_NOTICE_PREDICATE_APPLIES_ACROSS_QUERY_COUNT_AND_READ_WITH_FRESH_REVISION_BOUNDARY",
    "S206_SAME_NOTICE_PREDICATE_APPLIES_ACROSS_QUERY_COUNT_AND_READ_WITH_FRESH_REVISION_DECISION",
)
def test_current_surfaces_agree_after_reader_reactivation(ordinary_notice_surfaces):
    with report_failure("S206_SAME_NOTICE_PREDICATE_APPLIES_ACROSS_QUERY_COUNT_AND_READ_WITH_FRESH_REVISION"):
        row = ordinary_notice_surfaces
        assert {tuple(item) for item in row["before"]["reads"]} == {
            (row["account"], "current", 1, 1), (row["controlAccount"], "current", 1, 1),
        }
        assert [row["account"], "current", 2, 1] in row["after"]["reads"]
        assert [row["controlAccount"], "current", 2, 1] not in row["after"]["reads"]


@pytest.mark.cer_assertion("S206_CENTRAL_NOTICE_AUDIENCE", "S206_DERIVED_NOTICE_REFERENCE")
def test_node_audience_projects_only_the_matching_local_publication(ordinary_notice_projections):
    with report_failure("NOTICE_CENTRAL_AUDIENCE"):
        states = ordinary_notice_projections
        target, control = states["s57-target"], states["s57-control"]
        assert target["facts"] == control["facts"]
        fact, = target["facts"]
        assert fact[:2] == ["maintenance", 1]
        assert fact[3:5] == ["node", "s57-target"] and fact[-1] == "maintenance-1"
        assert target["projections"] == [["s57-target", "maintenance", 1, 1, "maintenance-1", 1]]
        assert control["projections"] == [["s57-control", "maintenance", 1, 1, "maintenance-1", 0]]


@pytest.mark.cer_assertion(
    "S206_NOTICE_COUNT_USES_CURRENT_PROTECTED_REVISION_AND_ELIGIBILITY_BOUNDARY",
    "S206_NOTICE_COUNT_USES_CURRENT_PROTECTED_REVISION_AND_ELIGIBILITY_DECISION",
)
def test_count_uses_fresh_revision_expiry_and_withdrawal(s57_local_notice, ordinary_notice_surfaces):
    with report_failure("S206_NOTICE_COUNT_USES_CURRENT_PROTECTED_REVISION_AND_ELIGIBILITY"):
        row = s57_local_notice
        check_count_controls(row)
        assert notice_keys(row["initial"]) == {("all", 1), ("local", 1), ("own", 1)}
        assert ordinary_notice_surfaces["beforeWithdrawal"] == 1
        assert ordinary_notice_surfaces["afterWithdrawal"] == 0
        assert ordinary_notice_surfaces["before"]["facts"] == ordinary_notice_surfaces["after"]["facts"]


@pytest.mark.cer_assertion("S206_READ_EXACT_TUPLE", "S206_READ_PRESERVES_PUBLICATION")
def test_mark_read_changes_exact_current_account_notice_revision(ordinary_notice_surfaces):
    with report_failure("NOTICE_MARKREAD_KEY"):
        row = ordinary_notice_surfaces
        before, after = row["before"], row["after"]
        inserted = [row["account"], "current", 2, 1]
        assert inserted not in before["reads"] and inserted in after["reads"]
        assert after == {**before, "reads": sorted([*before["reads"], inserted])}
        assert row["repeated"] == after
