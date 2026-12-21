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
    evidence_dir = repo / "logs/s206-b16/s5-0d2874cd3226"
    manifest = (evidence_dir / "owner-inputs.json").read_bytes()
    assert hashlib.sha256(manifest).hexdigest() == "ab5babfcf908194dfef593441880c24b1229eb861fef1b2329f725438fe4c9f3"
    owner_inputs = json.loads(manifest)
    for name, digest in owner_inputs.items():
        assert hashlib.sha256((repo / name).read_bytes()).hexdigest() == digest, name
    raw = (evidence_dir / "CHATGPT-result.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (
        "9aa37d8a216829a68b721f2b44e20e3bbdb768bf3e50efed60a83a92f08aa422"
    )
    result = json.loads(raw)
    package = evidence_dir / "s5-native-continuity-0d2874cd3226.zip"
    assert hashlib.sha256(package.read_bytes()).hexdigest() == (
        "c69df9c51978f6522d6090e1cb339c1ff4a8a9362da3ac6e14bd207302939fcc"
    )
    with zipfile.ZipFile(package) as archive:
        product = archive.read("app/PhaseA.Platform.dll")
        harness = archive.read("app/PhaseA.Platform.Tests.dll")
    assert hashlib.sha256(harness).hexdigest() == (
        "de1a5ebbcc030a2fd1a969a84de6435ee0bfd1671f374dd87883804ea872299b"
    )
    assert hashlib.sha256(product).hexdigest() == result["candidate"] == "0d2874cd322653a450f6ef209988c4685e60f54a349cff9ab0a554052cc1da30"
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

