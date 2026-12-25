from functools import lru_cache
from pathlib import Path

import pytest


@lru_cache(maxsize=1)
def read_s46_authority_projection():
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s46-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.LocalProjectionAndAuthorityReadbackObservations"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(completed, results, method, "S206_S46_REDACTED:")


@pytest.mark.cer_assertion(
    "S206_READBACK_EXPOSES_ONLY_DATA_IN_EXPLICIT_REDACTED_SCOPE_BOUNDARY",
    "S206_READBACK_EXPOSES_ONLY_DATA_IN_EXPLICIT_REDACTED_SCOPE_DECISION",
)
def test_readback_exposes_only_data_in_explicit_redacted_scope():
    """AD19/23: the actual current projection returns only its typed public fields."""
    row = read_s46_authority_projection()
    eligible = row["eligible"]
    shape = {"accountId", "homeNodeId", "isEnabled", "authorityRevision"}
    allowed = (eligible and set(eligible) == shape and eligible["accountId"] == row["account"]
               and eligible["homeNodeId"] == row["nodeId"] == "owned-ci-node"
               and eligible["isEnabled"] and isinstance(eligible["authorityRevision"], int))
    denied = row["unavailable"] is None
    if not (allowed and denied):
        print("FAILURE_ID:S206_READBACK_EXPOSES_ONLY_DATA_IN_EXPLICIT_REDACTED_SCOPE")
    assert allowed and denied, (eligible, row["unavailable"])


def _s44_frozen_projection_observations():
    """ADR-0061 AD14/19. Recheck the assembly and the isolated control observations."""
    from hashlib import sha256
    import json

    root = Path(__file__).resolve().parents[2]
    folder = root / "logs/pr32-7a1810e17/projection-contract-06"
    packet = (folder / "intake.json").read_bytes()
    assert sha256(packet).hexdigest() == "99e8cc110cd06b52ee3c7a3c2059289b68cfa1425d2ec7cd3871cef898844c7b"
    record = json.loads(packet)
    assert record["compileExit"] == record["observationExit"] == 0
    files = {row["path"]: row["sha256"] for row in record["files"]}
    data = {}
    for key, expected in files.items():
        path = (root / key).resolve()
        assert path.is_relative_to(root)
        contents = path.read_bytes()
        assert sha256(contents).hexdigest() == expected, key
        if path == folder / "observe.out":
            data = json.loads(contents)
    candidate = "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    assert files["PhaseA.Platform.Tests/bin/PR32/net8.0/PhaseA.Platform.dll"] == candidate
    assert data["projection"]["assembly"] == record["candidate"] == candidate
    return data


def _s44_assert_projection_contract(view):
    """Check the actual reader and DTO, including new methods regardless of naming."""
    assert view["type"] == "NodeAccountProjectionReader"
    assert view["readOnly"] is True and view["contracts"] == []
    assert view["operations"] == ["GetCurrentNodeProjectionAsync"]
    assert view["readResult"] == "NodeAccountProjection"
    names = {"AccountId", "AuthorityRevision", "HomeNodeId", "IsEnabled"}
    assert view["dtoFields"] == sorted(names)
    expected = {"<Clone>$", "Deconstruct", "Equals", "GetHashCode", "ToString",
                "op_Equality", "op_Inequality"} | {prefix + name for prefix in ("get_", "set_") for name in names}
    assert set(view["publicDtoMethods"]) == expected
    assert set(view["central"]) == {"CreateUserAccountAsync", "RotateUserTokenAsync"}


def _s44_assert_current_writer_matrix(data, origins):
    assert origins == {"NodeAccountProjectionReader", "NodeProjectMetadata"}
    [owner] = data["initial"]
    assert owner and data["rotated"] == owner
    matrix = data["matrix"]
    for origin in sorted(origins):
        for duty in ("account", "home", "credential"):
            key = origin, duty
            matched = [r for r in matrix if (r["origin"], r["duty"]) == key]
            assert len(matched) == 1, key
            row = matched[0]
            assert row["narrow"] is True and row["unavailable"] is True, key
            assert len(row["before"]) == 2 and row["before"] == row["after"], key
            assert any(x.startswith(owner + "|owned-node|") and x.endswith("|0|1") for x in row["before"]), key
    assert len(matrix) == 6


@pytest.mark.cer_assertion(
    "S206_PROJECTION_DTO_KEEPS_ONLY_FOUR_AUTHORITY_FIELDS_BOUNDARY",
    "S206_PROJECTION_DTO_KEEPS_ONLY_FOUR_AUTHORITY_FIELDS_DECISION",
)
def test_projection_dto_keeps_only_four_authority_fields():
    """ADR-0061 AD14/19: match the authorized output to both stored tuples."""
    row = read_s46_authority_projection()
    projected = row["eligible"]
    assert row["projectionColumns"] == ["account_id", "authority_revision", "home_node_id", "is_enabled"]
    assert set(projected) == {"accountId", "authorityRevision", "homeNodeId", "isEnabled"}
    assert projected == row["storedProjection"] == row["authorityTuple"]
    assert projected["accountId"] == row["account"]
    assert projected["homeNodeId"] == row["nodeId"] == "owned-ci-node"
    assert projected["isEnabled"] is True and projected["authorityRevision"] > 0
    try:
        _s44_assert_projection_contract(_s44_frozen_projection_observations()["projection"])
    except AssertionError:
        print("FAILURE_ID:S206_PROJECTION_DTO_KEEPS_ONLY_FOUR_AUTHORITY_FIELDS")
        raise


from test_node_persistence_cer import s45_current


@pytest.fixture(scope="module")
def s44_central_status_boundary():
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s44-account-policy-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.OrdinaryCentralAccountStatusBoundary"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(completed, results, method, "S206_S44_CENTRAL_STATUS:")


@pytest.mark.cer_assertion(
    "S206_PROJECT_SCOPE_HAS_NO_CENTRAL_METADATA_CAPABILITY_BOUNDARY",
    "S206_PROJECT_SCOPE_HAS_NO_CENTRAL_METADATA_CAPABILITY_DECISION",
)
def test_project_scope_has_no_central_metadata_capability(s44_central_status_boundary, projection_contract_audit):
    """ADR-0061 AD14/19: the central control and project actor meet the same guard."""
    row = s44_central_status_boundary
    assert row["denied"] == 403 and row["allowed"] == 200
    assert row["initialWrites"] == row["deniedWrites"] == []
    assert row["admittedWrites"] == [[row["target"], 1]]
    assert row["initialProjections"] == row["deniedProjections"] == []
    assert row["admittedProjections"] == [[row["target"], 0]]
    assert row["before"] == row["after"]
    assert projection_contract_audit["centralStoreRegistered"]
    [facade] = [surface for surface in projection_contract_audit["ordinarySurfaces"]
                if surface["name"] == "NodeProjectMetadata"]
    assert facade["registeredAsDistinctService"] and not facade["convertibleToCentralAuthority"]
    assert not facade["publicProtectedOperationNames"]
    scope = row["before"]
    assert scope["role"] == "user" and scope["home"] == scope["node"] == row["nodeId"]
    assert scope["roles"] == ["entry"]
    assert set(scope["endpoints"]) == {
        "loginEndpoint", "workbenchEndpoint", "activeContentOrigin", "activeContentReceivesPlatformSession",
    }
    assert scope["projects"] == [["s44-ordinary-project", row["owner"], row["nodeId"]]]


@pytest.mark.cer_assertion(
    "S206_ORDINARY_INACTIVE_OR_MISSING_AUTH_KEEPS_LEGACY_401_BOUNDARY",
    "S206_ORDINARY_INACTIVE_OR_MISSING_AUTH_KEEPS_LEGACY_401_DECISION",
)
def test_ordinary_inactive_or_missing_auth_keeps_legacy_401(s44_central_status_boundary):
    """ADR-0061 AD19: compare the same session reader before and after revocation."""
    row = s44_central_status_boundary
    assert row["active"] == {"Status": 200, "Error": None}
    assert row["allowed"] == 200 and row["admittedWrites"] == [[row["target"], 1]]
    assert row["missing"] == row["inactive"] == {"Status": 401, "Error": "authentication_required"}


@pytest.mark.cer_assertion(
    "S206_CURRENT_NORMAL_AUTH_REGRESSION_PRESERVES_ORIGINAL_CREDENTIAL_OWNER_BOUNDARY",
    "S206_CURRENT_NORMAL_AUTH_REGRESSION_PRESERVES_ORIGINAL_CREDENTIAL_OWNER_DECISION",
)
def test_current_normal_auth_regression_preserves_original_credential_owner(s44_central_status_boundary):
    """ADR-0061 AD19: keep the ordinary session states on the existing auth path."""
    row = s44_central_status_boundary
    assert row["active"] == {"Status": 200, "Error": None}
    assert row["missing"] == row["inactive"] == {"Status": 401, "Error": "authentication_required"}
    assert row["allowed"] == 200 and row["admittedWrites"] == [[row["target"], 1]]

    program = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    middleware = program.split("var identity = await ResolveIdentityAsync(context, adminAccountId);", 1)[1]
    middleware = middleware.split("TryReadApiProjectId(context.Request.Path", 1)[0]
    assert "StatusCodes.Status401Unauthorized" in middleware and "PhaseAAuth.AuthFailureCode" in middleware
    verifier = program[program.index("static async Task<AccountIdentity?> ResolveIdentityAsync("):]
    verifier = verifier.split("\n}", 1)[0]
    assert "PhaseAAuth.ReadBearerOrHeaderToken(context.Request)" in verifier
    assert "store.ResolveAccountByTokenHashAsync(PhaseAAuth.HashTokenForStorage(token)" in verifier


