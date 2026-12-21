from pathlib import Path
from hashlib import sha256
import json
import pytest
from test_node_authority_cer import s5_project_description_audit

PINS = {
    "logs/s206-q8-125-b15/origin-b719ad5/results.json": "7b897cfb3b0b5e246f253f081001dceaa14a4eae61d569651c8927dc974738bd",
    "tests/s2_06/origin_controls/Observe.csproj": "d018f439717605217f6cba8c276914fdb3d05223bc6a1a46f1891640931da127",
    "tests/s2_06/origin_controls/Program.cs": "e8dc4907d88e0935b51a442eeb157b43c2619984ecc35a4c0aca0853f6f582df",
    "logs/s206-q8-125-b15/origin-b719ad5/bin/Debug/net8.0/e_sqlite3.dll": "709f59cf73c06b03ebe6dd52645632522ec4c684558d6267f017aa46e1e3d313",
    "logs/s206-q8-125-b15/origin-b719ad5/bin/Debug/net8.0/Microsoft.Data.Sqlite.dll": "a144bc47efacb89483747fea39bbaf7ab18db12abdf9db48d3a4a4c6f142878b",
    "logs/s206-q8-125-b15/origin-b719ad5/bin/Debug/net8.0/PhaseA.Platform.dll": "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047",
    "logs/s206-q8-125-b15/origin-b719ad5/bin/Debug/net8.0/PhaseA.Platform.Tests.dll": "610e29c751ed157122a34aad1e45cdcf621e26abba5fd0edbd54c5bb856c1936",
    "logs/s206-q8-125-b15/origin-b719ad5/bin/Debug/net8.0/SQLitePCLRaw.batteries_v2.dll": "f3010c16f4084897717995afd708564ec55e6614a5663ab4a204ec0cfd048907",
    "logs/s206-q8-125-b15/origin-b719ad5/bin/Debug/net8.0/SQLitePCLRaw.core.dll": "5d0107b1a835eb0470223f7256dfb5326ef5b81e322b5be8ea8041da25e0ab3d",
    "logs/s206-q8-125-b15/origin-b719ad5/bin/Debug/net8.0/SQLitePCLRaw.provider.e_sqlite3.dll": "46ee772c3bd2458eb51db54354652a0e770d15b9b588dc19638a680806378626"
}


@pytest.mark.cer_assertion(
    "S206_AUTHORITATIVE_METADATA_AND_CONFIG_ARE_THE_ONLY_HOME_ROLE_AND_NODE_SOURCES_BOUNDARY",
    "S206_AUTHORITATIVE_METADATA_AND_CONFIG_ARE_THE_ONLY_HOME_ROLE_AND_NODE_SOURCES_DECISION",
)
def test_authoritative_metadata_and_config_are_the_only_home_role_and_node_sources(s5_project_description_audit):
    from test_node_authority_cer import test_authoritative_metadata_and_config_are_the_only_home_role_and_node_sources as original
    original(s5_project_description_audit)
    root = Path(__file__).resolve().parents[2]
    for name, expected in PINS.items():
        assert sha256((root / name).read_bytes()).hexdigest() == expected, name
    result = json.loads((root / next(k for k in PINS if k.endswith("/results.json"))).read_bytes())
    rows = result["observations"]
    assert len(rows) == 8
    baseline = rows[0]["before"]
    assert baseline["binding"] == [baseline["NodeId"]] == ["owned-node"]
    assert baseline["roles"] == ["entry","production"]
    assert result["owner"] + "|owned-node" in baseline["homes"]
    assert baseline["projects"] == ["ordinary-project|owned-node"]
    for source in ("client","project"):
        for field,value in (("baseline",""),("nodeId","other-node"),("homeNodeId","other-home"),("enabledRoles","entry")):
            [row] = [r for r in rows if r["source"] == source and r["name"] == field]
            assert row["value"] == value and row["accepted"] == "Ordinary", (source,field)
            assert row["before"] == row["after"] == baseline, (source,field)
