"""ADR-0041: published V3 repair reuses only V3, not independent V4."""
from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest import mock

from scripts.vdd import compile_plan as cli
import semantic_compiler as sc
import semantic_compiler_authority as authority
import semantic_v3_contract_repair as repair
from scripts.toolchain.knowledge_query import adapter


ROOT = Path(__file__).resolve().parents[5]
PLAN = ROOT / (
    "execution-plans/2026-08-05-toolchain-core-skill-replay-portability-and-evaluation-seed/"
    "repair/round-7/recompilation-4/cer-repair-1/quick-dev-ready/s12-runtime-red-repair-2"
)
REQUIREMENTS = ROOT / (
    "execution-plans/2026-08-05-toolchain-core-skill-replay-portability-and-evaluation-seed/"
    "repair/round-7/recompilation-4/assembled-requirements.md"
)
INDEX = ROOT / (
    "execution-plans/2026-08-05-toolchain-core-skill-replay-portability-and-evaluation-seed/00-index.md"
)


import pytest
from scripts.toolchain.knowledge_query.tests.published_fixture import (
    published_vdd_base, _copy_published_fixture,
)


@pytest.fixture(autouse=True)
def _portable_real_published_advice(request, tmp_path_factory, monkeypatch, published_vdd_base):
    """Keep the original integration oracle while isolating device publication."""
    if request.node.name != 'test_real_0805_predecessor_reuses_v3_but_invokes_v4':
        return
    source_root, source_plan, source_requirements, source_index = ROOT, PLAN, REQUIREMENTS, INDEX
    # ADR-0041: keep the full published source paths below the Windows path limit.
    fixture = tmp_path_factory.mktemp('p')
    _copy_published_fixture(published_vdd_base, fixture, dirs_exist_ok=True)
    catalog = json.loads((fixture / 'knowledge/catalogs/repository-knowledge-catalog.v2.json').read_text())
    projections = json.loads((fixture / 'knowledge/projections/consumer-projections.v1.json').read_text())
    allowed = set(next(p for p in projections['projections'] if p['consumer'] == 'vdd')['eligible_module_ids'])
    # Locator returns actual main-bound locations; materialize those public
    # sources before the real caller verifies their filesystem bytes.
    import subprocess
    for relative in sorted({m['source_path'] for m in catalog['modules'] if m['module_id'] in allowed}):
        target = fixture / relative
        assert target.resolve().is_relative_to(fixture.resolve())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(subprocess.check_output(['git', '-C', str(source_root), 'show',
            subprocess.check_output(['git', '-C', str(published_vdd_base), 'rev-parse', 'refs/heads/main'], text=True).strip() + ':' + relative], timeout=10))
    from scripts import skill_baseline
    source_paths = set().union(*(skill_baseline.fingerprint(source_root, name)['files']
                                for name in ('quick-dev', 'vdd')))
    # ADR-0041: admission reads the real public Quick Dev entry outside the skill core.
    source_paths.add('scripts/quick_dev/run.py')
    # Only shared source is materialized; canonical fixture publication remains
    # the real producer's main-bound bytes. Keep the trusted admission module
    # at its existing host import location rather than creating local authority.
    for relative in sorted(source_paths):
        if relative.startswith('knowledge/') or relative == 'scripts/skill_baseline.py':
            continue
        target = fixture / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((source_root / relative).read_bytes())
    selected = [source_requirements, source_index,
        source_plan.parent.parent / 'published-v1-fr4-probe-outcomes.json']
    bundle = json.loads((source_plan / 'semantic-plan-bundle.v1.json').read_text(encoding='utf-8'))
    for item in bundle['slices']:
        for relative in item.get('execution_snapshot_paths', []) + item.get('production_owners', []):
            source = source_root / relative.split('::', 1)[0]
            if source.is_file():
                assert source.resolve().is_relative_to(source_root.resolve())
                selected.append(source)
    selected += [source_plan / name for name in (
        'semantic-plan-bundle.v1.json', 'compiler-state.v1.json', 'source-index.v1.json',
        'semantic-alignment.v1.json', 'atomic-recall-alignment.v1.json', 'obligations.v1.json')]
    for source in selected:
        target = fixture / source.relative_to(source_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
    module = sys.modules[__name__]
    monkeypatch.setattr(module, 'ROOT', fixture)
    monkeypatch.setattr(module, 'PLAN', fixture / source_plan.relative_to(source_root))
    monkeypatch.setattr(module, 'REQUIREMENTS', fixture / source_requirements.relative_to(source_root))
    monkeypatch.setattr(module, 'INDEX', fixture / source_index.relative_to(source_root))
    monkeypatch.setattr(cli, 'ROOT', fixture)
    (fixture / 'logs').mkdir(exist_ok=True)


def advisory_fixture(location: Path, *, directory: bool = False) -> dict:
    """Use real file inputs for advice; frozen compiler requirements stay intact."""
    context = location / "planning-context.md"
    asset = INDEX.parent.relative_to(ROOT).as_posix() + "/" if directory else INDEX.relative_to(ROOT).as_posix()
    requirements = REQUIREMENTS.relative_to(ROOT).as_posix()
    context.write_text(
        "# Published V3 advisory fixture\n\n"
        f"Frozen normative requirements: `{requirements}`.\n"
        f"Existing asset: `{asset}`.\n", encoding="utf-8")
    relative = context.relative_to(ROOT).as_posix()
    return {"inputs": [relative], "scope": [relative, requirements]}


def test_real_0805_predecessor_reuses_v3_but_invokes_v4() -> None:
    # A temporary copy keeps the published plan and its evidence immutable.
    with tempfile.TemporaryDirectory(dir=ROOT / "logs") as location:
        predecessor = Path(location) / "predecessor"
        successor = Path(location) / "successor"
        predecessor.mkdir()
        for name in (
            "semantic-plan-bundle.v1.json", "compiler-state.v1.json",
            "source-index.v1.json", "semantic-alignment.v1.json",
            "atomic-recall-alignment.v1.json", "obligations.v1.json",
        ):
            shutil.copyfile(PLAN / name, predecessor / name)
        bundle = json.loads((predecessor / "semantic-plan-bundle.v1.json").read_text(encoding="utf-8"))
        raw = repair.project_published_v3(bundle)
        target = "O-530CF6DD124B"
        acceptance = next(item for item in raw["acceptances"] if item["obligation_ids"] == [target])
        failures = [item for item in raw["failure_intents"] if item["obligation_ids"] == [target]]
        hint = next(item for item in raw["slice_hints"] if item["obligation_ids"] == [target])
        correction = {
            "schema": "vdd.v3-candidate-repair.v1",
            "requirements_sha256": "sha256:" + hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest(),
            "authorizes": [],
            "obligation_contracts": {target: {
                "acceptance": {key: deepcopy(value) for key, value in acceptance.items()
                               if key != "obligation_ids"},
                "failure_intents": [{key: deepcopy(value) for key, value in item.items()
                                     if key != "obligation_ids"} for item in failures],
                "slice_hint": {key: deepcopy(value) for key, value in hint.items()
                               if key != "obligation_ids"},
            }},
        }
        repair_path = Path(location) / "correction.json"
        repair_path.write_text(json.dumps(correction), encoding="utf-8")
        calls = []

        def underlying_worker(**kwargs):
            calls.append(kwargs["stage"])
            return {"independent_v4": True}

        def compile_probe(**kwargs):
            assert kwargs["out_dir"] == successor
            source = json.loads((predecessor / "source-index.v1.json").read_text(encoding="utf-8"))
            obligations = sc.compile_obligations(root=ROOT, out_dir=successor,
                                                  source_index=source, worker_cache=None)
            assert len(obligations) == 116
            observed_v3 = sc.invoke_worker(root=ROOT, out_dir=successor, stage="v3",
                                           payload={"obligations": obligations}, prompt="V3")
            assert len(observed_v3["acceptances"]) == 116
            assert len(observed_v3["failure_intents"]) == 155
            recall = sc.invoke_worker(root=ROOT, out_dir=successor, stage="v4-atomic-recall",
                                      payload={"obligations": obligations}, prompt="recall")
            assert recall["valid"] is True
            assert recall["source_gap_claims"] == []
            assert calls == []
            observed_v4 = sc.invoke_worker(root=ROOT, out_dir=successor, stage="v4",
                                           payload={"obligations": obligations,
                                                    "acceptances": observed_v3["acceptances"],
                                                    "failure_intents": observed_v3["failure_intents"]},
                                           prompt="V4")
            assert observed_v4 == {"independent_v4": True}
            return {"status": "repair-vdd", "stage": "V4"}

        argv = ["compile_plan.py", "--requirements", str(REQUIREMENTS),
                "--out-dir", str(successor), "--profile", "self-hosted",
                "--repair-published-v3-from", str(predecessor),
                "--v3-contract-repair", str(repair_path),
                "--published-v1-gap-extension",
                str(PLAN.parent.parent / "published-v1-fr4-probe-outcomes.json")]
        output = io.StringIO()
        advisory = advisory_fixture(Path(location))
        actual_prepare = adapter.prepare_consumption

        def prepare_advice(payload, root):
            # This test isolates the advisory dependency, not source/V4 identity.
            assert payload["inputs"] == [REQUIREMENTS.relative_to(ROOT).as_posix()]
            prepared = actual_prepare({**payload, **advisory}, root)
            assert prepared["status"] == "prepared" and prepared["authorizes"] == []
            reads = {item["path"]: item["sha256"] for item in prepared["query_result"]["read_set"]}
            for path in (REQUIREMENTS, INDEX):
                assert reads[path.relative_to(ROOT).as_posix()] == hashlib.sha256(path.read_bytes()).hexdigest()
            return prepared

        with (mock.patch.object(sc, "invoke_worker", side_effect=underlying_worker),
              mock.patch.object(adapter, "prepare_consumption", side_effect=prepare_advice),
              mock.patch.object(repair.group.gate, "_resolved_atomic_recall_worker",
                                repair.group.gate._resolved_atomic_recall_worker),
              mock.patch.object(sc, "semantic_align", sc.semantic_align),
              mock.patch.object(sc, "compile_obligations", sc.compile_obligations),
              mock.patch.object(sc, "_v1_reuse_predecessor_plan", sc._v1_reuse_predecessor_plan),
              mock.patch.object(cli, "compile_plan", side_effect=compile_probe),
              mock.patch.object(sys, "argv", argv), redirect_stdout(output)):
            exit_code = cli.main()
        assert exit_code == 1
        assert calls == ["v4"]
        assert json.loads(output.getvalue())["stage"] == "V4"
        assert not (successor / "compiler-state.v1.json").exists()


def test_advisory_directory_reference_remains_denied() -> None:
    with tempfile.TemporaryDirectory(dir=ROOT / "logs") as location:
        request = {"stage": "vdd-repair", "operation": "repair",
                   "task_id": Path(location).relative_to(ROOT).as_posix(),
                   "query": "current source callers tests contracts",
                   **advisory_fixture(Path(location), directory=True)}
        with __import__("pytest").raises(ValueError, match="^consumption_reference_denied$"):
            adapter.prepare_consumption(request, ROOT)
        assert not (Path(location) / "compiler-state.v1.json").exists()


def test_unchanged_historical_advisory_input_remains_denied() -> None:
    # Legalizing this test's advisory boundary does not approve the old raw input.
    original = REQUIREMENTS.read_bytes()
    relative = REQUIREMENTS.relative_to(ROOT).as_posix()
    with __import__("pytest").raises(ValueError, match="^consumption_reference_denied$"):
        adapter.prepare_consumption({"stage": "vdd-repair", "operation": "repair",
            "task_id": "published-v3-historical-input", "inputs": [relative],
            "scope": [relative], "query": "current source callers tests contracts"}, ROOT)
    assert REQUIREMENTS.read_bytes() == original


def test_published_v3_repair_stops_at_new_v4_source_gap() -> None:
    with tempfile.TemporaryDirectory() as location:
        root = Path(location)
        (root / ".agents").mkdir()
        (root / "AGENTS.md").write_text("Test repository.\n", encoding="utf-8")
        requirements = root / "req.md"
        requirements.write_text("# FR-1\nA requirement.\n", encoding="utf-8")
        out_dir = root / "plan"
        observations = {
            "V0": {"entries": []},
            "V0A": {"valid": True},
            "V1": [],
            "V2": {"valid": True},
            "V3": ([], [], []),
            "V3A": {"valid": True},
            "V3-execution-preflight": {"valid": True},
            "V4-atomic-recall": {
                "valid": False, "findings": ["atomic-recall:source-gap-count:2"],
                "metrics": {}, "source_gap_claims": [{"source_ref": "req.md#FR-1"}],
            },
        }
        def stage(_out, label, _function, *args, **kwargs):
            return observations[label]
        with mock.patch.object(authority, "stage_call", side_effect=stage):
            result = authority.compile_plan(requirements=requirements, out_dir=out_dir,
                                            published_v3_repair=True)
        assert result["status"] == "repair-vdd"
        assert result["stage"] == "V4"
        assert result["source_gap_claims"] == observations["V4-atomic-recall"]["source_gap_claims"]


def test_published_gap_extension_adds_only_two_fr4_contracts_without_v1_worker() -> None:
    bundle = json.loads((PLAN / "semantic-plan-bundle.v1.json").read_text(encoding="utf-8"))
    source = json.loads((PLAN / "source-index.v1.json").read_text(encoding="utf-8"))
    extension_path = PLAN.parent.parent / "published-v1-fr4-probe-outcomes.json"
    extension = repair.load_gap_extension(extension_path, REQUIREMENTS, source, bundle)
    ids = set(extension["obligation_contracts"])
    assert len(ids) == 2
    assert ids.isdisjoint({item["obligation_id"] for item in bundle["obligations"]})
    projected = repair.project_published_v3(bundle)
    with (mock.patch.object(sc, "invoke_worker", side_effect=AssertionError("worker called")),
          mock.patch.object(sc, "compile_obligations", sc.compile_obligations),
          mock.patch.object(sc, "_v1_reuse_predecessor_plan", sc._v1_reuse_predecessor_plan)):
        sc.configure_v1_reuse_predecessor_plan(PLAN)
        repair.install_published_v3_reuse(projected)
        repair.install_gap_extension(extension)
        obligations = sc.compile_obligations(root=ROOT, out_dir=PLAN.parent / "unused",
            source_index=source, worker_cache=None)
        raw = sc.invoke_worker(root=ROOT, out_dir=PLAN.parent / "unused", stage="v3",
            payload={"obligations": obligations}, prompt="V3")
    assert len(obligations) == len(bundle["obligations"]) + 2
    assert {item["obligation_id"] for item in obligations} == {
        item["obligation_id"] for item in bundle["obligations"]} | ids
    assert {item["obligation_ids"][0] for item in raw["acceptances"]} == {
        item["obligation_id"] for item in obligations}


def test_published_gap_extension_rejects_extra_obligation() -> None:
    bundle = json.loads((sc._artifact_io_path(PLAN / "semantic-plan-bundle.v1.json")).read_text(encoding="utf-8"))
    source = json.loads((sc._artifact_io_path(PLAN / "source-index.v1.json")).read_text(encoding="utf-8"))
    extension_path = PLAN.parent.parent / "published-v1-fr4-probe-outcomes.json"
    value = json.loads(sc._artifact_io_path(extension_path).read_text(encoding="utf-8"))
    value["obligations"].append(deepcopy(value["obligations"][0]))
    with tempfile.TemporaryDirectory(dir=ROOT / "logs") as location:
        path = Path(location) / "extension.json"
        sc._artifact_io_path(path).write_text(json.dumps(value), encoding="utf-8")
        with __import__("pytest").raises(ValueError, match="distinct new active obligations"):
            repair.load_gap_extension(path, REQUIREMENTS, source, bundle)
        assert json.loads(sc._artifact_io_path(path).read_text(encoding="utf-8")) == value


def test_published_v1_replacement_replaces_only_named_fr10_obligations() -> None:
    bundle = json.loads((sc._artifact_io_path(PLAN / "semantic-plan-bundle.v1.json")).read_text(encoding="utf-8"))
    source = json.loads((sc._artifact_io_path(PLAN / "source-index.v1.json")).read_text(encoding="utf-8"))
    value = {
        "schema": "vdd.published-v1-repair.v1",
        "requirements_sha256": "sha256:" + hashlib.sha256(sc._artifact_io_path(REQUIREMENTS).read_bytes()).hexdigest(),
        "authorizes": [],
        "source_ref": next(item["source_ref"] for item in source["entries"] if item["requirement_id"] == "FR-10"),
        "replacements": {},
        "v3_contracts": {},
    }
    targets = {"O-AF55FF781031", "O-B5F365100D81"}
    for oid in targets:
        old = next(item for item in bundle["obligations"] if item["obligation_id"] == oid)
        value["replacements"][oid] = {
            "subject": old["subject"], "trigger": "At disable and rollback, before re-enable.",
            "state_before": old["state_before"],
            "state_after": "Prior is observed at disable/rollback; Candidate is called at re-enable.",
            "expected_behavior": "Disable and rollback call Prior; re-enable calls Candidate.",
            "observable_result": "Transition receipts identify Prior at disable/rollback and Candidate at re-enable.",
            "forbidden_result": old["forbidden_result"], "requirement_type": old["requirement_type"],
            "obligation_kind": old["obligation_kind"], "source_refs": old["source_refs"],
            "unresolved_fragments": [], "status": "active", "depends_on": [],
            }
    for oid, raw in value["replacements"].items():
        new_id = __import__("semantic_compiler")._normalize_obligation(
            next(item for item in source["entries"] if item["requirement_id"] == "FR-10"), raw)["obligation_id"]
        value["v3_contracts"][new_id] = {
            "acceptance": {"source_refs": [value["source_ref"]], "given": "A valid route transition receipt exists.", "when": "Disable and rollback then re-enable execute through real calls.", "then": "Prior is observed before Candidate re-enable.", "oracle": {"observable": "Transition receipts", "expected": "Prior identity and baseline match at disable/rollback; Candidate is called at re-enable.", "forbidden": ["Configuration-only rollback"]}, "assertion_ids": ["fr10-v1-replacement-" + new_id]},
            "failure_intents": [{"failure_family": "expected-red", "selector_intent": "Make the Prior transition or Candidate re-enable call drift and assert rejection.", "expected_outcome": "fail", "failure_id": "FR10-REPLACEMENT-" + new_id}],
            "slice_hint": {"production_owners": ["scripts/sc/_semantic_gate_all_runtime.py"], "verification_lane": "runtime", "behavior_change": "Verify route transition order and baseline restoration.", "affected_subjects": ["Consumer route lifecycle"], "state_transition": "Prior disable/rollback -> Candidate re-enable", "rollback_scope": {"production_paths": ["scripts/sc/_semantic_gate_all_runtime.py"], "state_or_schema_compatibility": "Preserve receipt fields."}, "allowed_write_paths": ["scripts/sc/_semantic_gate_all_runtime.py"], "execution_snapshot_paths": ["scripts/sc/tests/tc_d1_cer/test_s44.py"], "planned_new_files": ["scripts/sc/tests/tc_d1_cer/test_s44.py"], "terminal_predicate": "Prior is observed at disable/rollback and Candidate is called at re-enable.", "forbidden_paths": ["PhaseA.Platform", "runtime/phase-a", "logs"], "validation_commands": [["python", "-m", "pytest", "scripts/sc/tests/tc_d1_cer/test_s44.py", "-q"]]}
        }
    with tempfile.TemporaryDirectory(dir=ROOT / "logs") as location:
        path = Path(location) / "replacement.json"
        sc._artifact_io_path(path).write_text(json.dumps(value), encoding="utf-8")
        replacement = repair.load_v1_replacement(path, REQUIREMENTS, source, bundle)
        assert set(replacement["normalized_replacements"]) == targets
        assert len(replacement["projected_v3"]["acceptances"]) == 2


def test_published_v1_split_replaces_one_fr6_obligation_with_two_contracts() -> None:
    bundle = json.loads((PLAN / "semantic-plan-bundle.v1.json").read_text(encoding="utf-8"))
    source = json.loads((PLAN / "source-index.v1.json").read_text(encoding="utf-8"))
    split_path = ROOT / (
        "execution-plans/2026-08-05-toolchain-core-skill-replay-portability-and-evaluation-seed/"
        "repair/round-7/recompilation-4/cer-repair-1/published-v1-fr6-split.json"
    )
    split = repair.load_v1_split(split_path, REQUIREMENTS, source, bundle)
    assert split["replaced_obligation_id"] == "O-8E718A411378"
    assert len(split["normalized_obligations"]) == 2
    assert set(split["v3_contracts"]) == {
        item["obligation_id"] for item in split["normalized_obligations"]
    }
    assert split["authorizes"] == []


def test_published_v1_split_rejects_wrong_source_binding() -> None:
    bundle = json.loads((PLAN / "semantic-plan-bundle.v1.json").read_text(encoding="utf-8"))
    source = json.loads((PLAN / "source-index.v1.json").read_text(encoding="utf-8"))
    split_path = ROOT / (
        "execution-plans/2026-08-05-toolchain-core-skill-replay-portability-and-evaluation-seed/"
        "repair/round-7/recompilation-4/cer-repair-1/published-v1-fr6-split.json"
    )
    value = json.loads(split_path.read_text(encoding="utf-8"))
    value["source_ref"] = value["source_ref"].replace("#FR-6", "#FR-7")
    with tempfile.TemporaryDirectory(dir=ROOT / "logs") as location:
        path = Path(location) / "split.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        with __import__("pytest").raises(ValueError, match="target current source"):
            repair.load_v1_split(path, REQUIREMENTS, source, bundle)


# ADR-0041 2026-11-08: use a new requirement identity and nonhistorical cardinality.
def test_source_bound_gap_extension_accepts_one_or_three_records_at_other_requirement(tmp_path):
    template = json.loads((sc._artifact_io_path(PLAN.parent.parent / 'published-v1-fr4-probe-outcomes.json')).read_text(encoding='utf-8'))
    requirements = tmp_path / 'new-demand.md'
    sc._artifact_io_path(requirements).write_text('# FR-901\nRequire observable detached probe outcomes.\n', encoding='utf-8')
    source = sc.build_source_index(tmp_path, requirements)
    entry = source['entries'][0]
    for count in [1, 3]:
        raw_items, contracts = [], {}
        for index in range(count):
            raw = deepcopy(template['obligations'][0])
            raw.update(subject='Independent probe ' + str(index), source_refs=[entry['source_ref']])
            normalized = sc._normalize_obligation(entry, raw)
            contract = deepcopy(next(iter(template['obligation_contracts'].values())))
            contract['acceptance']['source_refs'] = [entry['source_ref']]
            contract['acceptance']['assertion_ids'] = ['probe-assertion-' + str(index)]
            contract['failure_intents'][0]['failure_id'] = 'PROBE-FAILURE-' + str(index)
            raw_items.append(raw)
            contracts[normalized['obligation_id']] = contract
        value = {'schema': 'vdd.published-v1-gap-extension.v1', 'authorizes': [],
                 'requirements_sha256': sc.sha256_bytes(sc._artifact_io_path(requirements).read_bytes()),
                 'source_ref': entry['source_ref'], 'obligations': raw_items,
                 'obligation_contracts': contracts}
        path = tmp_path / ('extension-' + str(count) + '.json')
        sc._artifact_io_path(path).write_text(json.dumps(value), encoding='utf-8')
        result = repair.load_gap_extension(path, requirements, source, {'obligations': []})
        assert len(result['normalized_obligations']) == count
        assert {item['requirement_id'] for item in result['normalized_obligations']} == {'FR-901'}


def test_replacement_target_is_explicit_active_source_bound_and_has_no_default_snapshot(tmp_path):
    template = json.loads((sc._artifact_io_path(PLAN.parent.parent / 'published-v1-fr4-probe-outcomes.json')).read_text(encoding='utf-8'))
    requirements = tmp_path / 'different-demand.md'
    sc._artifact_io_path(requirements).write_text('# FR-902\nRequire an observable changed outcome.\n', encoding='utf-8')
    source = sc.build_source_index(tmp_path, requirements)
    entry = source['entries'][0]
    raw = deepcopy(template['obligations'][0])
    raw['source_refs'] = [entry['source_ref']]
    prior = sc._normalize_obligation(entry, raw)
    changed = {**raw, 'observable_result': 'A distinct current observed result.'}
    new_id = sc._normalize_obligation(entry, changed)['obligation_id']
    contract = deepcopy(next(iter(template['obligation_contracts'].values())))
    contract['acceptance']['source_refs'] = [entry['source_ref']]
    value = {'schema': 'vdd.published-v1-repair.v1', 'authorizes': [],
             'requirements_sha256': sc.sha256_bytes(sc._artifact_io_path(requirements).read_bytes()),
             'source_ref': entry['source_ref'], 'replacements': {prior['obligation_id']: changed},
             'v3_contracts': {new_id: contract}}
    path = tmp_path / 'replacement.json'
    sc._artifact_io_path(path).write_text(json.dumps(value), encoding='utf-8')
    result = repair.load_v1_replacement(path, requirements, source, {'obligations': [prior]})
    assert set(result['normalized_replacements']) == {prior['obligation_id']}
    assert set(result['v3_contracts']) == {new_id}
    value['v3_contracts'][new_id]['slice_hint']['execution_snapshot_paths'] = []
    sc._artifact_io_path(path).write_text(json.dumps(value), encoding='utf-8')
    with __import__('pytest').raises(ValueError, match='explicit execution snapshots'):
        repair.load_v1_replacement(path, requirements, source, {'obligations': [prior]})