@pytest.fixture(scope="module")
def s44_ordinary_queue_admission():
    """ADR-0061 AD17/19: read one owned fixture's observable queue effects."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s44-binding-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.OrdinaryPhysicalBindingsAtLocalQueueAdmission"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(completed, results, method, "S206_S44_ORDINARY_QUEUE:")


@pytest.mark.cer_assertion(
    "S206_ALL_PHYSICAL_BINDINGS_BEFORE_PROJECT_EXECUTION_CONTROL",
    "S206_ALL_PHYSICAL_BINDINGS_BEFORE_PROJECT_EXECUTION_RESULT",
)
def test_all_physical_bindings_before_project_execution(s44_ordinary_queue_admission):
    """ADR-0061 AD17/19: verify normal admission on the disposable local queue."""
    observed = s44_ordinary_queue_admission
    rows = {row["label"]: row for row in observed}
    local, other = "s44-queue-local", "s44-queue-other"
    expected = {
        "matched": (local, local, local, None),
        "home": (other, local, local, "current_node_authority_required"),
        "project": (local, other, local, "project_ownership_mismatch"),
        "actual": (local, local, other, "node_binding_unavailable"),
    }
    assert len(observed) == len(rows) == len(expected) and rows.keys() == expected.keys()
    for label, row in rows.items():
        assert (row["home"], row["projectNode"], row["actualNode"], row["denial"]) == expected[label]
        assert row["unchanged"] and row["serviceRequests"] == 0
        counts = (row["admitted"], row["reads"], row["executions"])
        if label == "matched":
            assert counts == (1, 1, 1) and row["returned"] == "local:Owned queue test content"
        else:
            assert counts == (0, 0, 0) and row["returned"] is None


@pytest.mark.cer_assertion('S206_ONE_HOME_SERVES_ALL_OWNED_OBJECT_KINDS_CONTROL', 'S206_ONE_HOME_SERVES_ALL_OWNED_OBJECT_KINDS_RESULT')
def test_one_home_serves_all_owned_object_kinds(s45_current):
    row = s45_current["projects"]
    assert row["sameOwnerAndHome"] and row["stableProject"] and row["packageSnapshotRetained"]
    assert {item["kind"] for item in row["objects"]} == {"project", "run", "package", "snapshot"}
    assert all(item["id"] for item in row["objects"])
    assert len({(item["owner"], item["home"]) for item in row["objects"]}) == 1


@pytest.mark.cer_assertion('S206_LOCAL_PROJECTION_CONTAINS_ONLY_FOUR_IDENTITY_FIELDS_CONTROL', 'S206_LOCAL_PROJECTION_CONTAINS_ONLY_FOUR_IDENTITY_FIELDS_RESULT')
def test_local_projection_contains_only_four_identity_fields(s45_current):
    row = s45_current["account"]
    assert row["projectionFields"] == ["AccountId", "AuthorityRevision", "HomeNodeId", "IsEnabled"]
    assert row["projectionColumns"] == ["account_id", "authority_revision", "home_node_id", "is_enabled"]


@pytest.mark.cer_assertion('S206_ACCOUNT_MUTATION_PROJECTS_EACH_REVISION_ATOMICALLY_CONTROL', 'S206_ACCOUNT_MUTATION_PROJECTS_EACH_REVISION_ATOMICALLY_RESULT')
def test_account_mutation_projects_each_revision_atomically(s45_current):
    row = s45_current["account"]
    assert row["retainedCount"] == 2 and row["projectionMatch"]
    mut = row["mutations"]
    steps = [mut[name] for name in ("before", "disabled", "enabled", "withExpiry", "withoutExpiry", "rotated")]
    for original, updated in zip(steps, steps[1:]):
        assert updated["Revision"] == updated["Projection"] == original["Revision"] + 1
    assert mut["disabledFixtureRejected"] and mut["replacedFixtureRejected"]
    assert mut["interrupted"] and mut["afterInterrupt"] == mut["disabled"]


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


@pytest.mark.cer_assertion('S206_MINIMAL_PROJECTION_HAS_NO_CREDENTIAL_WRITER_OR_ISSUER_BOUNDARY', 'S206_MINIMAL_PROJECTION_HAS_NO_CREDENTIAL_WRITER_OR_ISSUER_DECISION')
def test_minimal_projection_has_no_credential_writer_or_issuer():
    observed = s31_scoped_native_observation("projection")
    assert observed["projectedMembers"] == ["AccountId", "AuthorityRevision", "HomeNodeId", "IsEnabled"]
    assert observed["dtoNames"] == ["accountId", "authorityRevision", "homeNodeId", "isEnabled"]
    assert observed["selfAndAdminMatch"] and not observed["peerCanReadOtherAccount"]


@pytest.mark.cer_assertion('S206_NODE_PROJECTION_PERSISTS_ONLY_MINIMAL_AUTHORITY_TUPLE_BOUNDARY', 'S206_NODE_PROJECTION_PERSISTS_ONLY_MINIMAL_AUTHORITY_TUPLE_DECISION')
def test_node_projection_persists_only_minimal_authority_tuple():
    observed = s31_scoped_native_observation("projection")
    assert observed["columns"] == ["account_id", "home_node_id", "is_enabled", "authority_revision"]
    assert observed["projectionMismatches"] == 0 and observed["selfAndAdminMatch"]
    assert not observed["peerCanReadOtherAccount"]


@pytest.mark.cer_assertion('S206_SINGLE_BOUND_HOME_IS_VISIBLE_ONLY_TO_AUTHORIZED_SELF_OR_ADMIN_BOUNDARY', 'S206_SINGLE_BOUND_HOME_IS_VISIBLE_ONLY_TO_AUTHORIZED_SELF_OR_ADMIN_DECISION')
def test_single_bound_home_is_visible_only_to_authorized_self_or_admin():
    observed = s31_scoped_native_observation("projection")
    assert observed["independentSelfHasSameLocalHome"] and observed["selfAndAdminMatch"]
    assert not observed["peerCanReadOtherAccount"]
    assert s31_scoped_native_observation("newBinding")["reassignmentDenied"]



@pytest.fixture(scope="module")
def s57_local_authority():
    """ADR-0061 AD16/17/19: observe disposable ownership and in-memory dispatch."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s57-authority-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    completed = subprocess.run(
        [
            "dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
            "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.LocalNoticeAuthorityRegressionObservations",
            "--logger", "trx", "--results-directory", str(results),
        ],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(
        completed, results, "PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.LocalNoticeAuthorityRegressionObservations",
        "S206_S57_LOCAL_AUTHORITY:",
    )


def _assert_current_projection_revision(row):
    assert row["currentProjection"]["homeNodeId"] == row["home"]
    assert row["currentAdmin"] is not None and row["wrongAdminNode"] is None
    stale_row = next(item for item in row["staleBefore"] if item[0] == row["owner"])
    assert int(stale_row[3]) < int(stale_row[4]) == row["currentProjection"]["authorityRevision"]
    assert all(item[0] != row["owner"] for item in row["missingBefore"])
    for scenario in ("stale", "missing"):
        before, after = row[scenario + "Before"], row[scenario + "After"]
        resolved = row[scenario]
        if resolved is None:
            assert after == before
        else:
            refreshed = next(item for item in after if item[0] == row["owner"])
            assert refreshed[1] == resolved["homeNodeId"] == row["home"]
            assert refreshed[3] == refreshed[4] == str(resolved["authorityRevision"])


def test_stale_projection_is_refreshed_or_rejected_locally(s57_local_authority):
    _assert_current_projection_revision(s57_local_authority)


@pytest.mark.cer_assertion(
    "S206_LOCAL_PROJECTION_FRESHNESS_IS_CHECKED_AGAINST_CURRENT_REVISION_BOUNDARY",
    "S206_LOCAL_PROJECTION_FRESHNESS_IS_CHECKED_AGAINST_CURRENT_REVISION_DECISION",
)
def test_local_projection_freshness_is_checked_against_current_revision(s57_local_authority):
    """ADR-0061 AD19: compare current, absent and stale local projection decisions."""
    _assert_current_projection_revision(s57_local_authority)


def test_home_gate_precedes_execution_dispatch(s57_local_authority):
    variants = {case["name"]: case for case in s57_local_authority["variants"]}
    for label in ("missing", "different", "display-label"):
        case = variants[label]
        assert any(project[0] == case["project"] and project[1] == case["account"]
                   for project in case["before"]["projects"])
        assert case["rejected"] and case["callbacks"] == 0
        assert case["before"]["runs"] == case["after"]["runs"]
    allowed = variants["matching"]
    assert allowed["resolved"] is not None and not allowed["rejected"] and allowed["callbacks"] == 1
    before = {tuple(run) for run in allowed["before"]["runs"]}
    after = {tuple(run) for run in allowed["after"]["runs"]}
    assert before < after and len(after - before) == 1


@pytest.mark.cer_assertion(
    "S206_HOME_IMMUTABLE_ON_REJECTION",
    "S206_VALID_HOME_STILL_RESOLVES",
)
def test_invalid_home_metadata_never_reassigns_ownership(s57_local_authority):
    """ADR-0061 AD16/17: reject invalid local homes without changing recorded ownership."""
    variants = {case["name"]: case for case in s57_local_authority["variants"]}
    assert set(variants) == {"missing", "different", "display-label", "matching"}
    expected = {
        "missing": ["s57-absent-home", ""],
        "different": ["s57-foreign-home", "another-fixture-node"],
        "display-label": ["s57-display-only", ""],
    }
    for name, seeded in expected.items():
        case = variants[name]
        assert seeded in case["before"]["accounts"]
        assert all(case["before"][kind] for kind in ("projects", "packages", "snapshots", "runs"))
        assert case["resolved"] is None and case["rejected"] and case["callbacks"] == 0
        assert case["before"] == case["after"]

    accepted = variants["matching"]
    assert accepted["resolved"]["homeNodeId"] == s57_local_authority["home"]
    assert not accepted["rejected"] and accepted["callbacks"] == 1
    for kind in ("accounts", "projects", "packages", "snapshots"):
        assert accepted["before"][kind] == accepted["after"][kind]




from test_node_role_closure_cer import check_windows_runner, s36_entry, s36_policy


@pytest.mark.cer_assertion(
    "S206_CURRENT_EXECUTION_RESPECTS_INACTIVE_CENTRAL_AUTH_STATES_BOUNDARY",
    "S206_CURRENT_EXECUTION_RESPECTS_INACTIVE_CENTRAL_AUTH_STATES_DECISION",
)
def test_current_execution_respects_inactive_central_auth_states(s36_policy):
    rows = {row["name"]: row for row in s36_policy["rows"]}
    ok = (
        rows["verified"]["callbacks"] == 1 and rows["verified"]["executionDenial"] is None
        and all(rows[case]["projectionEnabled"] and rows[case]["executionDenial"] and rows[case]["callbacks"] == 0
                for case in ("disabled", "revoked"))
    )
    if not ok:
        print("FAILURE_ID:S206_CURRENT_EXECUTION_RESPECTS_INACTIVE_CENTRAL_AUTH_STATES")
    assert ok, rows


@pytest.mark.cer_assertion(
    "S206_HTTP_BACKGROUND_AND_RUNNER_USE_VERIFIED_CONTEXT_BOUNDARY",
    "S206_HTTP_BACKGROUND_AND_RUNNER_USE_VERIFIED_CONTEXT_DECISION",
)
def test_http_background_and_runner_use_verified_context(s36_entry, s36_policy):
    runner, _ = check_windows_runner()
    ok = (
        len(s36_entry["observations"]) == 2
        and all(item["session"] == 200 and item["sessionAccount"] == s36_entry["owner"]
                and item["deniedWithoutContext"] == 401 for item in s36_entry["observations"])
        and s36_policy["backgroundAllowed"] == 1 and s36_policy["backgroundDenied"] and s36_policy["drained"]
        and s36_policy["runnerStatus"] == 403 and s36_policy["runnerOutputEmpty"]
        and s36_policy["runnerRejectedAtAuthority"]
        and runner["assembly_sha256"] == s36_policy["productAssemblySha256"]
    )
    if not ok:
        print("FAILURE_ID:S206_HTTP_BACKGROUND_AND_RUNNER_USE_VERIFIED_CONTEXT")
    assert ok




def _s5_read_retained_session(filename, sha256, tag):
    import hashlib
    import json

    root = Path(__file__).resolve().parents[2]
    root = root / "logs/s5-s44-candidate/native-setting-continuity"
    raw = (root / filename).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == sha256
    [row] = [
        json.loads(line.removeprefix(tag))
        for line in raw.decode("utf-8").splitlines()
        if line.startswith(tag)
    ]
    assert row["candidate"] == "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    return row


@pytest.mark.cer_assertion(
    "S206_SELF_SESSION_OWNERSHIP_IS_ADDITIVE_AND_CURRENT_BOUNDARY",
    "S206_SELF_SESSION_OWNERSHIP_IS_ADDITIVE_AND_CURRENT_DECISION",
)
def test_self_session_ownership_is_additive_and_current():
    """ADR-0061 AD23: preserve ordinary session identity fields and add current ownership."""
    row = _s5_read_retained_session(
        "self-session.stdout.log", "43c773cec2e30dcc62b759ce4d4339b1dfca880998a95b45b7fa37463214ddef",
        "S5_SESSION_READBACK:",
    )
    assert row["anonymousStatus"] == 401 and row["sessionStatus"] == 200
    assert row["acceptedBearer"] and row["unchangedLegacyIdentityFields"] and row["noStore"]
    assert set(row["topFields"]) == {
        "authenticated", "accountId", "username", "role", "ownership", "endpointPurposes",
    }
    assert set(row["ownershipFields"]) == {"homeNodeId", "nodeId", "scope", "enabledRoles", "capacity"}
    assert set(row["capacityFields"]) == {
        "nodeId", "online", "acceptNewAccounts", "measurementValid", "capacityRef", "readinessRef",
    }
    assert row["nodeAndHomeMatchSelf"] and row["actualCapacityMatches"]
    assert row["roles"] == ["entry"] and not row["measuredCapacity"] and row["productionConsumers"] == 0


