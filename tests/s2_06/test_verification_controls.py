from pathlib import Path
import hashlib
import json
import pytest
from test_node_authority_cer import projection_contract_audit, s44_central_status_boundary
from test_node_configuration_cer import s5_physical_readback
from test_node_role_closure_cer import s36_policy
from test_approved_source_cer import s49_local_source

ROOT = Path(__file__).resolve().parents[2]
PINS = {
    "logs/pr32-7a1810e17/verification-controls/results.json": "54202302e21aa72456bb0a204451221a21420d8647dd1ba02aabadd35eb9eb37",
    "tests/s2_06/verification_controls/Observe.csproj": "d018f439717605217f6cba8c276914fdb3d05223bc6a1a46f1891640931da127",
    "tests/s2_06/verification_controls/Program.cs": "3830c45c42ea351a22c00d72d7db50b22083b6ab3de6d614ef5b6dced01ff1ee",
    "logs/pr32-7a1810e17/verification-controls/bin/Debug/net8.0/e_sqlite3.dll": "709f59cf73c06b03ebe6dd52645632522ec4c684558d6267f017aa46e1e3d313",
    "logs/pr32-7a1810e17/verification-controls/bin/Debug/net8.0/Microsoft.Data.Sqlite.dll": "a144bc47efacb89483747fea39bbaf7ab18db12abdf9db48d3a4a4c6f142878b",
    "logs/pr32-7a1810e17/verification-controls/bin/Debug/net8.0/PhaseA.Platform.dll": "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8",
    "logs/pr32-7a1810e17/verification-controls/bin/Debug/net8.0/PhaseA.Platform.Tests.dll": "4a2d9e958db18bbfb3021281db0d68b38f6b245723ea7e74ac469dd333c3e81f",
    "logs/pr32-7a1810e17/verification-controls/bin/Debug/net8.0/SQLitePCLRaw.batteries_v2.dll": "f3010c16f4084897717995afd708564ec55e6614a5663ab4a204ec0cfd048907",
    "logs/pr32-7a1810e17/verification-controls/bin/Debug/net8.0/SQLitePCLRaw.core.dll": "5d0107b1a835eb0470223f7256dfb5326ef5b81e322b5be8ea8041da25e0ab3d",
    "logs/pr32-7a1810e17/verification-controls/bin/Debug/net8.0/SQLitePCLRaw.provider.e_sqlite3.dll": "46ee772c3bd2458eb51db54354652a0e770d15b9b588dc19638a680806378626",
    "PhaseA.Platform/Data/PhaseAMetadataStore.cs": "57a8eee2ef445cff47d9fe357c4d826f92a402a3684a92cb00874a40e6c7f385",
    "PhaseA.Platform/Readback/ProjectAssetLibraryService.cs": "060ae61760e653ab2bfa8aa42e39a1ab88f4696e5ed700c451b04f79708552ad"
}


def _observations():
    for name, digest in PINS.items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name
    return json.loads((ROOT / next(k for k in PINS if k.endswith("/results.json"))).read_bytes())


@pytest.mark.cer_assertion("S206_EXISTING_CENTRAL_SCOPE_KEEPS_SOLE_WRITER_AND_CURRENT_VERIFIER_BOUNDARY",
                          "S206_EXISTING_CENTRAL_SCOPE_KEEPS_SOLE_WRITER_AND_CURRENT_VERIFIER_DECISION")
def test_existing_central_scope_keeps_sole_writer_and_current_verifier(projection_contract_audit,s44_central_status_boundary,s36_policy):
    from test_node_authority_cer import test_existing_central_scope_keeps_sole_writer_and_current_verifier as retained
    retained(projection_contract_audit,s44_central_status_boundary,s36_policy)
    data = _observations()
    active, other, disabled, restored = data["rows"]
    assert [r["phase"] for r in data["rows"]] == ["active","different-node","disabled","restored"]
    assert data["owner"]+"|1|1" in active["priorProjection"]
    assert all(r["priorProjection"] == active["priorProjection"] for r in data["rows"])
    assert active["current"] and restored["current"] and not disabled["current"]
    assert active["callbacks"] == restored["callbacks"] == 1 and restored["decision"] > active["decision"]
    assert disabled["denial"] == "current_account_required" and disabled["callbacks"] == 0 and disabled["decision"] is None
    source = (ROOT / "PhaseA.Platform/Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8-sig")
    body = source.split("private long DemandCurrentNodeOperationCore(",1)[1].split("private AccountSnapshot? ReadCurrentAccountForAuthorization",1)[0]
    assert body.index("ReadCurrentAccountForAuthorization(context.CredentialId)") < body.index('"current_account_required"') < body.index("JOIN account_node_projections") < body.index("return Convert.ToInt64(revision)")
    assert "WHERE token_hash=$credential AND is_disabled=0" in source.split("private AccountSnapshot? ReadCurrentAccountForAuthorization",1)[1].split("return reader.Read()",1)[0]


@pytest.mark.cer_assertion("S206_STABLE_PHYSICAL_NODE_NEVER_REPLACES_ACCOUNT_PROJECT_WORKSPACE_ID_BOUNDARY",
                          "S206_STABLE_PHYSICAL_NODE_NEVER_REPLACES_ACCOUNT_PROJECT_WORKSPACE_ID_DECISION")
def test_stable_physical_node_never_replaces_account_project_workspace_id(s5_physical_readback):
    from test_node_configuration_cer import test_stable_physical_node_never_replaces_account_project_workspace_id as retained
    retained(s5_physical_readback)
    data = _observations()
    [keys] = data["baseline"]
    node, account, home, project, placement, workspace = keys.split("|")
    assert node == home == placement == "owned-node" and account == data["owner"]
    assert workspace and len({account,project,workspace,node}) == 4
    active, other, disabled, restored = data["rows"]
    assert other["phase"] == "different-node" and other["current"] is True
    assert other["denial"] == "node_binding_unavailable" and other["callbacks"] == 0
    assert active["callbacks"] == restored["callbacks"] == 1
    assert all(r["after"] == data["baseline"] for r in data["rows"])


@pytest.mark.cer_assertion("S206_SHARED_APPROVED_BYTES_ARE_READ_ONLY_AND_PRIVATE_CATEGORIES_STAY_SCOPED_BOUNDARY",
                          "S206_SHARED_APPROVED_BYTES_ARE_READ_ONLY_AND_PRIVATE_CATEGORIES_STAY_SCOPED_DECISION")
def test_shared_approved_bytes_are_read_only_and_private_categories_stay_scoped(s49_local_source):
    from test_approved_source_cer import test_shared_approved_bytes_are_read_only_and_private_categories_stay_scoped as retained
    retained(s49_local_source)
    data = _observations()
    assert data["IsSealed"] and data["surface"] == ["CopyAsync","QueryAsync","ReadAsync","ResolveAsync"]
    source = (ROOT / "PhaseA.Platform/Readback/ProjectAssetLibraryService.cs").read_text(encoding="utf-8-sig")
    copy = source.split("Task<NodeApprovedSourceCopy> CopyAsync",1)[1]
    assert "WorkspacePathPolicy.IsUnderRoot(project.RepoPath,path)" in copy
    case = s49_local_source["sourceMatrix"]
    assert case["before"]["Reference"]["Version"] == case["secondRead"]["Reference"]["Version"]
    assert case["originalAfterUpdate"] == case["before"]["Reference"]["ContentHash"] == case["secondRead"]["ContentHash"]
