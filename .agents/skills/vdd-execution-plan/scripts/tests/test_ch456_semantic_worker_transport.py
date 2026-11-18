from __future__ import annotations

import json
from pathlib import Path
import sys
import types
import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import semantic_worker_transport_patch as transport


@pytest.fixture(autouse=True)
def private_codex_config(tmp_path: Path, monkeypatch) -> None:
    # ADR-0041: simulated workers use fixture-owned inputs, even when shaping real CLI arguments.
    config = tmp_path / "worker-config.toml"
    config.write_text("", encoding="utf-8")
    monkeypatch.setattr(transport, "_codex_config_path", lambda: config)


def test_bounded_trace_preserves_failure_tail() -> None:
    trace = "header\n" + ("prompt" * 100) + "\nerror: invalid output schema keyword uniqueItems"
    bounded = transport._bounded_trace(trace)
    assert len(bounded) <= 500
    assert bounded.startswith("header")
    assert "[trace truncated]" in bounded
    assert bounded.endswith("error: invalid output schema keyword uniqueItems")


def test_v1_and_v3_have_native_structured_output_schemas() -> None:
    v1 = transport._worker_output_schema("v1-FR-1")
    v3 = transport._worker_output_schema("v3-schema-repair")
    assert v1 is not None and v1["required"] == ["obligations"]
    assert v3 is not None and set(v3["required"]) == {"acceptances", "failure_intents", "slice_hints"}
    family = v3["properties"]["failure_intents"]["items"]["properties"]["failure_family"]
    assert "expected-red" in family["enum"]
    assert "semantic-contract-gap" in family["enum"]


def test_transport_retry_budget_is_three_attempts() -> None:
    assert transport._MAX_TRANSPORT_ATTEMPTS == 3


def test_codex_worker_isolation_disables_each_configured_mcp_without_changing_provider(
    tmp_path: Path, monkeypatch
) -> None:
    config = tmp_path / "config.toml"
    config.write_text(
        "[mcp_servers.context7]\ncommand = 'context7'\n"
        "[mcp_servers.\"sequential-thinking\"]\ncommand = 'thinking'\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(transport, "_codex_config_path", lambda: config)

    args = transport.codex_worker_isolation_args()

    assert args[:3] == ["-c", "features.skills=false", "--ignore-rules"]
    assert "mcp_servers.context7.enabled=false" in args
    assert "mcp_servers.sequential-thinking.enabled=false" in args
    assert "--ignore-user-config" not in args


def test_source_gap_repair_schema_allows_only_active_obligations() -> None:
    schema = transport._worker_output_schema("v1-source-gap-repair")
    assert schema is not None
    status = schema["properties"]["obligations"]["items"]["properties"]["status"]
    assert status["enum"] == ["active"]


def test_schema_repair_transport_uses_bounded_longer_timeout_and_medium_reasoning(tmp_path: Path, monkeypatch) -> None:
    calls: list[dict] = []

    def run_llm_exec(**kwargs):
        calls.append(kwargs)
        output = kwargs["output_last_message"]
        assert not output.exists(), "stale output must be removed before live execution"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps({"acceptances": [], "failure_intents": [], "slice_hints": []}) + "\n", encoding="utf-8")
        return 0, "ok", ["codex", "exec"]

    fake = types.SimpleNamespace(
        resolve_llm_backend=lambda _raw: "codex-cli",
        run_llm_exec=run_llm_exec,
    )
    monkeypatch.setitem(sys.modules, "_llm_backend", fake)

    payload = {"original_stage": "v3", "input": {"obligations": []}, "validator_findings": ["x"]}
    output_name = transport.sc._worker_cache_key("v3-schema-repair", payload)[:-5] + "-last-message.json"
    stale = tmp_path / "plan" / ".compiler-work" / output_name
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("stale", encoding="utf-8")

    result = transport.transport_invoke_worker(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        stage="v3-schema-repair",
        payload=payload,
        prompt="Repair the V3 JSON object.",
    )
    assert set(result) == {"acceptances", "failure_intents", "slice_hints"}
    assert len(calls) == 1
    assert list(stale.parent.glob(stale.stem + ".prior-*.json")), "prior diagnostic must be retained"
    call = calls[0]
    assert call["timeout_sec"] == 1800
    assert 'model_reasoning_effort="medium"' in call["codex_configs"]
    assert "features.skills=false" in call["codex_extra_args"]
    assert "--output-schema" in call["codex_extra_args"]
    schema_path = Path(call["codex_extra_args"][call["codex_extra_args"].index("--output-schema") + 1])
    assert schema_path.is_file()