@pytest.mark.cer_assertion(
    "S206_SESSION_DTO_ADDS_ONLY_CURRENT_SELF_OWNERSHIP_CONTROL",
    "S206_SESSION_DTO_ADDS_ONLY_CURRENT_SELF_OWNERSHIP_RESULT",
)
def test_session_dto_adds_only_current_self_ownership():
    """ADR-0061 AD23: read the ordinary self DTO in two independent entry lifetimes."""
    result = _s5_read_retained_session(
        "entry-restart.stdout.log", "52046d22318e13672308cf8e29523c4539ff565472d2f8d7aa998ec5069c8ba6",
        "S5_ENTRY_RESTART_READBACK:",
    )
    assert result["nativeWindowsRunnerOperations"] == 0
    normal = _s5_read_retained_session(
        "self-session.stdout.log", "43c773cec2e30dcc62b759ce4d4339b1dfca880998a95b45b7fa37463214ddef",
        "S5_SESSION_READBACK:",
    )
    assert normal["unchangedLegacyIdentityFields"] and normal["acceptedBearer"]
    assert set(normal["topFields"]) == {
        "authenticated", "accountId", "username", "role", "ownership", "endpointPurposes",
    }
    assert len(result["observations"]) == 2
    for row in result["observations"]:
        assert row["clientLabels"] == ["ordinary-browser-a", "ordinary-browser-b"]
        assert row["anonymousStatus"] == 401 and row["acceptedBearerLegacySelf"]
        owner = row["ownership"]
        assert set(owner) == {"homeNodeId", "nodeId", "scope", "enabledRoles", "capacity"}
        assert owner["homeNodeId"] == owner["nodeId"] == owner["capacity"]["nodeId"] == "s5-restart-owned-node"
        assert owner["scope"] == "single_node_test" and owner["enabledRoles"] == ["entry"]
        assert not row["productionConsumers"]


