"""ADR-0061 AD19: publication needs continuing authority after queued export."""

import pytest

from _s61_current_managed_witness import read_checked, read_observation, read_witness


@pytest.mark.cer_assertion(
    "S206_PUBLISHER_RECHECKS_CURRENT_OWNERSHIP_AFTER_WAIT_BOUNDARY",
    "S206_PUBLISHER_RECHECKS_CURRENT_OWNERSHIP_AFTER_WAIT_DECISION",
)
def test_publisher_rechecks_current_ownership_after_wait():
    role, [role_result] = read_witness(
        "nq7g", "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S53DetachedPreviewRoleAtDispatchAndPublication",
    )
    observed = read_observation(role_result, "S206_S53_PREVIEW_ROLE:")
    assert observed == role["observations"]
    by_role = {row["mode"]: row for row in observed}
    allowed = by_role["current-production"]
    assert allowed["published"] == allowed["Calls"] == 1 and allowed["after"] > allowed["before"]
    assert allowed["result"] == "succeeded" and allowed["denial"] is None
    stopped = by_role["closed-before-publication"]
    assert stopped["admission"] == "queued" and stopped["productionOpenAtDispatch"]
    assert stopped["Calls"] == 1 and stopped["ReachedPublicationBoundary"]
    assert stopped["denial"] == "production_admission_closed" and stopped["productionOpenAfterExport"] is False
    assert stopped["published"] == stopped["after"] == stopped["staging"] == 0

    update, [update_result] = read_witness(
        "nq7q", "PhaseA.Platform.Tests.NodeIdentity.S61PublicationEvidenceTests.OrdinaryPublicationRechecksHomeAndLiveAccount",
    )
    observed = read_observation(update_result, "S206_S61_PREVIEW_CURRENT_OWNER:")
    assert observed == update["observations"]
    assert len(observed) == 2 and {row["mode"]: row["denial"] for row in observed} == {
        "current-home-mismatch-after-export": "current_node_authority_required",
        "owner-disabled-after-export": "current_account_required",
    }
    for row in observed:
        assert row["admission"] == "queued" and row["productionOpenAtDispatch"] and row["productionOpenAfterExport"]
        assert row["Calls"] == 1 and row["ReachedPublicationBoundary"] and row["result"] is None
        assert row["published"] == row["before"] == row["after"] == row["staging"] == 0

    owner, [owner_result] = read_witness(
        "nq7s", "PhaseA.Platform.Tests.NodeIdentity.S61PublicationOwnerBoundaryTests.DelayedPublicationWorkspaceGuardRejectsTheFormerOwner",
    )
    observed = read_observation(owner_result, "S206_S61_PUBLICATION_OWNER_GUARD:")
    assert observed == owner["observations"]
    assert [row["ownerChanged"] for row in observed] == [False, True]
    for row in observed:
        changed = row["ownerChanged"]
        assert row["waited"] and row["earlierAllowed"] and row["controlGuard"] == "NodeProjectMetadata.DemandWorkspace"
        assert row["mutationCalls"] == int(not changed)
        assert row["retainedPathDenial"] == ("project_workspace_required" if changed else None)
        assert row["currentPathDenial"] == ("project_ownership_mismatch" if changed else None)

    publisher = read_checked(owner["publisher"]).decode("utf-8-sig")
    export = publisher.index("var exportResult = await ExportGodot3ProjectAsync(")
    guard = publisher.index("_metadataStore.DemandWorkspace(project.RepoPath);", export)
    publish = publisher.index("ReplaceDirectory(workPreviewRoot, previewRoot);", export)
    assert export < guard < publish
