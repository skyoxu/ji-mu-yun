"""ADR-0061 AD15/18/20: bind S83's existing checks to a single native candidate."""

from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path

import pytest

import test_node_configuration_cer as configuration
import test_node_role_closure_cer as roles
from test_node_configuration_cer import s54_physical_readback, s88_consumer_topology  # noqa: F401
from test_node_role_closure_cer import s83_startup_registration  # noqa: F401
from test_node_scheduling_owner import CANDIDATE


ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "logs/s206-r10-s83-native-11dc"
S8 = ROOT / "logs/s206-common-baseline-integration-01/native-11dc62f25d10/s8"


def read_bound(path, expected):
    data = path.read_bytes()
    assert sha256(data).hexdigest() == expected, path.name
    return data


def read_native(slice_id, manifest_sha256):
    directory = NATIVE / slice_id
    manifest = read_bound(directory / "SHA256SUMS.txt", manifest_sha256)
    files = {}
    for line in manifest.decode("utf-8-sig").splitlines():
        digest, name = line.split("  ", 1)
        assert name == Path(name).name and name not in files
        files[name] = read_bound(directory / name, digest)
    assert set(files) | {"SHA256SUMS.txt"} == {item.name for item in directory.iterdir()}
    return {**files, "SHA256SUMS.txt": manifest}


@pytest.fixture(scope="module")
def s14_scope():
    entry_raw = read_bound(
        NATIVE / "entry-scope/raw.stdout",
        "92b5813cefc17667cef4c5b1d5a798fb30e8a8a4a4e91ee3133dbfa97dd91c13",
    )
    prefix = "S206_S14_ENTRY_READBACK:"
    line, = (line for line in entry_raw.decode("utf-8-sig").splitlines() if line.startswith(prefix))
    entry = json.loads(line[len(prefix):])

    s14 = read_native("S14", "5771fe073aa0dbe96ddabffeec16cad151153befa9f5090239df97c7d570c671")
    summary = json.loads(s14["summary.json"])
    events = [json.loads(line) for line in s14["events.jsonl"].decode("utf-8-sig").splitlines()]
    transfer = json.loads(read_bound(
        S8 / "intake.json", "853748bb74936f503a65b4f00847f5d08797f8510a53dbcd550046d222cd4b28"
    ))
    result, = (row for row in transfer["files"] if row["path"] == "result.json")
    archive = json.loads(read_bound(S8 / "result.json", result["sha256"]))

    assert transfer["machine"] == archive["machine"] == summary["machine"] == "CHATGPT"
    assert entry["assemblySha256"] == archive["candidate"] == transfer["candidate"] == CANDIDATE
    assert archive["cleanupVerified"] and archive["legacyHttpVerified"] and archive["testExit"] == 0
    assert summary["result"] == "passed" and summary["candidate"] == "s206-current-" + CANDIDATE[:16]
    assert summary["allCapturedProcessesExited"]
    assert not any(summary[key] for key in ("cleanupErrors", "sharedSurvivors", "runtimeTreePresent", "appCopyPresent"))
    assert configuration.s14_event(events, "app-extracted")["details"]["sha256"] == CANDIDATE
    return ROOT, entry, summary, events, archive, s14["second.stderr.log"].decode("utf-8")



@pytest.fixture(scope="module")
def current_startup_scope():
    """AD18/20: pair live startup gates only with entry data from the identical assembly."""
    directory = ROOT / "logs/s206-b16/s59-current"
    manifest = json.loads(read_bound(
        directory / "s59-after-archive-binding.json",
        "a26143bd0802e7b54a90ced500320024f05e65aeed4c18fa7c8b006c5c71bd44",
    ))
    for source, expected in manifest["source_owners"].items():
        read_bound(ROOT / source, expected)
    evidence = json.loads(read_bound(directory / "s59-after-archive.json", manifest["observation_sha256"]))
    entry = evidence["entry"]
    assert entry["scratch_removed"] is True
    prior = json.loads(read_bound(directory / "s59-current-observations.v1.json", entry["initial_observation_sha256"]))
    archive = json.loads(read_bound(directory / "deferred-archive.json", entry["deferred_cleanup_sha256"]))
    assert prior["entry"]["facts"] == entry["facts"] and archive["before"] == archive["after"]
    for extension in ("stdout", "stderr"):
        name = "entry-bound." + extension
        assert manifest["raw"][name] == entry[extension + "_sha256"]
        raw = read_bound(directory / name, manifest["raw"][name])
        if extension == "stdout":
            marker = b"S206_S14_ENTRY_READBACK:"
            facts, = (json.loads(line[len(marker):]) for line in raw.splitlines() if line.startswith(marker))
    assert facts == entry["facts"] and facts["mode"] == "bound" and facts["sessionPass"] is True
    assert facts["assemblySha256"] == evidence["candidate"] == manifest["candidate"]
    read_bound(ROOT / "logs/s206-b16/build/net8.0/PhaseA.Platform.dll", manifest["candidate"])
    # Only the entry record is consumed by the two original startup assertions.
    return ROOT, facts, None, None, None, None