@pytest.fixture(scope="module")
def projection_contract_audit(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("s5-projection-audit")
    import hashlib
    import json
    import shutil
    import subprocess

    repo = Path(__file__).resolve().parents[2]
    fixture = repo / "logs/s5-s44-candidate/s5-q7-formal-20261206/dependency-contract-audit"
    for name in ("Program.cs", "ProjectionContractAudit.csproj"):
        shutil.copyfile(fixture / name, tmp_path / name)

    def dotnet(*args, cwd):
        completed = subprocess.run(
            ["dotnet", *map(str, args)], cwd=cwd, shell=False, check=True,
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        return completed.stdout

    candidate = repo / "PhaseA.Platform/bin/PR32/net8.0/PhaseA.Platform.dll"
    assert hashlib.sha256(candidate.read_bytes()).hexdigest() == "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    package_source = tmp_path / "empty-feed"
    package_source.mkdir()
    dotnet("restore", "ProjectionContractAudit.csproj", "--source", package_source, "-v:q", cwd=tmp_path)
    dotnet("build", "ProjectionContractAudit.csproj", "--no-restore", "--output", tmp_path / "audit-bin", "-v:q", cwd=tmp_path)
    report = json.loads(dotnet(
        tmp_path / "audit-bin/ProjectionContractAudit.dll", candidate, repo / "PhaseA.Platform/Program.cs",
        cwd=tmp_path,
    ))
    assert report["assemblySha256"] == hashlib.sha256(candidate.read_bytes()).hexdigest()

    return report


@pytest.mark.cer_assertion(
    "S206_NODE_PROJECTION_COMPOSITION_HAS_NO_CENTRAL_ACCOUNT_OR_PASSWORD_CAPABILITY_BOUNDARY",
    "S206_NODE_PROJECTION_COMPOSITION_HAS_NO_CENTRAL_ACCOUNT_OR_PASSWORD_CAPABILITY_DECISION",
)
def test_node_projection_composition_has_no_central_account_or_password_capability(projection_contract_audit):
    """ADR-0061 AD14/23: inspect the real self-session projection binding without opening metadata."""
    report = projection_contract_audit
    surfaces = {entry["name"]: entry for entry in report["ordinarySurfaces"]}
    readers = [surfaces[name] for name in report["routeProjectionDependencies"]]
    independent_projection = len(readers) == 1 and all(
        reader["isSealed"] and not reader["convertibleToCentralAuthority"]
        and not reader["publicBroadTypes"] and not reader["publicProtectedOperationNames"]
        for reader in readers
    )
    central_owner_preserved = report["centralStoreRegistered"] and {
        "CreateUserAccountAsync", "RotateUserTokenAsync",
    } <= set(report["centralControlMembers"])
    minimum_projection = set(report["projectionFields"]) == {
        "AccountId", "HomeNodeId", "IsEnabled", "AuthorityRevision",
    }
    if not (independent_projection and central_owner_preserved and minimum_projection):
        print("FAILURE_ID:S206_NODE_PROJECTION_COMPOSITION_HAS_NO_CENTRAL_ACCOUNT_OR_PASSWORD_CAPABILITY")
    assert independent_projection and central_owner_preserved and minimum_projection, report["projectionReaders"]


@pytest.mark.cer_assertion(
    "S206_SEALED_FACADE_SURFACE_CONTAINS_NO_UNRESTRICTED_DEPENDENCIES_BOUNDARY",
    "S206_SEALED_FACADE_SURFACE_CONTAINS_NO_UNRESTRICTED_DEPENDENCIES_DECISION",
)
def test_sealed_facade_surface_contains_no_unrestricted_dependencies(projection_contract_audit):
    """ADR-0061 AD14/19: inspect the distinct ordinary capability surfaces and trusted control."""
    report = projection_contract_audit
    surfaces = {entry["name"]: entry for entry in report["ordinarySurfaces"]}
    names = {
        "NodeProjectMetadata", "NodeOperationGuard", "ArtifactReadbackService",
        *report["routeProjectionDependencies"],
    }
    distinct = len(names) == 4 and names <= surfaces.keys()
    restricted = all(
        surface["isSealed"] and surface["registeredAsDistinctService"]
        and not surface["convertibleToCentralAuthority"]
        and not surface["publicBroadTypes"] and not surface["publicProtectedOperationNames"]
        for surface in (surfaces[name] for name in names if name in surfaces)
    )
    trusted = report["centralStoreRegistered"] and "CreateUserAccountAsync" in report["centralControlMembers"]
    if not (distinct and restricted and trusted):
        print("FAILURE_ID:S206_SEALED_FACADE_SURFACE_CONTAINS_NO_UNRESTRICTED_DEPENDENCIES")
    assert distinct and restricted and trusted, sorted(names)


def _s5_projection_dependencies(report):
    ordinary = {row["name"]: row for row in report["ordinarySurfaces"]}
    return [ordinary[name] for name in report["routeProjectionDependencies"]]


def _s5_owned_production_graph(report):
    entries = report["consumerDependencies"]
    assert {item["name"] for item in entries} == set(report["expectedProductionConsumers"])
    return entries


@pytest.mark.cer_assertion(
    "S206_RESTRICTED_CONSUMERS_RESOLVE_ONLY_NARROW_ALLOWED_INTERFACES_BOUNDARY",
    "S206_RESTRICTED_CONSUMERS_RESOLVE_ONLY_NARROW_ALLOWED_INTERFACES_DECISION",
)
def test_restricted_consumers_resolve_only_narrow_allowed_interfaces(projection_contract_audit):
    """ADR-0061 AD14: inspect ordinary project and self-projection dependencies."""
    report = projection_contract_audit
    graph = _s5_owned_production_graph(report)
    readers = _s5_projection_dependencies(report)
    valid = (
        len(readers) == 1 and not readers[0]["publicBroadTypes"]
        and all("NodeProjectMetadata" in row["parameterTypes"] and not row["broadDependencies"] for row in graph)
        and {"ListProjectsAsync", "GetProjectSnapshotAsync"} <= set(report["publicProjectOperations"])
        and report["centralStoreRegistered"]
    )
    if not valid:
        print("FAILURE_ID:S206_RESTRICTED_CONSUMERS_RESOLVE_ONLY_NARROW_ALLOWED_INTERFACES")
    assert valid, {"projectionReaders": report["routeProjectionDependencies"], "consumers": graph}


@pytest.mark.cer_assertion(
    "S206_RESTRICTED_DI_DEPENDENCIES_EXCLUDE_UNRESTRICTED_SERVICES_BOUNDARY",
    "S206_RESTRICTED_DI_DEPENDENCIES_EXCLUDE_UNRESTRICTED_SERVICES_DECISION",
)
def test_restricted_di_dependencies_exclude_unrestricted_services(projection_contract_audit):
    """ADR-0061 AD14: the compiled DI contracts carry purpose-specific options."""
    report = projection_contract_audit
    graph = _s5_owned_production_graph(report)
    readers = _s5_projection_dependencies(report)
    options = report["publicNarrowOptionFields"]
    configured = {
        row["name"] for row in graph if row["name"] in {
            "ArtifactReadbackService", "ProjectCreationService", "ProjectPackageService", "ProjectPackageRestoreService",
        } and "NodeExecutionOptions" in row["parameterTypes"]
    }
    valid = (
        len(readers) == 1 and readers[0]["isSealed"] and not readers[0]["publicBroadTypes"]
        and all(not item["broadDependencies"] for item in graph)
        and configured == {"ArtifactReadbackService", "ProjectCreationService", "ProjectPackageService",
                           "ProjectPackageRestoreService"}
        and report["narrowOptionsRegistered"] and report["centralStoreRegistered"]
        and bool(options) and not any(
            word in field.casefold() for field in options
            for word in ("secret", "password", "credential", "connectionstring", "metadatadatabase")
        )
    )
    if not valid:
        print("FAILURE_ID:S206_RESTRICTED_DI_DEPENDENCIES_EXCLUDE_UNRESTRICTED_SERVICES")
    assert valid, {"projectionReaders": report["routeProjectionDependencies"], "narrowOptions": options}


@pytest.mark.cer_assertion(
    "S206_RESTRICTED_PRODUCTION_BINDINGS_CANNOT_EXPOSE_CENTRAL_STORE_CAPABILITY_BOUNDARY",
    "S206_RESTRICTED_PRODUCTION_BINDINGS_CANNOT_EXPOSE_CENTRAL_STORE_CAPABILITY_DECISION",
)
def test_restricted_production_bindings_cannot_expose_central_store_capability(projection_contract_audit):
    """ADR-0061 AD14: inspect public types without opening stores or invoking writers."""
    report = projection_contract_audit
    graph = _s5_owned_production_graph(report)
    project = next(row for row in report["ordinarySurfaces"] if row["name"] == "NodeProjectMetadata")
    readers = _s5_projection_dependencies(report)
    distinct_control = report["centralStoreRegistered"] and {
        "CreateUserAccountAsync", "RotateUserTokenAsync",
    } <= set(report["centralControlMembers"])
    limited = len(readers) == 1 and all(
        surface["registeredAsDistinctService"] and not surface["convertibleToCentralAuthority"]
        and not surface["publicBroadTypes"] and not surface["publicProtectedOperationNames"]
        for surface in [project, *readers]
    )
    valid = distinct_control and limited and all(not row["broadDependencies"] for row in graph)
    if not valid:
        print("FAILURE_ID:S206_RESTRICTED_PRODUCTION_BINDINGS_CANNOT_EXPOSE_CENTRAL_STORE_CAPABILITY")
    assert valid, report["projectionReaders"]


def _s5_retained_entry_routing():
    import hashlib
    import json

    root = Path(__file__).resolve().parents[2]
    archive = root / "logs/s5-s44-candidate/s5-q7-formal-20261206/entry-routing-observation.stdout.log"
    raw = archive.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == "e7bce3201d7632924eff7c01c0d152f808ae537685d52399a9cd942152cefa7e"
    prefix = "S5_ENTRY_ELIGIBILITY_READBACK:"
    [result] = [json.loads(line.removeprefix(prefix)) for line in raw.decode("utf-8").splitlines()
                if line.startswith(prefix)]
    return result


@pytest.mark.cer_assertion(
    "S206_TRANSIENT_CHECKS_KEEP_STARTUP_IDENTITY_IMMUTABLE_BOUNDARY",
    "S206_TRANSIENT_CHECKS_KEEP_STARTUP_IDENTITY_IMMUTABLE_DECISION",
)
def test_transient_checks_keep_startup_identity_immutable():
    """ADR-0061 AD17/19: compare an actual later dispatch check with persistent startup facts."""
    from test_node_role_closure_cer import _s5_retained_trx

    state = _s5_retained_trx(
        "s5-s36-current-authority.trx", "289b7285b6b1aa3fcfbb587b20773ffc232d1d698111cfcdccc1e5aa2da252f0",
        "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S36LocalAuthorityAndLifetimeObservations",
        "S206_S36_LOCAL_POLICY:",
    )
    sessions = _s5_read_retained_session(
        "entry-restart.stdout.log", "52046d22318e13672308cf8e29523c4539ff565472d2f8d7aa998ec5069c8ba6",
        "S5_ENTRY_RESTART_READBACK:",
    )
    assert sessions["candidate"] == state["productAssemblySha256"]
    first, second = sessions["observations"]
    ownership = first["ownership"]
    immutable = (
        ownership == second["ownership"] and first["instance"] != second["instance"]
        and ownership["nodeId"] == ownership["homeNodeId"] == "s5-restart-owned-node"
        and ownership["scope"] == "single_node_test" and ownership["enabledRoles"] == ["entry"]
        and all(row["clientLabels"] == ["ordinary-browser-a", "ordinary-browser-b"] for row in (first, second))
    )
    cases = {row["name"]: row for row in state["rows"]}
    checks_at_use = (
        cases["verified"]["callbacks"] == 1 and cases["verified"]["executionDenial"] is None
        and cases["prior-dispatch-check"]["callbacks"] == 0
        and cases["prior-dispatch-check"]["executionDenial"] == "queued work is no longer authorized at execution"
        and state["backgroundAllowed"] == 1 and state["backgroundDenied"] and state["drained"]
    )
    source = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8-sig")
    narrow_guard = (
        "internal long DemandCurrentNodeOperation(" in source
        and "private long DemandCurrentNodeOperationCore(" in source
        and "var verified=ReadCurrentAccountForAuthorization(" in source
    )
    if not (immutable and checks_at_use and narrow_guard):
        print("FAILURE_ID:S206_TRANSIENT_CHECKS_KEEP_STARTUP_IDENTITY_IMMUTABLE")
    assert immutable and checks_at_use and narrow_guard


@pytest.fixture(scope="module")
def s5_project_description_audit(tmp_path_factory):
    """Run the real read-only draft parser and protected option loader in an owned temp process."""
    import json
    import os
    import shutil
    import subprocess

    root = Path(__file__).resolve().parents[2]
    fixture = root / "logs/s5-s44-candidate/s5-q7-formal-20261206/project-description-audit"
    work = tmp_path_factory.mktemp("s5-project-description")
    for name in ("Program.cs", "ProjectDescriptionAudit.csproj"):
        shutil.copyfile(fixture / name, work / name)

    def run(*args, cwd):
        completed = subprocess.run(
            ["dotnet", *map(str, args)], cwd=cwd, shell=False, check=True, capture_output=True,
            text=True, encoding="utf-8", timeout=120, env={**os.environ, "TEMP": str(work), "TMP": str(work)},
        )
        return completed.stdout

    import hashlib
    product = root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll"
    assert hashlib.sha256(product.read_bytes()).hexdigest() == "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    no_feed = work / "empty-feed"
    no_feed.mkdir()
    run("restore", "ProjectDescriptionAudit.csproj", "--source", no_feed, "-v:q", cwd=work)
    run("build", "ProjectDescriptionAudit.csproj", "--no-restore", "-v:q", cwd=work)
    rows = json.loads(run(
        "bin/Debug/net8.0/ProjectDescriptionAudit.dll",
        root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll", cwd=work,
    ))
    return {row["name"]: row for row in rows}


def _s5_stable_project_authority(rows):
    fields = ("node", "entry", "roles", "scope", "port", "endpoints", "ordinaryProjectEligible")
    baseline = rows["baseline"]
    return (
        baseline["node"] == "s5-local-node" and baseline["entry"] and baseline["roles"] == ["entry"]
        and baseline["scope"] == "single_node_test" and not baseline["ordinaryProjectEligible"]
        and all(row["status"] == "succeeded" and row["project"] == "Owned S5 draft"
                and all(row[field] == baseline[field] for field in fields) for row in rows.values())
    )


@pytest.mark.cer_assertion(
    "S206_PROJECT_VALUES_NEVER_SUPPLY_RUNTIME_AUTHORITY_BOUNDARY",
    "S206_PROJECT_VALUES_NEVER_SUPPLY_RUNTIME_AUTHORITY_DECISION",
)
def test_project_values_never_supply_runtime_authority(s5_project_description_audit):
    """ADR-0061 AD15/20: independently read inert node, port and configuration project fields."""
    rows = s5_project_description_audit
    annotations = {
        "node": "unknown_key:node_id", "port": "unknown_key:app_bind_url",
        "config": "unknown_key:configuration",
    }
    recorded = all(annotation in rows[name]["warnings"] for name, annotation in annotations.items())
    stable = _s5_stable_project_authority(rows)
    if not (recorded and stable):
        print("FAILURE_ID:S206_PROJECT_VALUES_NEVER_SUPPLY_RUNTIME_AUTHORITY")
    assert recorded and stable


@pytest.mark.cer_assertion(
    "S206_AUTHORITATIVE_METADATA_AND_CONFIG_ARE_THE_ONLY_HOME_ROLE_AND_NODE_SOURCES_BOUNDARY",
    "S206_AUTHORITATIVE_METADATA_AND_CONFIG_ARE_THE_ONLY_HOME_ROLE_AND_NODE_SOURCES_DECISION",
)
def test_authoritative_metadata_and_config_are_the_only_home_role_and_node_sources(s5_project_description_audit):
    """ADR-0061 AD15/23: compare independent client labels and ordinary project descriptions."""
    retained = _s5_read_retained_session(
        "entry-restart.stdout.log", "52046d22318e13672308cf8e29523c4539ff565472d2f8d7aa998ec5069c8ba6",
        "S5_ENTRY_RESTART_READBACK:",
    )
    first, second = retained["observations"]
    client_control = (
        first["ownership"] == second["ownership"]
        and all(row["clientLabels"] == ["ordinary-browser-a", "ordinary-browser-b"]
                and row["acceptedBearerLegacySelf"] and row["productionConsumers"] == 0 for row in (first, second))
        and first["ownership"]["homeNodeId"] == first["ownership"]["nodeId"]
        and first["ownership"]["enabledRoles"] == ["entry"]
    )
    project_control = _s5_stable_project_authority(s5_project_description_audit)
    if not (client_control and project_control):
        print("FAILURE_ID:S206_AUTHORITATIVE_METADATA_AND_CONFIG_ARE_THE_ONLY_HOME_ROLE_AND_NODE_SOURCES")
    assert client_control and project_control


@pytest.mark.cer_assertion(
    "S206_PROTECTED_HOME_CONFIG_AND_METADATA_REMAIN_UNCHANGED_ACROSS_RESTRICTED_DECISIONS_BOUNDARY",
    "S206_PROTECTED_HOME_CONFIG_AND_METADATA_REMAIN_UNCHANGED_ACROSS_RESTRICTED_DECISIONS_DECISION",
)
def test_protected_home_config_and_metadata_remain_unchanged_across_restricted_decisions(s5_project_description_audit):
    """ADR-0061 AD15/19: compare scoped readback with unchanged authority and binding."""
    from test_node_configuration_cer import _s5_retained_startup_observation
    from test_node_role_closure_cer import _s5_generation_observations, _s5_owned_entry_and_production_observations

    entry, _ = _s5_owned_entry_and_production_observations()
    lifecycle, active = _s5_generation_observations()
    _, binding, _, _ = _s5_retained_startup_observation()
    assert lifecycle["candidate"] == entry["assemblySha256"] == binding["candidateAssemblySha256"]
    scoped = (
        entry["adminReadback"]["allowedReadStatus"] == 200 and entry["adminReadback"]["commonReadStatus"] == 403
        and entry["adminReadback"]["deniedCode"] == "admin_required"
        and all(row["status"] == 403 and row["code"] == "role_disabled" for row in entry["facades"])
        and entry["countBefore"] == entry["countAfter"] and entry["retainedUnchanged"]
    )
    retained = (
        binding["typedBindingConflict"] and binding["fixtureUnchanged"]
        and lifecycle["failedPointerUnchanged"] and lifecycle["priorAttemptPreserved"]
        and active["authorityUnchanged"] and active["currentWorkspaceUnchanged"]
        and _s5_stable_project_authority(s5_project_description_audit)
    )
    if not (scoped and retained):
        print("FAILURE_ID:S206_PROTECTED_HOME_CONFIG_AND_METADATA_REMAIN_UNCHANGED_ACROSS_RESTRICTED_DECISIONS")
    assert scoped and retained


@pytest.mark.cer_assertion(
    "S206_NODE_AND_PORT_DESCRIPTORS_CANNOT_SELECT_CENTRAL_WRITE_OR_PROJECTION_REPLACE_BOUNDARY",
    "S206_NODE_AND_PORT_DESCRIPTORS_CANNOT_SELECT_CENTRAL_WRITE_OR_PROJECTION_REPLACE_DECISION",
)
def test_node_and_port_descriptors_cannot_select_central_write_or_projection_replace(
    s44_central_status_boundary, projection_contract_audit
):
    """ADR-0061 AD14/19: observe the same descriptors at the existing role decision."""
    row = s44_central_status_boundary
    project, central = row["projectEndpoint"], row["centralEndpoint"]
    assert project == central == {"node": row["nodeId"], "port": row["port"]}
    assert 0 < row["port"] <= 65535
    assert row["before"]["role"] == "user" and row["before"]["home"] == project["node"]
    assert row["denied"] == 403 and row["initialWrites"] == row["deniedWrites"] == []
    assert row["initialProjections"] == row["deniedProjections"] == []
    assert row["before"] == row["after"]
    assert row["allowed"] == 200 and row["admittedWrites"] == [[row["target"], 1]]
    assert row["admittedProjections"] == [[row["target"], 0]]

    surfaces = {surface["name"]: surface for surface in projection_contract_audit["ordinarySurfaces"]}
    ordinary = {"NodeProjectMetadata", *projection_contract_audit["routeProjectionDependencies"]}
    assert projection_contract_audit["centralStoreRegistered"]
    assert len(ordinary) == 2 and ordinary <= surfaces.keys()
    for name in ordinary:
        surface = surfaces[name]
        assert surface["registeredAsDistinctService"] and not surface["convertibleToCentralAuthority"]
        assert not surface["publicProtectedOperationNames"]


def _assert_s44_private_http_response(response):
    assert response["noStore"]
    assert not response["privateMarkerPresent"]


@pytest.mark.cer_assertion(
    "S206_PUBLIC_OWNERSHIP_RESPONSES_ARE_NO_STORE_AND_REDACTED_BOUNDARY",
    "S206_PUBLIC_OWNERSHIP_RESPONSES_ARE_NO_STORE_AND_REDACTED_DECISION",
)
def test_public_ownership_responses_are_no_store_and_redacted(s44_central_status_boundary):
    """ADR-0061 AD19/23: inspect normal fields and safe unavailability on the public session route."""
    row = s44_central_status_boundary
    allowed, unavailable = row["session"], row["unavailableSession"]
    _assert_s44_private_http_response(allowed)
    _assert_s44_private_http_response(unavailable)
    assert allowed["status"] == 200 and allowed["account"] == row["owner"]
    assert set(allowed["fields"]) == {
        "authenticated", "accountId", "username", "role", "endpointPurposes", "ownership",
    }
    assert set(allowed["ownershipFields"]) == {"nodeId", "homeNodeId", "scope", "enabledRoles", "capacity"}
    assert set(allowed["endpointFields"]) == {
        "loginEndpoint", "workbenchEndpoint", "activeContentOrigin", "activeContentReceivesPlatformSession",
    }
    assert set(allowed["capacityFields"]) == {"nodeId", "online", "acceptNewAccounts", "measurementValid", "capacityRef", "readinessRef"}
    assert unavailable["status"] == 409 and unavailable["error"] == unavailable["code"] == "node_binding_unavailable"
    assert set(unavailable["fields"]) == {"error", "code", "message", "details", "requestId"}
    assert unavailable["detailFields"] == ["operation"] and unavailable["requestIdPresent"]
    assert unavailable["account"] is unavailable["home"] is unavailable["node"] is None


@pytest.mark.cer_assertion(
    "S206_ADMIN_DIAGNOSTIC_ONLY_EXPOSES_SAFE_SCOPED_RECORD_BOUNDARY",
    "S206_ADMIN_DIAGNOSTIC_ONLY_EXPOSES_SAFE_SCOPED_RECORD_DECISION",
)
def test_admin_diagnostic_only_exposes_safe_scoped_record(s44_central_status_boundary):
    """ADR-0061 AD19/23: compare ordinary reads of the existing singleton diagnostic."""
    row = s44_central_status_boundary
    admin, ordinary = row["diagnostic"], row["ordinaryDiagnostic"]
    _assert_s44_private_http_response(admin)
    _assert_s44_private_http_response(ordinary)
    assert admin["status"] == 200 and admin["node"] == row["nodeId"] and admin["scope"] == "single_node_test"
    assert set(admin["fields"]) == {"nodeId", "bindingVersion", "initializationScope"}
    assert ordinary["status"] == 403 and ordinary["error"] == "admin_required"
    # ADR-0038 / ADR-0061. Bind the same four public fields as EntryBoundaryTests.
    assert sorted(ordinary["fields"]) == ["code", "error", "message", "requestId"]
    assert ordinary["code"] == ordinary["error"] and ordinary["requestIdPresent"] is True
    assert all(ordinary[key] is None for key in ("account", "home", "node", "role", "scope"))
    assert all(not ordinary[key] for key in ("ownershipFields", "capacityFields", "endpointFields", "detailFields"))
    from hashlib import sha256
    from xml.etree import ElementTree
    root = Path(__file__).resolve().parents[2]
    entry = (root / "logs/pr32-closure11/s38-observations/managed-entry/controls.trx").read_bytes()
    assert sha256(entry).hexdigest() == "908b48947ee6e3dec4b253447e4e1efba3c96acebbef8e839d105e23b27390b9"
    [denial] = [case for case in ElementTree.fromstring(entry).findall(".//{*}UnitTestResult")
                if case.get("testName") == "PhaseA.Platform.Tests.NodeIdentity.EntryBoundaryTests.BindingErrorsAreBoundedWithoutWriting(bound: True)"]
    assert denial.get("outcome") == "Passed"

    program = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    handler = program.split('app.MapGet("/api/admin/node-binding",', 1)[1].split("\n});", 1)[0]
    assert "RejectNonAdministrator(context)" in handler and "ReadPersistedNodeBindingAsync(cancellationToken)" in handler
    assert "context.Request.Query" not in handler
    assert 'message = "Administrator access is required."' in handler and "requestId = context.TraceIdentifier" in handler


@pytest.mark.cer_assertion(
    "S206_CURRENT_CENTRAL_VERIFIER_OWNS_ORDINARY_AUTH_BOUNDARY",
    "S206_CURRENT_CENTRAL_VERIFIER_OWNS_ORDINARY_AUTH_DECISION",
)
def test_current_central_verifier_owns_ordinary_auth(s44_central_status_boundary, projection_contract_audit):
    """ADR-0061 AD19: observe normal session decisions independently of the narrow reader."""
    row = s44_central_status_boundary
    assert row["active"] == {"Status": 200, "Error": None}
    for name in ("anonymousSession", "inactiveSession"):
        response = row[name]
        assert response["status"] == 401 and response["error"] == "authentication_required"
        assert response["account"] is response["home"] is None
    assert row["session"]["account"] == row["owner"]
    assert row["admittedWrites"] == [[row["target"], 1]]
    lifecycle = _read_s29_s44_owned_boundaries(
        "R13OrdinaryCurrentAuthentication.PriorSyntheticAuthorizationIsRevokedWhileLocalProjectionRemains",
        "S206_R13_OWNED_AUTHENTICATION:",
    )
    assert lifecycle == {
        "valid": 200, "missing": 401, "revoked": 401, "current": 200,
        "oldVerifierRejected": True, "retainedEligibleProjection": True, "sameServerOwner": True,
    }
    [reader] = _s5_projection_dependencies(projection_contract_audit)
    assert not reader["convertibleToCentralAuthority"]
    assert not reader["publicProtectedOperationNames"] and not reader["publicBroadTypes"]
    assert set(projection_contract_audit["projectionFields"]) == {
        "AccountId", "HomeNodeId", "IsEnabled", "AuthorityRevision",
    }


@pytest.mark.cer_assertion(
    "S206_VERIFIED_CONTEXT_AND_READER_EXPORT_ONLY_MINIMAL_CURRENT_IDENTITY_BOUNDARY",
    "S206_VERIFIED_CONTEXT_AND_READER_EXPORT_ONLY_MINIMAL_CURRENT_IDENTITY_DECISION",
)
def test_verified_context_and_reader_export_only_minimal_current_identity(
    s44_central_status_boundary, projection_contract_audit
):
    """ADR-0061 AD14/19: compare one verified tuple before and after a stale-projection condition."""
    row = s44_central_status_boundary
    [reader] = _s5_projection_dependencies(projection_contract_audit)
    assert reader["registeredAsDistinctService"] and reader["isSealed"]
    assert not reader["publicProtectedOperationNames"] and not reader["publicBroadTypes"]
    assert set(projection_contract_audit["projectionFields"]) == {
        "AccountId", "HomeNodeId", "IsEnabled", "AuthorityRevision",
    }
    assert row["session"]["account"] == row["owner"]
    assert row["originalProjection"][:3] == [row["owner"], row["nodeId"], 1]
    assert row["originalProjection"] in row["before"]["projections"]
    assert row["unavailableSession"]["status"] == 409 and row["unavailableSession"]["account"] is None
    assert row["anonymousSession"]["status"] == 401 and row["anonymousSession"]["account"] is None
    assert row["restoredSession"] == row["session"]


@pytest.mark.cer_assertion(
    "S206_CENTRAL_AUTH_PRECEDES_HOME_ROLES_AND_ENDPOINT_LABELS_BOUNDARY",
    "S206_CENTRAL_AUTH_PRECEDES_HOME_ROLES_AND_ENDPOINT_LABELS_DECISION",
)
def test_central_auth_precedes_home_roles_and_endpoint_labels(s44_central_status_boundary):
    """ADR-0061 AD19: observe current identity resolution across ordinary client labels."""
    row = s44_central_status_boundary
    assert row["session"] == row["labelledSession"]
    assert row["session"]["account"] == row["owner"]
    assert row["session"]["home"] == row["session"]["node"] == row["nodeId"]
    assert row["session"]["role"] == "user" and row["before"]["roles"] == ["entry"]
    for name in ("inactiveSession", "anonymousSession"):
        response = row[name]
        assert response["status"] == 401 and response["error"] == "authentication_required"
        assert not response["ownershipFields"] and not response["endpointFields"]

    program = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    middleware = program.split("var identity = await ResolveIdentityAsync(context, adminAccountId);", 1)[1]
    assert middleware.index("PhaseAAuth.AuthFailureCode") < middleware.index("!options.ProductionRoleEnabled")


@pytest.mark.cer_assertion(
    "S206_EXISTING_CENTRAL_VERIFIER_ISSUES_ONLY_VERIFIED_REQUEST_CONTEXT_BOUNDARY",
    "S206_EXISTING_CENTRAL_VERIFIER_ISSUES_ONLY_VERIFIED_REQUEST_CONTEXT_DECISION",
)
def test_existing_central_verifier_issues_only_verified_request_context(
    s44_central_status_boundary, projection_contract_audit
):
    """ADR-0061 AD14/19: pair existing request-context provenance with scoped HTTP observations."""
    row = s44_central_status_boundary
    assert row["session"]["account"] == row["originalProjection"][0] == row["owner"]
    assert row["session"]["home"] == row["originalProjection"][1] == row["nodeId"]
    assert row["session"]["status"] == 200 and row["anonymousSession"]["status"] == 401
    assert row["inactiveSession"]["status"] == 401 and row["unavailableSession"]["status"] == 409
    for name in ("session", "anonymousSession", "unavailableSession", "inactiveSession"):
        assert not row[name]["privateMarkerPresent"]
    [reader] = _s5_projection_dependencies(projection_contract_audit)
    assert reader["registeredAsDistinctService"] and not reader["publicBroadTypes"]
    assert not reader["convertibleToCentralAuthority"] and not reader["publicProtectedOperationNames"]

    program = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    resolver = program.split("static async Task<AccountIdentity?> ResolveIdentityAsync(", 1)[1].split("\n}", 1)[0]
    context = program.split("static RequestContext CurrentRequestContext(", 1)[1].split("\n}", 1)[0]
    assert "store.ResolveAccountByTokenHashAsync(PhaseAAuth.HashTokenForStorage(token)" in resolver
    assert "var identity = CurrentIdentity(context);" in context
    assert "RequestContext.FromIdentity(identity, identity.AccountId," in context


def _s44_current_writer_graph(report):
    project = next(s for s in report["ordinarySurfaces"] if s["name"] == "NodeProjectMetadata")
    [projection] = _s5_projection_dependencies(report)
    for surface in (project, projection):
        assert surface["registeredAsDistinctService"] and surface["isSealed"]
        assert not surface["convertibleToCentralAuthority"]
        assert not surface["publicBroadTypes"] and not surface["publicProtectedOperationNames"]
    assert all("NodeProjectMetadata" in row["parameterTypes"] and not row["broadDependencies"]
               for row in _s5_owned_production_graph(report))
    assert report["centralStoreRegistered"]
    assert {"CreateUserAccountAsync", "RotateUserTokenAsync"} <= set(report["centralControlMembers"])
    assert not any(("home" in name.casefold() or "password" in name.casefold()) and name.casefold().startswith(("set", "update", "replace", "rotate", "assign"))
                   for name in report["publicProjectOperations"])
    facts = _s44_frozen_projection_observations()
    assert report["assemblySha256"] == facts["projection"]["assembly"]
    _s44_assert_current_writer_matrix(facts, {project["name"], projection["name"]})
    return project, projection


@pytest.mark.cer_assertion(
    "S206_PRODUCTION_COMPOSITION_EXPOSES_NO_CENTRAL_ACCOUNT_WRITER_BOUNDARY",
    "S206_PRODUCTION_COMPOSITION_EXPOSES_NO_CENTRAL_ACCOUNT_WRITER_DECISION",
)
def test_production_composition_exposes_no_central_account_writer(
    projection_contract_audit, s44_central_status_boundary, s57_local_authority,
):
    """Inspect bound production consumers and observe rejection of ineligible persisted ownership."""
    _s44_current_writer_graph(projection_contract_audit)
    row = s44_central_status_boundary
    assert row["allowed"] == 200 and row["admittedWrites"] == [[row["target"], 1]]
    assert row["denied"] == 403 and row["initialWrites"] == row["deniedWrites"] == []
    assert row["before"] == row["after"]

    states = {state["name"]: state for state in s57_local_authority["variants"]}
    assert states["matching"]["callbacks"] == 1 and not states["matching"]["rejected"]
    assert states["different"]["resolved"] is None and states["different"]["rejected"]
    assert states["different"]["callbacks"] == 0 and states["different"]["before"] == states["different"]["after"]


@pytest.mark.cer_assertion(
    "S206_BOTH_LOCAL_ROLES_LACK_CENTRAL_WRITER_CAPABILITY_BOUNDARY",
    "S206_BOTH_LOCAL_ROLES_LACK_CENTRAL_WRITER_CAPABILITY_DECISION",
)
def test_both_local_roles_lack_central_writer_capability(projection_contract_audit, s44_central_status_boundary):
    """Compare the two bound read scopes with the legitimate central control."""
    project, projection = _s44_current_writer_graph(projection_contract_audit)
    assert project["name"] != projection["name"]
    row = s44_central_status_boundary
    assert row["before"]["role"] == "user"
    assert row["before"]["accounts"] == row["after"]["accounts"]
    assert row["before"]["projections"] == row["after"]["projections"]
    assert row["before"]["projects"] == row["after"]["projects"]
    assert row["denied"] == 403 and row["deniedProjections"] == row["deniedWrites"] == []
    assert row["allowed"] == 200 and row["admittedWrites"] == [[row["target"], 1]]


@pytest.mark.cer_assertion(
    "S206_EXISTING_CENTRAL_SCOPE_KEEPS_SOLE_WRITER_AND_CURRENT_VERIFIER_BOUNDARY",
    "S206_EXISTING_CENTRAL_SCOPE_KEEPS_SOLE_WRITER_AND_CURRENT_VERIFIER_DECISION",
)
def test_existing_central_scope_keeps_sole_writer_and_current_verifier(
    projection_contract_audit, s44_central_status_boundary, s36_policy,
):
    """Compare the current central decision with retained local projection and admitted effects."""
    _s44_current_writer_graph(projection_contract_audit)
    row = s44_central_status_boundary
    assert row["active"] == {"Status": 200, "Error": None}
    assert row["inactive"] == row["missing"] == {"Status": 401, "Error": "authentication_required"}
    assert row["denied"] == 403 and row["before"] == row["after"]
    assert row["allowed"] == 200 and row["admittedWrites"] == [[row["target"], 1]]

    states = {item["name"]: item for item in s36_policy["rows"]}
    assert states["verified"]["callbacks"] == 1 and states["verified"]["executionDenial"] is None
    for state in ("disabled", "revoked"):
        item = states[state]
        assert item["projectionEnabled"] and item["executionDenial"] and not item["callbacks"]
        assert item["retainedLock"] == states["verified"]["retainedLock"]


@pytest.mark.cer_assertion(
    "S206_UNRECOGNIZED_USER_DATA_CANNOT_AUTHORIZE_PROTECTED_OWNER_BOUNDARY",
    "S206_UNRECOGNIZED_USER_DATA_CANNOT_AUTHORIZE_PROTECTED_OWNER_DECISION",
)
def test_unrecognized_user_data_cannot_authorize_protected_owner(s5_project_description_audit):
    """ADR-0061 AD15/20: observe ordinary parsing warnings and unchanged protected configuration."""
    rows = s5_project_description_audit
    assert set(rows) == {"baseline", "node", "port", "config"}
    assert _s5_stable_project_authority(rows)
    assert not rows["baseline"]["warnings"]
    for name, field in (("node", "node_id"), ("port", "app_bind_url"), ("config", "configuration")):
        assert f"unknown_key:{field}" in rows[name]["warnings"]
        assert not rows[name]["ordinaryProjectEligible"]


@pytest.mark.cer_assertion(
    "S206_SERVER_IDENTITY_REMAINS_THE_OWNER_SOURCE_CONTROL",
    "S206_SERVER_IDENTITY_REMAINS_THE_OWNER_SOURCE_RESULT",
)
def test_server_identity_remains_the_owner_source(s44_central_status_boundary, s5_project_description_audit):
    """ADR-0061 AD15/19: pair actual protected rows with ordinary client labels and project data."""
    row = s44_central_status_boundary
    assert row["session"] == row["labelledSession"]
    assert row["session"]["account"] == row["owner"]
    assert row["session"]["home"] == row["session"]["node"] == row["nodeId"]
    assert row["before"]["projects"] == row["after"]["projects"] == [
        ["s44-ordinary-project", row["owner"], row["nodeId"]],
    ]
    assert row["before"]["accounts"] == row["after"]["accounts"]
    assert _s5_stable_project_authority(s5_project_description_audit)


@pytest.mark.cer_assertion(
    "S206_PRODUCTION_MINIMAL_PROJECTION_HAS_NO_CENTRAL_IDENTITY_WRITER_BOUNDARY",
    "S206_PRODUCTION_MINIMAL_PROJECTION_HAS_NO_CENTRAL_IDENTITY_WRITER_DECISION",
)
def test_production_minimal_projection_has_no_central_identity_writer(
    projection_contract_audit, s44_central_status_boundary,
):
    """ADR-0061 AD14/19: compare the bound reader with ordinary central authority."""
    _, reader = _s44_current_writer_graph(projection_contract_audit)
    assert reader["name"] in projection_contract_audit["routeProjectionDependencies"]
    assert set(projection_contract_audit["projectionFields"]) == {
        "AccountId", "HomeNodeId", "IsEnabled", "AuthorityRevision",
    }
    row = s44_central_status_boundary
    assert row["session"]["account"] == row["owner"]
    assert row["session"]["home"] == row["session"]["node"] == row["nodeId"]
    assert row["ordinaryDiagnostic"]["status"] == 403 and row["diagnostic"]["status"] == 200
    assert row["before"]["accounts"] == row["after"]["accounts"]
    assert row["before"]["projections"] == row["after"]["projections"]


@pytest.mark.cer_assertion(
    "S206_SELF_READBACK_COMES_ONLY_FROM_CURRENT_VERIFIED_IDENTITY_BOUNDARY",
    "S206_SELF_READBACK_COMES_ONLY_FROM_CURRENT_VERIFIED_IDENTITY_DECISION",
)
def test_self_readback_comes_only_from_current_verified_identity(s44_central_status_boundary):
    """ADR-0061 AD19/23: read the verified synthetic self and safe unavailable response."""
    row = s44_central_status_boundary
    verified, labelled = row["session"], row["labelledSession"]
    assert verified == labelled == row["restoredSession"]
    assert verified["status"] == 200 and verified["account"] == row["owner"]
    assert verified["home"] == verified["node"] == row["nodeId"]
    unavailable = row["unavailableSession"]
    assert unavailable["status"] == 409 and unavailable["code"] == "node_binding_unavailable"
    assert unavailable["account"] is unavailable["home"] is unavailable["node"] is None
    assert unavailable["endpointFields"] == [] and unavailable["detailFields"] == ["operation"]

@pytest.mark.cer_assertion(
    "S206_ORIGINAL_AUTHORITY_REQUIRES_CURRENT_ROLE_HOME_AND_PHYSICAL_NODE_BOUNDARY",
    "S206_ORIGINAL_AUTHORITY_REQUIRES_CURRENT_ROLE_HOME_AND_PHYSICAL_NODE_DECISION",
)
def test_original_authority_requires_current_role_home_and_physical_node(s36_policy):
    """ADR-0061 AD19/20: compare ordinary eligibility with independently changed role, home, or node."""
    rows = {result["name"]: result for result in s36_policy["rows"]}
    eligible = rows["verified"]
    assert eligible["executionDenial"] is None and eligible["callbacks"] == 1
    for variant in ("entry", "home", "node"):
        decision = rows[variant]
        assert decision["executionDenial"] and decision["callbacks"] == 0
        assert decision["retainedLock"] == eligible["retainedLock"] == s36_policy["secondRun"]


def _s44_transport_contract(source):
    start = source.index("    public static string HashTokenForStorage(")
    transport = source.index("    private static string? ReadToken(", start)
    finish = source.index("\n    }", transport) + len("\n    }")
    return source[start:finish]


@pytest.mark.cer_assertion(
    "S206_NORMAL_AUTH_OWNS_VERIFIED_CONTEXT_AND_UNCHANGED_TRANSPORT_BOUNDARY",
    "S206_NORMAL_AUTH_OWNS_VERIFIED_CONTEXT_AND_UNCHANGED_TRANSPORT_DECISION",
)
def test_normal_auth_owns_verified_context_and_unchanged_transport(s44_central_status_boundary):
    """ADR-0061 AD14/19/23: observe current identity and the preserved transport/hash contract."""
    row = s44_central_status_boundary
    assert row["active"] == {"Status": 200, "Error": None}
    assert row["session"] == row["labelledSession"] == row["restoredSession"]
    assert row["session"]["account"] == row["owner"]
    assert row["session"]["home"] == row["session"]["node"] == row["nodeId"]
    assert row["anonymousSession"]["status"] == 401 and row["anonymousSession"]["account"] is None

    import subprocess

    path = "PhaseA.Platform/Security/PhaseAAuth.cs"
    baseline = subprocess.run(
        ["git", "show", f"4cabe16027bef1d474d89a4180fa31606f3f0520:{path}"],
        shell=False, check=True, capture_output=True, encoding="utf-8", timeout=5,
    ).stdout
    assert _s44_transport_contract(Path(path).read_text(encoding="utf-8")) == _s44_transport_contract(baseline)


def _read_s29_s44_owned_boundaries(test_case, marker):
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s206-owned-readback-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = f"PhaseA.Platform.Tests.NodeIdentity.{test_case}"
    process = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=150, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    return read_observations(process, results, method, marker)


@pytest.mark.cer_assertion(
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_BOUNDARY",
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_DECISION",
)
def test_four_owned_entry_surfaces_report_matching_boundary_evidence(tmp_path):
    """ADR-0061 AD19/20: Read the retained Windows results for each original product entry."""
    from test_node_authority import test_four_owned_entry_surfaces_report_matching_boundary_evidence as verify

    verify(tmp_path)



@pytest.mark.cer_assertion(
    "S206_TRUSTED_WRITER_KEEPS_SOLE_DISPOSABLE_STORE_CAPABILITY_BOUNDARY",
    "S206_TRUSTED_WRITER_KEEPS_SOLE_DISPOSABLE_STORE_CAPABILITY_DECISION",
)
def test_trusted_writer_keeps_sole_disposable_store_capability(projection_contract_audit):
    """ADR-0061 AD14/17: verify committed central duties and the restrictions on ordinary readers."""
    _s44_current_writer_graph(projection_contract_audit)
    row = _read_s29_s44_owned_boundaries(
        "R13TrustedAccountControls.ExistingCentralServiceCommitsTheOwnedAccountLifecycle",
        "S206_R13_TRUSTED_ACCOUNT_CONTROLS:",
    )
    assert row == {
        "creationCommitted": True, "homeAssigned": True, "disabledReadback": True,
        "activatedReadback": True, "homeRetained": True, "revisionAdvanced": True,
        "independentCommittedSuccess": True,
    }



@pytest.mark.cer_assertion(
    "S206_PROTECTED_ACCOUNT_DUTIES_ARE_OWNED_ONLY_BY_EXISTING_CENTRAL_SCOPE_BOUNDARY",
    "S206_PROTECTED_ACCOUNT_DUTIES_ARE_OWNED_ONLY_BY_EXISTING_CENTRAL_SCOPE_DECISION",
)
def test_protected_account_duties_are_owned_only_by_existing_central_scope(
    projection_contract_audit, s44_central_status_boundary,
):
    """ADR-0061 AD14/17: compare protected central operations with ordinary read-only scopes."""
    project, projection = _s44_current_writer_graph(projection_contract_audit)
    members = set(projection_contract_audit["centralControlMembers"])
    boundary = (
        project["name"] == "NodeProjectMetadata" and projection["name"] == "NodeAccountProjectionReader"
        and {"CreateUserAccountAsync", "RotateUserTokenAsync"} <= members
        and set(projection_contract_audit["projectionFields"])
        == {"AccountId", "HomeNodeId", "IsEnabled", "AuthorityRevision"}
    )
    actual = s44_central_status_boundary
    central = _read_s29_s44_owned_boundaries(
        "R13TrustedAccountControls.ExistingCentralServiceCommitsTheOwnedAccountLifecycle",
        "S206_R13_TRUSTED_ACCOUNT_CONTROLS:",
    )
    decision = (
        actual["active"] == {"Status": 200, "Error": None}
        and actual["inactive"] == {"Status": 401, "Error": "authentication_required"}
        and actual["denied"] == 403 and actual["initialWrites"] == actual["deniedWrites"] == []
        and actual["deniedProjections"] == [] and actual["before"] == actual["after"]
        and actual["allowed"] == 200 and actual["admittedWrites"] == [[actual["target"], 1]]
        and central["creationCommitted"] and central["homeAssigned"] and central["homeRetained"]
        and central["disabledReadback"] and central["activatedReadback"]
        and central["revisionAdvanced"] and central["independentCommittedSuccess"]
    )
    if not boundary or not decision:
        print("FAILURE_ID:S206_PROTECTED_ACCOUNT_DUTIES_ARE_OWNED_ONLY_BY_EXISTING_CENTRAL_SCOPE")
    assert boundary
    assert decision


@pytest.mark.cer_assertion(
    "S206_TRUSTED_COMPOSITION_EXCLUSIVELY_OWNS_CENTRAL_AUTHORITY_BOUNDARY",
    "S206_TRUSTED_COMPOSITION_EXCLUSIVELY_OWNS_CENTRAL_AUTHORITY_DECISION",
)
def test_trusted_composition_exclusively_owns_central_authority(projection_contract_audit):
    """ADR-0061 AD14/20/25: compare composition with independently observed queue admission."""
    import re

    project, projection = _s44_current_writer_graph(projection_contract_audit)
    program = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    notice_roles = dict(re.findall(
        r"if\s*\(options\.(EntryRoleEnabled|ProductionRoleEnabled)\)\s*"
        r"builder\.Services\.AddSingleton<(CentralNoticePublisher|NodeNoticeReader)>",
        program,
    ))
    boundary = (
        notice_roles == {"EntryRoleEnabled": "CentralNoticePublisher", "ProductionRoleEnabled": "NodeNoticeReader"}
        and program.count("AddSingleton<CentralNoticePublisher>") == program.count("AddSingleton<NodeNoticeReader>") == 1
        and program.count("CreateNoticePublisher()") == program.count("CreateNoticeReader()") == 1
        and project["name"] == "NodeProjectMetadata" and projection["name"] == "NodeAccountProjectionReader"
    )
    entry = _read_s29_s44_owned_boundaries(
        "NodeRoleClosureTests.S24EntryOnlyCompositionObservations",
        "S206_S24_ENTRY_COMPOSITION:",
    )
    queue = _read_s29_s44_owned_boundaries(
        "NodeRoleClosureTests.S24DirectQueueAdmissionUsesCurrentRole",
        "S206_S24_QUEUE_ROLE:",
    )
    decision = (
        entry["entryRole"] and entry["health"] == 200
        and {"HeavyRunnerQueueService", "ProjectCreationService"} <= set(entry["checkedProductionTypes"])
        and not entry["registered"] and not entry["registeredKeyed"] and not entry["productionRecoveryRegistered"]
        and queue["entryDenials"] == queue["ordinaryControlAdmissions"] == 4
        and queue["entryCallbacks"] == 0 and queue["ordinaryControlCallbacks"] == 2
    )
    if not boundary or not decision:
        print("FAILURE_ID:S206_TRUSTED_COMPOSITION_EXCLUSIVELY_OWNS_CENTRAL_AUTHORITY")
    assert boundary
    assert decision



@pytest.mark.cer_assertion(
    "S206_AUTH_READ_AND_ROUTE_USE_THE_CURRENT_ALLOWED_ENTRY_SCOPE_BOUNDARY",
    "S206_AUTH_READ_AND_ROUTE_USE_THE_CURRENT_ALLOWED_ENTRY_SCOPE_DECISION",
)
def test_auth_read_and_route_use_the_current_allowed_entry_scope(s44_central_status_boundary):
    """ADR-0061 AD17/19: bind the ordinary entry responses to the current verifier."""
    row = s44_central_status_boundary
    for key in ("session", "labelledSession", "anonymousSession", "inactiveSession",
                "unavailableSession", "diagnostic", "ordinaryDiagnostic"):
        _assert_s44_private_http_response(row[key])

    source = (Path(__file__).resolve().parents[2] / "PhaseA.Platform/Program.cs").read_text(encoding="utf-8-sig")
    verifier = source.split("static async Task<AccountIdentity?> ResolveIdentityAsync(", 1)[1].split("\n}", 1)[0]
    context = source.split("static RequestContext CurrentRequestContext(", 1)[1].split("\n}", 1)[0]
    session = source.split('app.MapGet("/api/session",', 1)[1].split("\n});", 1)[0]
    admin = source.split('app.MapGet("/api/admin/node-binding",', 1)[1].split("\n});", 1)[0]
    boundary = (
        "PhaseAAuth.ReadBearerOrHeaderToken(context.Request)" in verifier
        and "await store.ResolveAccountByTokenHashAsync(" in verifier
        and "var identity = CurrentIdentity(context);" in context
        and "RequestContext.FromIdentity(identity, identity.AccountId," in context
        and "GetCurrentNodeProjectionAsync(CurrentRequestContext(context)" in session
        and "RejectNonAdministrator(context)" in admin
        and "ReadPersistedNodeBindingAsync(cancellationToken)" in admin
    )
    owner = row["session"]
    ordinary = row["ordinaryDiagnostic"]
    rejected = row["unavailableSession"]
    decision = (
        owner["status"] == 200 and owner["role"] == "user" and owner["account"] == row["owner"]
        and owner["home"] == owner["node"] == row["nodeId"] and row["before"]["roles"] == ["entry"]
        and owner == row["labelledSession"] == row["restoredSession"]
        and row["anonymousSession"]["status"] == row["inactiveSession"]["status"] == 401
        and row["anonymousSession"]["error"] == row["inactiveSession"]["error"] == "authentication_required"
        and rejected["status"] == 409 and rejected["code"] == "node_binding_unavailable"
        and rejected["account"] is rejected["home"] is None
        and row["diagnostic"]["status"] == 200 and row["diagnostic"]["node"] == row["nodeId"]
        and ordinary["status"] == 403 and ordinary["error"] == "admin_required" and ordinary["node"] is None
        and row["before"] == row["after"] and row["initialWrites"] == row["deniedWrites"] == []
        and row["allowed"] == 200 and row["admittedWrites"] == [[row["target"], 1]]
    )
    if not boundary or not decision:
        print("FAILURE_ID:S206_AUTH_READ_AND_ROUTE_USE_THE_CURRENT_ALLOWED_ENTRY_SCOPE")
    assert boundary
    assert decision


@pytest.mark.cer_assertion(
    "S206_CACHE_CANNOT_REPLACE_SYNCHRONOUS_CURRENT_AUTH_BOUNDARY",
    "S206_CACHE_CANNOT_REPLACE_SYNCHRONOUS_CURRENT_AUTH_DECISION",
)
def test_cache_cannot_replace_synchronous_current_auth(s44_central_status_boundary, s36_policy):
    """ADR-0061 AD17/19: the sensitive guard verifies the current account for each call."""
    base = Path(__file__).resolve().parents[2]
    store = (base / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8-sig")
    guard = store.split("private long DemandCurrentNodeOperationCore(", 1)[1].split("\n    }", 1)[0]
    verifier = store.split("private AccountSnapshot? ReadCurrentAccountForAuthorization(", 1)[1].split("\n    }", 1)[0]
    contract = (base / "docs/requirements/s2-06/windows-vdd-input-read-roles.md").read_text(encoding="utf-8-sig")
    boundary = (
        guard.index("ReadCurrentAccountForAuthorization(context.CredentialId)") < guard.index("command.ExecuteScalar()")
        and "new SqliteConnection(_connectionString)" in verifier and "command.ExecuteReader()" in verifier
        and "token_hash=$credential AND is_disabled=0" in verifier
        and "valid_until_utc IS NULL OR valid_until_utc>$now" in verifier
        and "inherited maximum cache ceiling remains, S2-06 sensitive checks are synchronous" in contract
    )
    queue = {case["name"]: case for case in s36_policy["rows"]}
    verified = queue["verified"]
    authority = s44_central_status_boundary
    decision = (
        authority["active"] == {"Status": 200, "Error": None}
        and authority["inactive"] == authority["missing"] == {"Status": 401, "Error": "authentication_required"}
        and verified["executionDenial"] is None and verified["callbacks"] == 1
        and all(
            queue[label]["projectionEnabled"]
            and queue[label]["executionDenial"] == "current_account_required"
            and queue[label]["callbacks"] == 0
            and queue[label]["retainedLock"] == verified["retainedLock"]
            for label in ("disabled", "revoked")
        )
    )
    if not boundary or not decision:
        print("FAILURE_ID:S206_CACHE_CANNOT_REPLACE_SYNCHRONOUS_CURRENT_AUTH")
    assert boundary
    assert decision



@pytest.mark.cer_assertion(
    "S206_ALL_PHYSICAL_BINDINGS_BEFORE_PROJECT_READ_CONTROL",
    "S206_ALL_PHYSICAL_BINDINGS_BEFORE_PROJECT_READ_RESULT",
)
def test_all_physical_bindings_before_project_read(s44_ordinary_queue_admission):
    """ADR-0061 AD19: isolate the local read controls from ordinary execution counts."""
    observed = s44_ordinary_queue_admission
    rows = {row["label"]: row for row in observed}
    local, other = "s44-queue-local", "s44-queue-other"
    rejected = {
        "home": (other, local, local, "current_node_authority_required"),
        "project": (local, other, local, "project_ownership_mismatch"),
        "actual": (local, local, other, "node_binding_unavailable"),
    }
    assert len(observed) == len(rows) == 4 and set(rows) == {"matched", *rejected}
    matched = rows["matched"]
    allowed = (
        (matched["home"], matched["projectNode"], matched["actualNode"]) == (local, local, local)
        and matched["denial"] is None and matched["reads"] == 1
        and matched["returned"] == "local:Owned queue test content"
    )
    blocked = all(
        (rows[label]["home"], rows[label]["projectNode"], rows[label]["actualNode"], rows[label]["denial"]) == scope
        and rows[label]["reads"] == rows[label]["executions"] == rows[label]["admitted"] == 0
        and rows[label]["returned"] is None
        for label, scope in rejected.items()
    )
    if not (allowed and blocked and all(row["unchanged"] and row["serviceRequests"] == 0 for row in observed)):
        print("FAILURE_ID:S206_ALL_PHYSICAL_BINDINGS_BEFORE_PROJECT_READ")
    assert allowed and blocked
    assert all(row["unchanged"] and row["serviceRequests"] == 0 for row in observed)


@pytest.mark.cer_assertion(
    "S206_PHYSICAL_HOME_CHECK_PRECEDES_LOCAL_WRITE_CONTROL",
    "S206_PHYSICAL_HOME_CHECK_PRECEDES_LOCAL_WRITE_RESULT",
)
def test_physical_home_check_precedes_local_write():
    """ADR-0061 AD19: an owned write observes fresh physical bindings."""
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    scratch = Path(mkdtemp(prefix="s92-local-write-", dir=root / "logs"))
    results = scratch / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.PhaseB.S92LocalWorkspaceEvidenceTests.LocalWriteUsesCurrentPhysicalBinding"
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={method}", "--logger", "trx", "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch)},
    )
    observed = read_observations(completed, results, method, "S206_S92_LOCAL_WRITE:")
    rows = {row["label"]: row for row in observed}
    local, alternate = "s92-local", "s92-independent"
    original = b"ordinary original bytes".hex().upper()
    replacement = b"ordinary replacement bytes".hex().upper()
    rejected = {
        "home": (alternate, local, local, "current_node_authority_required"),
        "project": (local, alternate, local, "project_ownership_mismatch"),
        "actual": (local, local, alternate, "node_binding_unavailable"),
    }
    assert len(observed) == len(rows) == 4 and set(rows) == {"matched", *rejected}
    matched = rows["matched"]
    control = (
        (matched["home"], matched["projectNode"], matched["actualNode"]) == (local, local, local)
        and matched["denial"] is None and matched["admissions"] == 1
        and matched["reads"] == matched["writes"] == matched["executions"] == 1
        and matched["returned"] == matched["before"] == original and matched["after"] == replacement
    )
    denied = all(
        (rows[label]["home"], rows[label]["projectNode"], rows[label]["actualNode"], rows[label]["denial"]) == binding
        and rows[label]["admissions"] == rows[label]["reads"] == rows[label]["writes"] == rows[label]["executions"] == 0
        and rows[label]["returned"] is None and rows[label]["before"] == rows[label]["after"] == original
        for label, binding in rejected.items()
    )
    no_remote_calls = all(row["remoteCalls"] == 0 for row in observed)
    if not (control and denied and no_remote_calls):
        print("FAILURE_ID:S206_PHYSICAL_HOME_CHECK_PRECEDES_LOCAL_WRITE")
    assert control, matched
    assert denied and no_remote_calls, rows


