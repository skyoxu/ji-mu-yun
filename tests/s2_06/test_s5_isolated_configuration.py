from pathlib import Path
import json
import pytest
from test_node_configuration_cer import _read_frozen_s5_configuration

@pytest.mark.cer_assertion(
    "S206_EXPLICIT_PERSISTED_NODE_IDENTITY_IS_STABLE_INDEPENDENT_OF_DIAGNOSTICS_BOUNDARY",
    "S206_EXPLICIT_PERSISTED_NODE_IDENTITY_IS_STABLE_INDEPENDENT_OF_DIAGNOSTICS_DECISION",
)
def test_explicit_persisted_node_identity_is_stable_independent_of_diagnostics(tmp_path):
    """ADR-0061 AD15: compare effective startup identity, persisted binding, and logical route."""
    import hashlib
    import shutil
    import subprocess

    root = Path(__file__).resolve().parents[2]
    case = root / "logs/s5-s44-candidate/s5-q7-formal-20261206/config-identity-audit"
    for name in ("ConfigurationIdentityAudit.csproj", "Program.cs"):
        shutil.copyfile(case / name, tmp_path / name)

    def run(*args, cwd):
        process = subprocess.run(
            ["dotnet", *map(str, args)], cwd=cwd, shell=False, check=True,
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        return process.stdout

    run("build", "PhaseA.Platform/PhaseA.Platform.csproj", "--no-restore", "-v:q", "--output", tmp_path / "product-build", cwd=root)
    assert hashlib.sha256((root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll").read_bytes()).hexdigest() == "34c00d3e0f6ecc79fe67097d5dd7192733ceb9d994968f0257fc18b285287047"
    empty_feed = tmp_path / "empty-feed"
    empty_feed.mkdir()
    run("restore", "ConfigurationIdentityAudit.csproj", "--source", empty_feed, "-v:q", cwd=tmp_path)
    run("build", "ConfigurationIdentityAudit.csproj", "--no-restore", "-v:q", cwd=tmp_path)
    cases = {row["name"]: row for row in json.loads(run(
        "bin/Debug/net8.0/ConfigurationIdentityAudit.dll",
        root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll", cwd=tmp_path,
    ))}
    saved = (case / "retained-binding.json").read_bytes()
    assert hashlib.sha256(saved).hexdigest() == "1a29837bba3b9a02c09d429bf9837ef54867e7dcffd5f4380c71ea353c1e9216"
    binding = json.loads(saved)
    expected_candidate = "d4e679c0e2e2e0ed8db934280e288f8f43d4ba21ee71eb5f611278c5dc555e20"
    assert binding["candidateAssemblySha256"] == expected_candidate
    process_a = _read_frozen_s5_configuration(
        "diagnostic-labels.json", "110383b075d2616674ad1b78864da0fce38b91e82a504f7c80eccae087c62574",
    )
    process_b = _read_frozen_s5_configuration(
        "diagnostic-process.json", "fba0c41ac0feb81877c19b00c27c58694b4bd1f2eab3c22832470451543103fc",
    )
    assert process_a["digest"] == process_b["digest"] == expected_candidate
    assert process_a["fixtureSha256"] == process_b["fixtureSha256"]
    first, relabelled = process_a["observations"]
    [restarted] = process_b["observations"]
    assert first["processId"] != restarted["processId"]
    assert first["instance"] != relabelled["instance"]
    authority = first["authority"]
    fields = ("node", "login", "workbench", "content")
    allowed = ("baseline", "hostname-description", "port", "endpoint", "username", "runner-description", "instance")
    expected = ("s5-local-node", authority["login"], authority["workbench"], authority["activeContent"])
    stable = all(
        tuple(cases[name][key] for key in fields) == expected and cases[name]["rejectedField"] is None
        for name in allowed
    ) and all(row["authority"] == authority for row in (relabelled, restarted))
    required = (
        cases["missing-node"]["rejectedField"] == "PHASEA_NODE_ID"
        and cases["distinct-case-node"]["node"] != cases["baseline"]["node"]
        and authority["home"] == authority["node"] == expected[0]
        and binding["control"]["matchingReplayAccepted"]
        and binding["conflict"] == "node_binding_conflict"
        and binding["control"]["node"] == binding["retained"]["node"]
        and binding["control"]["version"] == binding["retained"]["version"] == 1
        and binding["databaseBeforeSha256"] == binding["databaseAfterSha256"]
    )
    if not (required and stable):
        print("FAILURE_ID:S206_EXPLICIT_PERSISTED_NODE_IDENTITY_IS_STABLE_INDEPENDENT_OF_DIAGNOSTICS")
    assert required and stable

