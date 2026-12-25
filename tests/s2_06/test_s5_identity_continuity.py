from pathlib import Path

import pytest


@pytest.mark.cer_assertion(
    "S206_ENDPOINT_AND_DIAGNOSTIC_CHANGES_KEEP_ALL_EXISTING_IDENTITY_BINDINGS_BOUNDARY",
    "S206_ENDPOINT_AND_DIAGNOSTIC_CHANGES_KEEP_ALL_EXISTING_IDENTITY_BINDINGS_DECISION",
)
def test_endpoint_and_diagnostic_changes_keep_all_existing_identity_bindings():
    """ADR-0061 AD15: verify an owned registration and independent setting edits."""
    import hashlib
    import json
    import zipfile

    repo = Path(__file__).resolve().parents[2]
    evidence_dir = repo / "logs/pr32-7a1810e17/s5-81e732cd1b8b"
    manifest = (evidence_dir / "owner-inputs.json").read_bytes()
    assert hashlib.sha256(manifest).hexdigest() == "205c78d22afaa0180a23df18b75bdfc63b1e32be6d4c6d7a7340fe7172a059bd"
    owner_inputs = json.loads(manifest)
    for name, digest in owner_inputs.items():
        assert hashlib.sha256((repo / name).read_bytes()).hexdigest() == digest, name
    raw = (evidence_dir / "CHATGPT-result.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (
        "c1b217a4e9b1534598489998a8b9056c976ddec1f8b219a891c6273cadf3402f"
    )
    result = json.loads(raw)
    package = evidence_dir / "s5-native-continuity-81e732cd1b8b.zip"
    assert hashlib.sha256(package.read_bytes()).hexdigest() == (
        "04301cceb5730fe3004aa2bc3743cfb4b0edd8b7f2c3e74ee08ce6fbf3bfae84"
    )
    with zipfile.ZipFile(package) as archive:
        product = archive.read("app/PhaseA.Platform.dll")
        harness = archive.read("app/PhaseA.Platform.Tests.dll")
    assert hashlib.sha256(harness).hexdigest() == (
        "6a54cad1ca4fab267a338656ed3202ee371a362b233f4abe7fc2d37e9112a865"
    )
    assert hashlib.sha256(product).hexdigest() == result["candidate"] == "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    assert result["result"] == "passed"
    assert result["native"] is True and result["machine"] == "CHATGPT"
    assert result["fixtureDatabaseUnchanged"] is True and result["cleanupVerified"] is True
    assert result["nativeRegistrations"] == 1
    assert result["runnerLaunches"] == result["serviceLaunches"] == 0
    assert result["formalQ7"] is False

    original = {
        "login": "https://login.example.invalid/start",
        "workbench": "https://workbench.example.invalid/projects",
        "content": "https://content.example.invalid/",
        "AppBindUrl": "http://127.0.0.1:18080",
        "InstanceId": "original",
    }
    edits = (
        ("baseline", None, {}),
        ("login-endpoint", "PHASEA_LOGIN_ENDPOINT", {"login": "https://next-login.example.invalid/start"}),
        ("workbench-endpoint", "PHASEA_WORKBENCH_ENDPOINT", {"workbench": "https://next-workbench.example.invalid/projects"}),
        ("content-origin", "PHASEA_ACTIVE_CONTENT_ORIGIN", {"content": "https://next-content.example.invalid/"}),
        ("port", "APP_BIND_URL", {"AppBindUrl": "http://127.0.0.1:18081"}),
        ("instance", "PHASEA_INSTANCE_ID", {"InstanceId": "next"}),
    )
    for row, (label, field, changed) in zip(result["observations"], edits, strict=True):
        assert (row["label"], row["field"]) == (label, field)
        assert {name: row[name] for name in original} == original | changed
        assert row["bindingVersion"] == 1
        assert row["stable"] is True and row["registrationVerified"] is True