def _s92_owned_workspace_observations(case_name, prefix):
    import os
    import subprocess
    from tempfile import mkdtemp

    from trx_support import read_observations

    root = Path(__file__).resolve().parents[2]
    owned = Path(mkdtemp(prefix="s92-current-authority-", dir=root / "logs"))
    results = owned / "results"
    results.mkdir()
    method = "PhaseA.Platform.Tests.PhaseB.S92LocalWorkspaceEvidenceTests." + case_name
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=" + method, "--logger", "trx",
         "--results-directory", str(results)],
        cwd=root, shell=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180, env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(owned)},
    )
    observations = read_observations(completed, results, method, prefix)
    indexed = {row["label"]: row for row in observations}
    assert len(indexed) == len(observations)
    return indexed


@pytest.fixture(scope="module")
def s92_owned_read_observations():
    return _s92_owned_workspace_observations(
        "OwnedReadRequiresCurrentHomeAndOwner", "S206_S92_OWNED_READ:"
    )


def test_home_gate_precedes_private_content_selection(s92_owned_read_observations):
    """ADR-0061 AD19: a permitted workspace read controls the fail-closed home observations."""
    rows = s92_owned_read_observations
    assert rows["matching"] == {
        "label": "matching", "denial": None, "reads": 1, "content": "ordinary owned workspace text",
    }
    labels = {"unassigned-home", "different-home", "unconfirmed-projection"}
    assert labels <= rows.keys()
    for label in labels:
        assert rows[label] == {
            "label": label, "denial": "current_node_authority_required", "reads": 0, "content": None,
        }