def test_v4_recheck_uses_explicit_repair_timeout_and_high_reasoning(tmp_path: Path, monkeypatch) -> None:
    calls: list[dict] = []

    def run_llm_exec(**kwargs):
        calls.append(kwargs)
        output = kwargs["output_last_message"]
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps({
            "covered_obligation_ids": ["O-1"],
            "missing_obligation_ids": [],
            "invented_obligation_ids": [],
            "misaligned_acceptance_ids": [],
            "oracle_alignment": {"status": "aligned"},
            "repairs": [],
            "valid": True,
        }) + "\n", encoding="utf-8")
        return 0, "ok", ["codex", "exec"]

    fake = types.SimpleNamespace(
        resolve_llm_backend=lambda _raw: "codex-cli",
        run_llm_exec=run_llm_exec,
    )
    monkeypatch.setitem(sys.modules, "_llm_backend", fake)

    result = transport.transport_invoke_worker(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        stage="v4-recheck",
        payload={"acceptances": [], "failure_intents": [], "slice_hints": []},
        prompt="Recheck the repaired V4 alignment.",
    )
    assert result["valid"] is True
    assert calls[0]["timeout_sec"] == 1800
    assert 'model_reasoning_effort="high"' in calls[0]["codex_configs"]


@pytest.mark.parametrize(('stage', 'expected_timeout'), [
    ('v4-atomic-recall', 600), ('v1-source-gap-repair', 600), ('v1-FR-1', 1800),
])
def test_semantic_repair_uses_explicit_timeout(tmp_path: Path, monkeypatch, stage, expected_timeout) -> None:
    """ADR-0041: source-gap repair honors the configured bounded repair budget."""
    monkeypatch.setattr(transport, '_REPAIR_TIMEOUT_SECONDS', 600)
    calls: list[dict] = []

    def run_llm_exec(**kwargs):
        calls.append(kwargs)
        output = kwargs["output_last_message"]
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps({
            "covered_obligation_ids": ["O-1"],
            "missing_obligation_ids": [],
            "invented_obligation_ids": [],
            "source_gap_claims": [],
        }) + "\n", encoding="utf-8")
        return 0, "ok", ["codex", "exec"]

    fake = types.SimpleNamespace(
        resolve_llm_backend=lambda _raw: "codex-cli",
        run_llm_exec=run_llm_exec,
    )
    monkeypatch.setitem(sys.modules, "_llm_backend", fake)

    result = transport.transport_invoke_worker(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        stage=stage,
        payload={"obligations": []},
        prompt="Recheck atomic coverage.",
    )
    assert result["covered_obligation_ids"] == ["O-1"]
    assert calls[0]["timeout_sec"] == expected_timeout
    assert 'model_reasoning_effort="high"' in calls[0]["codex_configs"]


def test_old_codex_without_output_schema_falls_back_only_at_transport_layer(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    def run_llm_exec(**kwargs):
        extra = list(kwargs.get("codex_extra_args") or [])
        calls.append(extra)
        if "--output-schema" in extra:
            return 2, "error: unexpected argument '--output-schema'", ["codex", "exec"]
        output = kwargs["output_last_message"]
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps({"obligations": [{"subject": "x"}]}) + "\n", encoding="utf-8")
        return 0, "ok", ["codex", "exec"]

    fake = types.SimpleNamespace(
        resolve_llm_backend=lambda _raw: "codex-cli",
        run_llm_exec=run_llm_exec,
    )
    monkeypatch.setitem(sys.modules, "_llm_backend", fake)

    result = transport.transport_invoke_worker(
        root=tmp_path,
        out_dir=tmp_path / "plan",
        stage="v1-FR-1",
        payload={"source": {"source_ref": "req.md#FR-1"}},
        prompt="Extract obligations.",
    )
    assert result["obligations"][0]["subject"] == "x"
    assert len(calls) == 2
    assert "--output-schema" in calls[0]
    assert "--output-schema" not in calls[1]
    assert "features.skills=false" in calls[1]