@pytest.fixture(scope="module")
def s83_native_role_restart(s14_scope):
    raw = read_native("S83", "bfa995a9ecead34424d77df23add45e7f119c9b816f7db6b6bceb6fede78ab26")
    read_bound(
        NATIVE / "role-witness-package.json",
        "1bba8d036465c3108592fe8bcd5f392639a2d36a9edee1742f601d0e67547d0f",
    )
    validator = NATIVE / "verify-role-witness.py"
    read_bound(validator, "4524720435b795223297ffa15298ece056ed4846238101105f7de2167fb72376")
    result = run_path(str(validator))["validate"](raw)
    _, entry, _, _, _, _ = s14_scope
    assert result["candidateSha256"] == entry["assemblySha256"] == CANDIDATE
    return result, entry


@pytest.mark.cer_assertion(
    "S206_STARTUP_CANNOT_ENABLE_INDEPENDENT_NET_WITHOUT_REQUIRED_PROOF_BOUNDARY",
    "S206_STARTUP_CANNOT_ENABLE_INDEPENDENT_NET_WITHOUT_REQUIRED_PROOF_DECISION",
)
def test_startup_cannot_enable_independent_net_without_required_proof(s88_consumer_topology):
    configuration.test_startup_cannot_enable_independent_net_without_required_proof(s88_consumer_topology)


@pytest.mark.cer_assertion(
    "S206_UNKNOWN_CLEANUP_KEEPS_OWNERSHIP_BLOCKER_AND_ENTRY_STAYS_CLEAR_BOUNDARY",
    "S206_UNKNOWN_CLEANUP_KEEPS_OWNERSHIP_BLOCKER_AND_ENTRY_STAYS_CLEAR_DECISION",
)
def test_unknown_cleanup_keeps_ownership_blocker_and_entry_stays_clear(s83_startup_registration, current_startup_scope):
    roles.test_unknown_cleanup_keeps_ownership_blocker_and_entry_stays_clear(s83_startup_registration, current_startup_scope)


@pytest.mark.cer_assertion(
    "S206_IMMUTABLE_STARTUP_ROLE_CHANGES_ONLY_AFTER_CONTROLLED_RESTART_BOUNDARY",
    "S206_IMMUTABLE_STARTUP_ROLE_CHANGES_ONLY_AFTER_CONTROLLED_RESTART_DECISION",
)
def test_immutable_startup_role_changes_only_after_controlled_restart(s83_native_role_restart):
    roles.test_immutable_startup_role_changes_only_after_controlled_restart(s83_native_role_restart)


@pytest.mark.cer_assertion(
    "S206_MULTIPLE_RUNNERS_SHARE_OBSERVED_SINGLE_PRODUCTION_OWNER_BOUNDARY",
    "S206_MULTIPLE_RUNNERS_SHARE_OBSERVED_SINGLE_PRODUCTION_OWNER_DECISION",
)
def test_multiple_runners_share_observed_single_production_owner(s14_scope, s54_physical_readback):
    configuration.test_multiple_runners_share_observed_single_production_owner(s14_scope, s54_physical_readback)


@pytest.mark.cer_assertion(
    "S206_PRODUCTION_REGISTRATION_REQUIRES_ALL_THREE_STARTUP_PROOFS_BOUNDARY",
    "S206_PRODUCTION_REGISTRATION_REQUIRES_ALL_THREE_STARTUP_PROOFS_DECISION",
)
def test_production_registration_requires_all_three_startup_proofs(s83_startup_registration, current_startup_scope):
    roles.test_production_registration_requires_all_three_startup_proofs(s83_startup_registration, current_startup_scope)


@pytest.mark.cer_assertion(
    "S206_ROLE_TRANSITION_IS_CONTROLLED_STOP_RESTART_ONLY_BOUNDARY",
    "S206_ROLE_TRANSITION_IS_CONTROLLED_STOP_RESTART_ONLY_DECISION",
)
def test_role_transition_is_controlled_stop_restart_only(s83_native_role_restart):
    roles.test_role_transition_is_controlled_stop_restart_only(s83_native_role_restart)