def test_missing_home_or_owner_denies_before_local_read(s92_owned_read_observations):
    """ADR-0061 AD19: unresolved home, project and local-node facts prevent content reads."""
    rows = s92_owned_read_observations
    expected = {
        "unassigned-home": "current_node_authority_required",
        "unassigned-owner": "project_ownership_mismatch",
        "unknown-project": "project_ownership_mismatch",
        "unavailable-node": "node_binding_unavailable",
    }
    assert set(rows) == {"matching", "different-home", "unconfirmed-projection", *expected}
    assert rows["matching"]["reads"] == 1 and rows["matching"]["content"] == "ordinary owned workspace text"
    for label, denial in expected.items():
        assert rows[label] == {"label": label, "denial": denial, "reads": 0, "content": None}


def test_local_protected_write_compares_fresh_owner_immediately_before_commit():
    """ADR-0061 AD19/21: snapshot publication uses eligibility at the commit check."""
    rows = _s92_owned_workspace_observations(
        "OwnedSnapshotRequiresCurrentAuthorityAtCommit", "S206_S92_OWNED_COMMIT:"
    )
    expected = {
        "role-closed": "production_role_disabled",
        "account-disabled": "current_account_required",
        "projection-unavailable": "current_node_authority_required",
        "projection-home-changed": "current_node_authority_required",
        "node-unavailable": "node_binding_unavailable",
        "workspace-changed": "current_workspace_binding_required",
    }
    assert set(rows) == {"matching", *expected}
    assert rows["matching"] == {
        "label": "matching", "checks": 2, "denial": None, "returned": "s92-commit-control",
        "published": 1, "manifests": 2, "sourceUnchanged": True,
    }
    for label, denial in expected.items():
        assert rows[label] == {
            "label": label, "checks": 2, "denial": denial, "returned": None,
            "published": 0, "manifests": 0, "sourceUnchanged": True,
        }


