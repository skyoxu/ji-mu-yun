from pathlib import Path

import pytest


@pytest.mark.cer_assertion(
    "S206_VERIFIED_EVIDENCE_NAMES_EXACT_CANDIDATE_CONSUMER_AND_RAW_OUTCOME_BOUNDARY",
    "S206_VERIFIED_EVIDENCE_NAMES_EXACT_CANDIDATE_CONSUMER_AND_RAW_OUTCOME_DECISION",
)
def test_verified_evidence_names_exact_candidate_consumer_and_raw_outcome():
    """ADR-0061: re-read exact native proof links and retained original failures."""
    import hashlib
    import json
    import subprocess

    root = Path(__file__).resolve().parents[2]
    # Check the physical test host that resolves the owned notice fixture.
    project = root / "PhaseA.Platform.Tests"
    assert (project / "obj/project.assets.json").is_file()
    target = Path(subprocess.check_output(
        ["dotnet", "msbuild", str(project / "PhaseA.Platform.Tests.csproj"), "-getProperty:TargetPath"],
        cwd=root, text=True).strip()).resolve()
    assert target == project / "bin/PR32Ready/net8.0/PhaseA.Platform.Tests.dll"
    assert target.parent.parents[3] == root and (root / "logs").is_dir()
    assert hashlib.sha256(target.read_bytes()).hexdigest() == "76cd4678715f4243d9a2a83a4336af177fca81ddb1964c2d20e5b4231bd8eb25"
    assert hashlib.sha256(target.with_name("PhaseA.Platform.dll").read_bytes()).hexdigest() == "81e732cd1b8baba422326ed4a321b121d6c0f13f8bb2bdfa12e740b9769513f8"
    # ADR-0061. The consumer moved from historical S21 to S20 in this plan.
    links = (root / "logs/pr32-7a1810e17/review-s84-lf/s20-links.v1.json").read_bytes()
    assert hashlib.sha256(links).hexdigest() == "e278a4c6e61172fc6ca1adccc07bc04fecf5c6d18500b4aa0acf779b8f6ecbdc"
    proof = json.loads(links)
    def digest(data):
        return "sha256:" + hashlib.sha256(data).hexdigest()

    def read(reference):
        path = (root / reference["path"]).resolve()
        assert path.is_relative_to(root)
        content = path.read_bytes()
        assert digest(content) == reference["sha256"], path
        return path, json.loads(content)

    _, inventory = read(proof["historical"])
    _, old_ready = read(inventory["native_pass_pairs"]["S21"]["q7"])
    _, old_terminal = read(inventory["native_pass_pairs"]["S21"]["terminal"])
    assert old_ready["slice_id"] == old_terminal["slice_id"] == "S21"
    assert old_ready["candidate_hash"] == old_terminal["candidate_hash"]
    _, plan = read(proof["plan"])
    _, context = read(proof["context"])
    _, original_failure = read(proof["originalFailure"])
    for path, expected in proof["current"].items():
        artifact = (root / path).resolve()
        assert artifact.is_relative_to(root) and digest(artifact.read_bytes()) == expected
    assert original_failure["slice_id"] == "S84" and original_failure["stage"] == "probe"
    assert original_failure["plan_hash"] == proof["plan"]["sha256"]
    assert original_failure["predicate_result"] is False and original_failure["failure_fingerprint"]
    assert proof["limits"] == ["S20 local consumer only", "S84 failed probe retained",
                               "No Windows or whole-plan result inferred"]
    ready_path, ready = read(proof["q7"])
    terminal_path, terminal = read(proof["terminal"])
    run = ready_path.parent / "run"
    descriptor_path = run / "descriptors/terminal.json"
    descriptor = json.loads(descriptor_path.read_bytes())
    raw_dir = terminal_path.parent
    process_path = raw_dir / "process-receipt.v2.json"
    process = json.loads(process_path.read_bytes())
    live_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root).decode().strip()
    consumer = "test_approved_source_cer.py::test_approval_and_copy_receipt_is_scoped_to_local_contract"
    production = terminal["production_hashes"]
    diff = subprocess.check_output(["git", "diff", "--binary", "HEAD", "--", *sorted(production)], cwd=root)
    observed = json.loads((raw_dir / "observation.v2.json").read_bytes())
    assert ready["slice_id"] == terminal["slice_id"] == context["slice_id"] == descriptor["slice_id"] == "S20"
    assert ready["plan_sha256"] == terminal["plan_hash"] == proof["plan"]["sha256"]
    assert ready["base_commit"] == proof["base_commit"] and ready["status"] == "pass"
    assert ready["predicate"] == "slice-ready" and ready["selector_identity"] == terminal["selector_identity"]
    assert ready["run_id"] == terminal["run_id"] and terminal["stage"] == "terminal"
    [scope] = [row for row in plan["slices"] if row["slice_id"] == "S20"]
    assert sorted(scope["production_owners"]) == sorted(production)
    assert descriptor["argv"] == process["argv"] and descriptor["argv"] in context["validation_commands"]
    assert observed["predicate_result"] and observed["verification_outcome"] == "pass"
    assert digest((raw_dir / "observation.v2.json").read_bytes()) == terminal["observation_sha256"]
    assert digest((raw_dir / "stderr.bin").read_bytes()) == process["stderr_sha256"]
    # ADR-0061. Keep the original chain and require a current S20 pair on the merged tree.
    assert live_head == "88a515cf50a0e41ca7ced8bcd85e7fffd8492a46"
    assert subprocess.check_output(["git", "rev-parse", "HEAD^1"], cwd=root).decode().strip() == proof["source_commit"]
    assert subprocess.check_output(["git", "rev-parse", "HEAD^2"], cwd=root).decode().strip() == "08885dcc520767fd025e5a814bd5c048654b2a80"
    now = json.loads((root / "logs/pr32-closure16/sync/r/S20/ready.json").read_bytes())
    new_plan = root / "execution-plans/2026-12-24-s2-06-pr32-witnesses16/semantic-plan-bundle.v1.json"
    assert digest(new_plan.read_bytes()) == "sha256:dc2111f23cf2f1220cb940ad55415075f52422a5e1f606fda858d233820ae2f7" == now["plan_sha256"]
    new_context = root / "execution-plans/2026-12-24-s2-06-pr32-witnesses16/agent-context/S20/agent-context.json"
    assert digest(new_context.read_bytes()) == "sha256:b27523e80f0c40b438fd95eac4c5945e114f5154503911a2ae059c3aedc7dac3"
    commands = json.loads(new_context.read_bytes())["validation_commands"]
    assert commands == context["validation_commands"]
    current_run = root / "logs/pr32-closure16/r/S20/run"
    current_raw = current_run / "canonical-evidence/terminal"
    current_path = current_raw / "stage-result.v2.json"
    assert digest(current_path.read_bytes()) == "sha256:eb04fdf3f7bee2ef22b8bf12984856b0fe4f26642906e777b5b4247560fc0deb"
    current = json.loads(current_path.read_bytes())
    assert current["plan_hash"] == now["plan_sha256"]
    assert now["source_commit"] == live_head and now["base_commit"] == "08885dcc520767fd025e5a814bd5c048654b2a80"
    assert now["predicate"] == "slice-ready" and now["status"] == "pass"
    assert now["slice_id"] == current["slice_id"] == "S20"
    assert current["stage"] == "terminal" and current["predicate_result"] is True
    assert current["verification_outcome"] == "pass" and current["production_hashes"] == production
    for key in ("selector_identity", "run_id", "candidate_hash"):
        assert current[key] == now[key]
    current_process = current_raw / "process-receipt.v2.json"
    assert digest(current_process.read_bytes()) == current["receipt_sha256"]
    native = json.loads(current_process.read_bytes())
    assert native["candidate_hash"] == now["candidate_hash"]
    assert native["exit_code"] == 0 and native["test_executions"] >= 1
    assert native["argv"] in commands and native["argv"] == descriptor["argv"]
    assert digest((current_run / "descriptors/terminal.json").read_bytes()) == native["descriptor_sha256"]
    assert digest((current_raw / "observation.v2.json").read_bytes()) == current["observation_sha256"]
    for stream in ("stdout", "stderr"):
        assert digest((current_raw / (stream + ".bin")).read_bytes()) == native[stream + "_sha256"]
    source_matches = (ready["source_commit"] == proof["source_commit"]
                      and digest(diff) == proof["diff"]
                      and all(digest((root / path).read_bytes()) == fingerprint
                              for path, fingerprint in production.items()))
    raw_pass = (ready["candidate_hash"] == terminal["candidate_hash"] == process["candidate_hash"]
                and digest(descriptor_path.read_bytes()) == process["descriptor_sha256"]
                and digest(process_path.read_bytes()) == terminal["receipt_sha256"]
                and digest((raw_dir / "stdout.bin").read_bytes()) == process["stdout_sha256"]
                and any(arg.endswith(consumer) for arg in descriptor["argv"])
                and process["exit_code"] == 0 and process["test_executions"] >= 1
                and terminal["predicate_result"] and terminal["verification_outcome"] == "pass")
    _, failure = read(inventory["s34"])
    red_path = root / failure["red"]
    red = json.loads(red_path.read_bytes())
    prior_failure_retained = (red["failure_family"] == "expected-red"
                              and red["failure_fingerprint"] == failure["failure_fingerprint"]
                              and red["verification_outcome"] == "fail")
    still_open = set(inventory["open_external_witnesses"]) >= {"S38-R1", "S38-R2-2", "S56"}
    if not (source_matches and raw_pass and prior_failure_retained and still_open):
        print("FAILURE_ID:S206_VERIFIED_EVIDENCE_NAMES_EXACT_CANDIDATE_CONSUMER_AND_RAW_OUTCOME")
    assert source_matches and raw_pass and prior_failure_retained and still_open
    print({"head": live_head, "scoped_diff": digest(diff), "source_owners": sorted(production),
           "actual_consumer": consumer, "raw_process_receipt": process_path.relative_to(root).as_posix(),
           "retained_failure": failure["red"], "historical_open_witnesses": sorted(inventory["open_external_witnesses"]),
           "current_scope_limits": proof["limits"], "retained_probe": proof["originalFailure"]["path"]})
