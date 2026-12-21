"""ADR-0061 AD19/20: check ordinary recovery against current owned-fixture evidence."""

from hashlib import sha256
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "logs/s206-r11-s59-recovery-01"


def read_bound(path, expected):
    data = path.read_bytes()
    assert sha256(data).hexdigest() == expected, path.name
    return data


def read_observation(name, observation, marker, manifest):
    stdout = read_bound(EVIDENCE / f"{name}.stdout", manifest["raw"][f"{name}.stdout"])
    stderr = read_bound(EVIDENCE / f"{name}.stderr", manifest["raw"][f"{name}.stderr"])
    result, = (json.loads(line[len(marker):]) for line in stdout.splitlines() if line.startswith(marker))
    assert result == observation["facts"] and observation["scratch_removed"] is True
    assert observation["stdout_sha256"] == sha256(stdout).hexdigest()
    assert observation["stderr_sha256"] == sha256(stderr).hexdigest()
    assert result["assemblySha256"] == manifest["candidate"]
    return result


@pytest.mark.cer_assertion(
    "S206_RECOVERY_CHECKS_CURRENT_PRODUCTION_ROLE_CONTROL",
    "S206_RECOVERY_CHECKS_CURRENT_PRODUCTION_ROLE_RESULT",
)
def test_recovery_checks_current_production_role():
    """Check role denial and the authorized control across HTTP and owned recovery."""
    manifest = json.loads(read_bound(EVIDENCE / "s59-current-binding.v1.json", "9454166a7a9a7a8a89e59767f1778a8aadc1f7b546d7b221b3d96928438e051b"))
    observations = json.loads(
        read_bound(EVIDENCE / "s59-current-observations.v1.json", manifest["observation_sha256"])
    )
    assert observations["candidate"] == manifest["candidate"] and observations["native_runner_launches"] == 0
    read_bound(EVIDENCE / "bin/recovery/PhaseA.Platform.dll", manifest["candidate"])
    for name, digest in manifest["source_owners"].items():
        read_bound(ROOT / name, digest)

    entry = read_observation("entry-bound", observations["entry"], b"S206_S14_ENTRY_READBACK:", manifest)
    assert entry["sessionStatus"] == 200 and entry["sessionPass"] is True
    assert entry["restoreStatus"] == 403 and entry["restoreRoleDenied"] is True
    assert entry["countBefore"] == entry["countAfter"] == 1 and entry["retainedUnchanged"] is True

    named = observations["named_recovery_cases"]
    assert set(named) == {"direct-closed", "direct-open", "background-closed", "background-open"}
    for name, item in named.items():
        surface, role = name.split("-")
        row = read_observation(name, item, b"S206_RECOVERY_WITNESS:", manifest)
        assert (row["surface"], row["role"]) == (surface, role)
        assert row["processCalls"] == 0 and row["before"] == "queued"
        if role == "closed":
            assert row["denied"] and row["unchanged"] and row["after"] == "queued"
            assert row["directSelectors"] == row["seedCalls"] == 0
        else:
            assert not row["denied"] and not row["unchanged"] and row["realFailure"] and row["after"] == "failed"
            assert row["directSelectors" if surface == "direct" else "seedCalls"] == 1