@pytest.mark.cer_assertion(
    "S206_LOCAL_ACTUAL_HOME_GUARDS_ALL_NAMED_RESOURCE_CLASS_DECISIONS_BOUNDARY",
    "S206_LOCAL_ACTUAL_HOME_GUARDS_ALL_NAMED_RESOURCE_CLASS_DECISIONS_DECISION",
)
def test_local_actual_home_guards_all_named_resource_class_decisions(tmp_path):
    """ADR-0061 AD19/20: Run the existing S29 verification for this acceptance."""
    from test_node_authority import test_local_actual_home_guards_all_named_resource_class_decisions as verify

    verify(tmp_path)


# ADR-0061 AD19: bind the actual local decisions and the native product route observations separately.
@pytest.fixture(scope="module")
def s44_q7_authority_witness():
    import hashlib
    import json
    import xml.etree.ElementTree as xml

    root = Path(__file__).resolve().parents[2]
    expected = "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    candidate = root / "PhaseA.Platform.Tests/bin/Debug/net8.0/PhaseA.Platform.dll"
    assert hashlib.sha256(candidate.read_bytes()).hexdigest() == expected

    def read_result(path, name):
        run = xml.parse(path)
        matches = run.findall(".//{*}UnitTestResult")
        assert len(matches) == 1
        result = matches[0]
        assert result.attrib["testName"].endswith("." + name)
        assert result.attrib["outcome"] == "Passed"
        return run, result

    def read_local(directory, trx, method):
        prefix = root / "logs/pr32-source-08/pr32-native-81e732" / directory
        read_result(prefix / "results" / trx, method)
        path = prefix / "bin/Debug/net8.0/owned-policy-fixture/owned-policy-observations.json"
        data = json.loads(path.read_bytes())
        assert data["candidateAssemblySha256"] == expected
        return data

    local = read_local("ownership-policy", "observations.trx",
                       "OwnerReferenceMustResolveInTheCurrentFixtureNodeForEachOrdinaryRole")
    queue = read_local("queue-admission", "observations.trx",
                       "InvalidOwnedMetadataIsDeniedBeforeTheLocalQueueInvokesWork")
    native_root = root / "logs/pr32-source-08/pr32-native-81e732/s44-verified/results"
    assert native_root.is_dir(), "Missing independently captured native S44 test data."

    def read_native(case):
        directory = native_root / case
        path = directory / "scope.trx"
        run, result = read_result(path, case)
        prefix = "S44_NATIVE_SCOPE:"
        rows = [json.loads(line[len(prefix):]) for line in
                (result.findtext(".//{*}StdOut") or "").splitlines() if line.startswith(prefix)]
        assert len(rows) == 1 and rows[0]["candidate"] == expected
        assert rows[0]["host"] == "CHATGPT" and rows[0]["case"] == case
        assert rows[0]["scope"] == ("disposable-entry-role-testserver" if case == "WrongRole"
                                    else "disposable-production-role-testserver")
        assert rows[0]["fixtureUnchanged"] and rows[0]["managedNetworkConnections"] == 0
        deployments = run.findall(".//{*}Deployment")
        assert len(deployments) == 1
        reports = [entry.attrib["href"] for collector in run.findall(".//{*}Collector")
                   if collector.attrib.get("uri", "").lower() == "datacollector://microsoft/coverletcodecoverage/1.0"
                   for entry in collector.findall(".//{*}A")
                   if entry.attrib.get("href", "").endswith("coverage.cobertura.xml")]
        assert len(reports) == 1
        coverage = (directory / deployments[0].attrib["runDeploymentRoot"] / "In" /
                    reports[0].replace(chr(92), "/")).resolve(strict=True)
        assert coverage.is_relative_to(directory.resolve(strict=True))
        readback = [line for cls in xml.parse(coverage).findall(".//class")
                    if cls.attrib["name"] == "PhaseA.Platform.Readback.ArtifactReadbackService"
                    and cls.attrib["filename"].replace(chr(92), "/").endswith("/ArtifactReadbackService.cs")
                    for line in cls.findall("lines/line") if line.attrib["number"] == "680"]
        assert len(readback) == 1, "Missing or ambiguous protected reader counter."
        return rows[0], int(readback[0].attrib["hits"])

    positive, positive_hits = read_native("OwnerControl")
    assert positive["status"] == 200 and positive_hits == 1
    return local, queue, {kind: read_native(kind) for kind in ("WrongAccount", "WrongHome", "WrongNode", "WrongRole")}


@pytest.mark.cer_assertion(
    "S206_INVALID_OWNERSHIP_REPORTS_UNIFORM_LOCAL_DENIAL_CONTROL",
    "S206_INVALID_OWNERSHIP_REPORTS_UNIFORM_LOCAL_DENIAL_RESULT",
)
def test_invalid_ownership_reports_uniform_local_denial(s44_q7_authority_witness):
    local, queue, native = s44_q7_authority_witness
    expected = {(role, condition) for role in ("user", "admin") for condition in ("null", "missing", "conflict")}
    for source in (local, queue):
        rows = source["observations"]
        assert source["positiveControls"] == 2 and source["ownershipPreserved"]
        assert len(rows) == len(expected)
        assert {(row["role"], row["input"]) for row in rows} == expected
        assert {row["decision"] for row in rows} == {"project_ownership_mismatch"}
    assert all(row["admissionCallbacks"] == row["workCallbacks"] == 0 for row in queue["observations"])
    assert all(hits == 0 for _, hits in native.values())


@pytest.mark.cer_assertion(
    "S206_SAFE_STATUS_HIDES_PRIVATE_EXISTENCE_IN_ALL_SCOPE_DENIALS_BOUNDARY",
    "S206_SAFE_STATUS_HIDES_PRIVATE_EXISTENCE_IN_ALL_SCOPE_DENIALS_DECISION",
)
def test_safe_status_hides_private_existence_in_all_scope_denials(s44_q7_authority_witness):
    _, _, native = s44_q7_authority_witness
    for case, (row, hits) in native.items():
        assert row["denial"] == row["absent"]
        assert row["denial"]["status"] in (403, 404), case
        assert row["denial"]["noStore"] is True
        assert row["denial"]["error"] in ("project_not_found", "artifact_not_found", "role_disabled")
        assert hits == 0, case
