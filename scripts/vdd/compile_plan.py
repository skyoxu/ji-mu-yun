#!/usr/bin/env python3
"""Stable VDD Chapter 4/5/6 compiler CLI."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from copy import deepcopy
import json
import hashlib
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
if __name__ == "__main__":
    from skill_admission_release import require_admission
    try:
        # ADR-0041/0062: verify the released reader and recheck the caller's own runtime.
        import hashlib
        import os
        import subprocess
        reader = Path(r"C:\jpre25\cv933-q1\scripts\skill_admission_release.py")
        decision = {"status": "legacy"}
        channel = os.environ.get("JIMUYUN_REGRESSION_CHANNEL")
        if os.name == "nt" and channel and "--admission-receipt" not in sys.argv[1:]:
            try:
                ticket = json.loads(channel)
            except ValueError:
                ticket = {}
            context = ticket.get("context", "") if isinstance(ticket, dict) else ""
            if isinstance(context, str) and context.startswith(("logs/receipt-runs/v4-fixture-pilot-01/",
                                   "logs/receipt-runs/v4accept1206-successor-01/")):
                # ADR-0041/0062. Only an active, registered test broker can use this route.
                fixture_reader = Path(r"C:\jpre25\v4fr\scripts\vdd_fixture_entry.py")
                if (fixture_reader.resolve(strict=True) != fixture_reader
                        or hashlib.sha256(fixture_reader.read_bytes()).hexdigest() != "0e34be03eb38dcc0014ee08ca76ba38d950dbff1c53a7dde0c21d998cc061bb6"):
                    raise ValueError("SKILL_ADMISSION:split-fixture-reader-changed")
                request = {"root": str(ROOT), "entry": str(Path(__file__).resolve()), "argv": sys.argv[1:]}
                environment = os.environ.copy()
                environment.pop("PYTHONPATH", None)
                response = subprocess.run([sys.executable, "-B", "-P", str(fixture_reader), "fixture"],
                                          input=json.dumps(request).encode("utf-8"), stdout=subprocess.PIPE,
                                          cwd=fixture_reader.parent.parent, env=environment, check=False)
                decision = json.loads(response.stdout)
                if response.returncode or decision != {"status": "fixture", "skill": "vdd"}:
                    raise ValueError(decision.get("reason", "SKILL_ADMISSION:split-fixture-read-refused"))
        if decision["status"] == "legacy" and os.name == "nt" and reader.exists():
            if reader.resolve(strict=True) != reader or hashlib.sha256(reader.read_bytes()).hexdigest() != "19b35ba464f7252302aa06e0fe351d70b10e47a36fd9850d63583ff9642551f8":
                raise ValueError("SKILL_ADMISSION:installed-reader-bytes-changed")
            request = {"root": str(ROOT), "entry": str(Path(__file__).resolve()), "skill": "vdd", "argv": sys.argv[1:]}
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            response = subprocess.run([sys.executable, "-B", "-P", str(reader), "consume"],
                                      input=json.dumps(request).encode("utf-8"), stdout=subprocess.PIPE,
                                      cwd=reader.parent.parent, env=env, check=False)
            decision = json.loads(response.stdout)
            if response.returncode != 0:
                raise ValueError(decision.get("reason", "SKILL_ADMISSION:installed-reader-refused"))
        if decision["status"] == "legacy":
            if os.name == "nt" and ROOT == Path(r"C:\jpre25\r"):
                raise ValueError("SKILL_ADMISSION:registered-reader-required")
            require_admission(ROOT, "vdd", sys.argv[1:])
        elif decision["status"] == "admitted":
            from skill_admission_release import selected_reader
            caller = selected_reader()
            scoped = decision.pop("runtime_binding", None)
            if scoped is None:
                caller.require_runtime_component(ROOT, "vdd", decision.pop("caller_runtime"))
            else:
                current = {
                    "skill": "vdd", "run_id": decision["run_id"], "generation": decision["generation"],
                    "root": str(ROOT), "target": decision["input_fingerprint"], "certificate": decision["certificate"],
                    "core": caller.fingerprint(ROOT, "vdd")["sha256"],
                    "runtime": caller.runtime_fingerprint(ROOT, "vdd")["sha256"],
                    "contracts": caller.digest(caller.wire(caller._component_contract(ROOT, "vdd"))),
                    "tools": caller.tool_versions(), "environment": caller._component_environment(),
                }
                if current != scoped:
                    raise ValueError("SKILL_ADMISSION:initial-runtime-caller-binding-changed")
        elif decision["status"] != "fixture":
            raise ValueError("SKILL_ADMISSION:unknown-reader-result")
        if sys.argv[1:] == ["--admission-receipt"]:
            if decision["status"] != "admitted":
                raise ValueError("SKILL_ADMISSION:current-full-certificate-required")
            print(json.dumps(decision, sort_keys=True))
            raise SystemExit(0)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc), "authorizes": []}))
        raise SystemExit(1)
if __name__ == "__main__" and "--admission-only" not in sys.argv:
    from workflow_unit_budget import public_entry
    supervised_exit = public_entry("vdd", ROOT, sys.argv)
    if supervised_exit is not None:
        raise SystemExit(supervised_exit)
SCRIPTS = ROOT / ".agents" / "skills" / "vdd-execution-plan" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import semantic_feasibility_patch  # noqa: F401  # installs normative planned-new-file V7 rule
from semantic_compiler_authority import compile_plan
import semantic_compiler as semantic_compiler
from semantic_worker_transport_patch import HostWorkerStopped
from semantic_worker_errors import WorkerTransportError


def _configure_v1_reuse_from_git(ref: str, requirements: Path) -> None:
    """Bind V1 peer reuse to exact predecessor anchor text, never only a file path."""
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", ref):
        raise ValueError("V1 reuse Git reference is invalid")
    relative = requirements.resolve().relative_to(ROOT.resolve()).as_posix()
    completed = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"{ref}:{relative}"],
        check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if completed.returncode != 0:
        raise ValueError("V1 reuse predecessor source is unavailable")
    try:
        text = completed.stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("V1 reuse predecessor source is not UTF-8") from exc
    identities = {
        f"{relative}#{requirement_id}": semantic_compiler.sha256_bytes(source_text.encode("utf-8"))
        for requirement_id, source_text, _line in semantic_compiler._sections(text)
    }
    if not identities:
        raise ValueError("V1 reuse predecessor has no requirement anchors")
    semantic_compiler.configure_v1_reuse_predecessor_text_hashes(identities)


def _record_planning_decisions(*, prepared, request, result, out_dir):
    """AD-5: the native consumer records its own validated use, never adapter adoption."""
    if result.get('status') not in {'paused', 'plan-ready'}:
        return
    out_dir = out_dir.resolve()
    query = prepared.get('query_result', {})
    if not query.get('read_set'):
        return
    checkpoint = result.get('checkpoint')
    candidate_path = (Path(checkpoint['path']) if checkpoint else
                      out_dir / 'semantic-plan-bundle.v1.json')
    if not candidate_path.resolve().is_relative_to(out_dir.resolve()):
        raise ValueError('planning decision candidate outside compiler output')
    candidate = json.loads(semantic_compiler._artifact_io_path(candidate_path).read_text(encoding='utf-8'))
    if checkpoint:
        candidate = candidate['candidate']
    scopes = candidate.get('slice_hints', candidate.get('slices', []))
    uses = {}
    for scope in scopes:
        for key in ('production_owners', 'execution_snapshot_paths'):
            for name in scope.get(key, []):
                uses.setdefault(name.split('::', 1)[0], []).extend(scope['obligation_ids'])
    inputs = set(request['inputs'])
    record = out_dir / 'execution-record.md'
    if semantic_compiler._artifact_io_path(record).is_symlink() or not record.resolve().is_relative_to(out_dir.resolve()):
        raise ValueError('planning decision record outside compiler output')
    existing = semantic_compiler._artifact_io_path(record).read_text(encoding='utf-8') if semantic_compiler._artifact_io_path(record).exists() else ''
    lines = []
    for read in query['read_set']:
        name = read['path']
        source = (ROOT / name).resolve()
        if not source.is_relative_to(ROOT.resolve()):
            raise ValueError('planning decision source outside repository')
        current = None
        if semantic_compiler._artifact_io_path(source).is_file():
            with source.open('rb') as stream:
                current = 'sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest()
        observed = 'sha256:' + read['sha256'].removeprefix('sha256:')
        used = name in uses or name in inputs
        accepted = used and current == observed
        reason = ('verified source participates in validated contract scope' if accepted else
                  'source changed after observation; advice was not adopted' if current != observed else
                  'verified advice is not used by the validated contract scope')
        row = {'kind': 'planning-source-decision', 'consumer': 'vdd',
               'stage': query['stage'], 'task_id': request['task_id'],
               'episode_id': query['episode_id'], 'query_topic': request['query'],
               'raw_status': query.get('diagnostic', {}).get('raw_status'),
               'outcome': query['outcome'], 'path': name, 'sha256': read['sha256'],
               'read_identity': read['read_identity'], 'origin': read['origin'],
               'decision': 'accepted' if accepted else 'rejected', 'reason': reason,
               'actual_use': {'contract': candidate_path.relative_to(out_dir).as_posix(),
                   'effect': 'retained input/source/test scope' if accepted else 'excluded from scope adoption',
                   'obligation_ids': sorted(set(uses.get(name, [])))},
               'authority': 'observation-only', 'authorizes': []}
        line = json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n'
        if line not in existing:
            lines.append(line)
    if lines:
        record.parent.mkdir(parents=True, exist_ok=True)
        with record.open('a', encoding='utf-8', newline='\n') as stream:
            stream.writelines(lines)


from published_runtime_roles import isolated as _isolated_runtime_roles


@_isolated_runtime_roles
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--unit-timeout-seconds", type=int, default=1800,
                        help="Public supervisor total budget per independent unit (not whole compile)")
    parser.add_argument("--idle-timeout-seconds", type=int, default=600,
                        help="Public supervisor genuine-inactivity budget per unit")
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--profile", choices=("standard", "resumable", "self-hosted"), default="standard")
    parser.add_argument("--companion", type=Path, action="append", default=[])
    parser.add_argument("--worker-cache", type=Path)
    parser.add_argument("--task-bindings", type=Path,
                        help="Explicit versioned source-bound task data; never executable hooks")
    parser.add_argument("--source-scope", type=Path,
                        help="Explicit source/ADR-bound exact Phase planning scope; never worker permission")
    parser.add_argument("--v3-contract-repair", type=Path,
                        help="Explicit source-bound V3 candidate corrections; independent V4 remains required")
    parser.add_argument("--v3-contract-repair-addendum", type=Path,
                        help="Additional source-bound V3 corrections merged with the primary repair input")
    parser.add_argument("--repair-published-v3-from", type=Path,
                        help="Reuse validated V3 contracts of a plan-ready predecessor in a distinct successor")
    parser.add_argument("--published-v1-gap-extension", type=Path,
                        help="Append reviewed source-bound V1 gaps and inline V3 contracts to published repair")
    parser.add_argument("--published-v1-replacement", type=Path,
                        help="Replace explicitly reviewed source-bound V1 obligations with complete new V3 contracts")
    parser.add_argument("--published-v1-split", type=Path,
                        help="Split one explicitly reviewed source-bound V1 obligation into two complete contracts")
    parser.add_argument("--result-json", type=Path, help="Write the compiler result even on a caught failure")
    parser.add_argument("--recommendation-only", action="store_true")
    parser.add_argument("--admission-only", action="store_true",
                        help="Read-only source/recovery/consumer admission; future contracts remain pending")
    parser.add_argument("--execution-profile", default="standard",
                        help="Independent Quick Dev execution profile, checked by its owning policy")
    parser.add_argument("--stop-after", choices=("v3",),
                        help="Pause normally after V3, V3A and execution preflight; never enter V4")
    parser.add_argument("--resume-from", choices=("first-failed-stage",), default=None)
    parser.add_argument("--resume-planning-observation-from", type=Path,
                        help="Reference a returned host request.json or original Codex CLI rollout JSONL on normal resume")
    parser.add_argument("--resume-v1-predecessor-revision",
                        help="Full pre-existing Git commit for the V1 plan selected in the original CLI run")
    parser.add_argument("--resume-worker-session", type=Path,
                        help="Explicit original caller-session transcript for validated legacy V1 cache replay")
    parser.add_argument(
        "--v1-reuse-from-git-ref",
        help="Explicit Git predecessor whose unchanged requirement-anchor text may reuse V1 cache entries",
    )
    parser.add_argument(
        "--v1-reuse-from-plan", type=Path,
        help="Explicit plan-ready predecessor bundle whose V4-supported V1 obligations may be rebound per unchanged anchor",
    )
    parser.add_argument("--repair-timeout-seconds", type=int, help="Explicit per-repair worker budget")
    parser.add_argument(
        "--approved-v4-repair-cycles", type=int, default=0,
        help="Explicit maintainer-approved follow-up V4 repair cycles; each cycle permits three closed repairs",
    )
    parser.add_argument(
        "--v4-repair-approval-reference",
        help="Required non-empty maintainer approval reference when approving follow-up V4 repair cycles",
    )
    parser.add_argument("--repair-quick-dev-handoff-from", type=Path,
                        help="Repair execution bindings of a reviewed plan into a distinct successor")
    parser.add_argument("--handoff-test-root", help="Explicit task-owned test root; no business-directory default")
    parser.add_argument("--handoff-static-primary-slice", action="append", default=[],
                        help="Drop a redundant primary pytest OR filter for an explicitly bound slice only")
    parser.add_argument("--handoff-planned-test", action="append", default=[],
                        help="Declare an already-bound absent Q2 test only; requires handoff repair")
    parser.add_argument("--runtime-red-intent", action="append", default=[],
                        help="Explicit reviewed runtime intent to bind as expected RED; requires handoff repair")
    parser.add_argument("--handoff-windows-launcher-slice", action="append", default=[],
                        help="Explicit slice whose retained pytest regressions use the Windows py -3 launcher")
    parser.add_argument('--v1-classification-repair', type=Path,
                        help='Source-checked quality-to-constraint correction for an unpublished native resume')
    args = parser.parse_args()
    import semantic_phase_source_scope as phase_scope
    try:
        scope = phase_scope.load(ROOT, args.requirements, args.source_scope) if args.source_scope else None
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    import task_bindings
    try:
        index = semantic_compiler.build_source_index(ROOT, args.requirements, args.companion) if args.task_bindings else None
        if args.task_bindings and args.repair_quick_dev_handoff_from:
            parser.error('task bindings require semantic compilation; handoff retains its published input identity')
        bindings = task_bindings.load(ROOT, args.requirements, args.task_bindings, index,
            predecessor=args.repair_published_v3_from) if args.task_bindings else None
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    with phase_scope.session(ROOT, scope), task_bindings.session(ROOT, bindings):
        return _run(args, parser, scope)


def _run(args, parser, scope):
    if args.v1_classification_repair and (not args.resume_from or not args.resume_planning_observation_from or any((
            args.worker_cache,args.recommendation_only,args.admission_only,args.companion,
            args.repair_published_v3_from,args.repair_quick_dev_handoff_from,
            args.v1_reuse_from_git_ref,args.v1_reuse_from_plan,args.v3_contract_repair_addendum,
            args.published_v1_gap_extension,args.published_v1_replacement,args.published_v1_split,
            args.resume_worker_session,args.stop_after))):
        parser.error('V1 classification repair requires same-target unpublished ordinary resume and checked observation reference')
    if args.resume_v1_predecessor_revision and (not args.resume_planning_observation_from
            or args.resume_planning_observation_from.suffix != '.jsonl' or args.v1_classification_repair):
        parser.error("--resume-v1-predecessor-revision requires native CLI planning-observation resume")
    if args.resume_planning_observation_from and (not args.resume_from or any((
            args.worker_cache, args.recommendation_only, args.admission_only,
            args.repair_published_v3_from, args.repair_quick_dev_handoff_from,
            args.v1_reuse_from_git_ref, args.v1_reuse_from_plan))):
        parser.error("--resume-planning-observation-from requires ordinary native resume without alternate inputs")
    if args.resume_planning_observation_from and args.v3_contract_repair and any((
            args.companion, args.v3_contract_repair_addendum,
            args.published_v1_gap_extension, args.published_v1_replacement, args.published_v1_split)):
        parser.error("planning observation reference requires plain V3 candidate repair without alternate inputs")
    if args.admission_only and args.repair_quick_dev_handoff_from:
        parser.error("admission-only cannot combine handoff publication")
    if args.handoff_static_primary_slice and (not args.repair_quick_dev_handoff_from
            or args.handoff_planned_test or args.runtime_red_intent or args.handoff_windows_launcher_slice
            or args.handoff_test_root is not None):
        parser.error('static-primary repair requires handoff repair without other binding modes')
    if args.stop_after and any((args.worker_cache, args.recommendation_only,
            args.v3_contract_repair, args.repair_published_v3_from,
            args.repair_quick_dev_handoff_from)):
        parser.error("--stop-after requires ordinary compilation/resume, without fixture or contract repair modes")
    if args.resume_worker_session and (not args.resume_from or args.worker_cache or args.recommendation_only):
        parser.error("--resume-worker-session requires normal --resume-from without fixture/recommendation mode")
    if args.resume_worker_session and (args.repair_published_v3_from or args.repair_quick_dev_handoff_from or args.v3_contract_repair):
        parser.error("--resume-worker-session is limited to ordinary failed/unpublished compilation resume")
    if args.repair_published_v3_from and not args.v3_contract_repair:
        parser.error("--repair-published-v3-from requires --v3-contract-repair")
    if args.published_v1_gap_extension and not args.repair_published_v3_from:
        parser.error("--published-v1-gap-extension requires --repair-published-v3-from")
    if args.published_v1_replacement and not args.repair_published_v3_from:
        parser.error("--published-v1-replacement requires --repair-published-v3-from")
    if args.published_v1_split and not args.repair_published_v3_from:
        parser.error("--published-v1-split requires --repair-published-v3-from")
    if args.v3_contract_repair_addendum and not args.v3_contract_repair:
        parser.error("--v3-contract-repair-addendum requires --v3-contract-repair")
    if (args.runtime_red_intent or args.handoff_windows_launcher_slice) and not args.repair_quick_dev_handoff_from:
        parser.error("handoff runtime options require --repair-quick-dev-handoff-from")
    if args.handoff_planned_test and not args.repair_quick_dev_handoff_from:
        parser.error('--handoff-planned-test requires --repair-quick-dev-handoff-from')
    if args.handoff_planned_test and (args.runtime_red_intent or args.handoff_windows_launcher_slice
            or args.handoff_test_root is not None):
        parser.error('planned-test declarations cannot combine role, launcher or test-root repair')
    if args.repair_quick_dev_handoff_from:
        if any((args.companion, args.worker_cache, args.recommendation_only, args.resume_from,
                args.v1_reuse_from_git_ref, args.v1_reuse_from_plan, args.repair_timeout_seconds,
                args.approved_v4_repair_cycles, args.v4_repair_approval_reference,
                args.v3_contract_repair, args.repair_published_v3_from,
        args.published_v1_gap_extension, args.published_v1_replacement,
        args.published_v1_split,
        args.v3_contract_repair_addendum)):
            parser.error("handoff repair cannot combine semantic compilation or worker overrides")
        from quick_dev_handoff import publish_repair
        try:
            result = publish_repair(root=ROOT, requirements=args.requirements,
                predecessor=args.repair_quick_dev_handoff_from, out_dir=args.out_dir,
                test_root=args.handoff_test_root, runtime_red_intents=args.runtime_red_intent,
                windows_launcher_slices=args.handoff_windows_launcher_slice,
                planned_tests=args.handoff_planned_test,
                static_primary_slices=args.handoff_static_primary_slice)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            result = {"status": "repair-vdd", "reason": str(exc)}
        if args.result_json:
            args.result_json.parent.mkdir(parents=True, exist_ok=True)
            args.result_json.write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("status") == "plan-ready" else 1
    if args.repair_timeout_seconds is not None:
        if args.repair_timeout_seconds <= 0:
            parser.error("repair timeout must be positive")
        import semantic_worker_transport_patch as transport
        transport._REPAIR_TIMEOUT_SECONDS = args.repair_timeout_seconds
    if args.approved_v4_repair_cycles < 0:
        parser.error("approved V4 repair cycles must be non-negative")
    if args.approved_v4_repair_cycles and not (
        isinstance(args.v4_repair_approval_reference, str) and args.v4_repair_approval_reference.strip()
    ):
        parser.error("approved V4 repair cycles require --v4-repair-approval-reference")
    if args.v4_repair_approval_reference and not args.approved_v4_repair_cycles:
        parser.error("V4 repair approval reference requires approved V4 repair cycles")
    if args.repair_published_v3_from and any((
        args.companion, args.worker_cache, args.recommendation_only,
        args.v1_reuse_from_git_ref, args.v1_reuse_from_plan,
    )):
        parser.error("published V3 repair cannot combine worker, resume or source overrides")
    published = None
    extension = None
    replacement = None
    split = None
    dependency_revision = None
    if args.repair_published_v3_from:
        import semantic_v3_contract_repair as candidate_repair
        try:
            published = candidate_repair.load_published_predecessor(
                args.repair_published_v3_from, args.out_dir, args.requirements, ROOT)
            if args.profile != published["bundle"]["profile"]:
                raise ValueError("published V3 repair profile differs from predecessor")
            correction = candidate_repair.load_repair(args.v3_contract_repair, args.requirements)
            if args.v3_contract_repair_addendum:
                extra = candidate_repair.load_repair(args.v3_contract_repair_addendum, args.requirements)
                if "dependency_revision" in extra:
                    raise ValueError("dependency revision cannot be supplied as an addendum")
                correction = {**correction, "obligation_contracts": {
                    **correction["obligation_contracts"], **extra["obligation_contracts"]}}
            if "dependency_revision" in correction:
                if any((args.published_v1_gap_extension, args.published_v1_replacement,
                        args.published_v1_split, args.v3_contract_repair_addendum,
                        "test_path_replacements" in correction)):
                    raise ValueError("dependency revision cannot combine other semantic or binding repairs")
                dependency_revision = candidate_repair.prepare_dependency_revision(correction, published)
            published_v3 = candidate_repair.project_published_v3(published["bundle"])
            try:
                candidate_repair.validate_published_v3_projection(
                    published_v3, published["bundle"]["obligations"], ROOT)
            except ValueError as exc:
                # A published successor may contain a defect explicitly named
                # by this bounded V3 correction.  Defer only findings whose
                # obligation IDs are correction targets; the corrected
                # contract is still validated by the normal V3 worker gate
                # and all downstream stages.  Never suppress unrelated
                # predecessor findings.
                message = str(exc)
                targets = set(correction["obligation_contracts"])
                marker = "runtime-marker-ineligible:"
                if not message.startswith("published V3 projection is invalid: "):
                    raise
                findings = message.split(": ", 1)[1].split("; ")
                if not findings or any(
                    not item.startswith("v3-expected-red:failure_intents[")
                    or marker not in item
                    or item.rsplit(marker, 1)[1].split("=", 1)[0] not in targets
                    for item in findings
                ):
                    raise
            candidate_repair.install_published_v3_reuse(published_v3)
            replacement = None
            if args.published_v1_replacement:
                replacement = candidate_repair.load_v1_replacement(
                    args.published_v1_replacement, args.requirements,
                    published["source_index"], published["bundle"])
            if args.published_v1_split:
                split = candidate_repair.load_v1_split(
                    args.published_v1_split, args.requirements,
                    published["source_index"], published["bundle"])
                split_old = str(split["replaced_obligation_id"])
                if split_old in correction["obligation_contracts"]:
                    # The reviewed S34 correction was authored against the
                    # predecessor identity.  Once the bounded source split is
                    # admitted, project that correction only onto the
                    # source-bound replacement contracts; no other correction
                    # target may be rewritten implicitly.
                    translated = dict(correction["obligation_contracts"])
                    translated.pop(split_old, None)
                    translated.update(split["v3_contracts"])
                    correction = {
                        **correction,
                        "obligation_contracts": translated,
                    }
            replacement_map = {
                str(old_id): str(item["obligation_id"])
                for old_id, item in (replacement or {}).get("normalized_replacements", {}).items()
            }
            split_map = {
                str(split["replaced_obligation_id"]): [
                    str(item["obligation_id"]) for item in split["normalized_obligations"]
                ]
            } if split else {}
            if replacement and split:
                if set(replacement_map) & set(split_map):
                    raise ValueError("published V1 replacement and split overlap")
            candidate_repair.install_published_slice_partition(
                published["bundle"], {**replacement_map, **split_map},
                dependency_revision=dependency_revision is not None,
            )
            semantic_compiler.configure_v1_reuse_predecessor_plan(args.repair_published_v3_from.resolve())
            floor_targets = set(correction["obligation_contracts"])
            if split:
                floor_targets -= set(split_map[split["replaced_obligation_id"]])
            floor_targets &= {item["obligation_id"] for item in published["bundle"]["obligations"]}
            candidate_repair.install_published_v1_target_floor(published["bundle"], floor_targets)
            if args.published_v1_gap_extension:
                extension = candidate_repair.load_gap_extension(
                    args.published_v1_gap_extension, args.requirements,
                    published["source_index"], published["bundle"])
                candidate_repair.install_gap_extension(extension)
            reviewed_additions = set()
            if extension:
                reviewed_additions.update(extension["obligation_contracts"])
            if split:
                reviewed_additions.update(
                    item["obligation_id"] for item in split["normalized_obligations"]
                )
            if dependency_revision is None:
                candidate_repair.install_published_v4_reuse(published, reviewed_additions)
            else:
                candidate_repair.install_dependency_revision(published, dependency_revision)
            if replacement is not None:
                candidate_repair.install_v1_replacement(replacement)
            if split is not None:
                candidate_repair.install_v1_split(split)
            candidate_repair.install(correction)
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            parser.error(str(exc))
    if args.v1_reuse_from_git_ref:
        try:
            _configure_v1_reuse_from_git(args.v1_reuse_from_git_ref, args.requirements)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            parser.error(str(exc))
    if args.v1_reuse_from_plan:
        try:
            semantic_compiler.configure_v1_reuse_predecessor_plan(args.v1_reuse_from_plan.resolve())
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            parser.error(str(exc))
    import semantic_alignment_repair_patch as alignment
    alignment.configure_approved_v4_repair_cycles(args.approved_v4_repair_cycles)
    if args.v3_contract_repair and not args.repair_published_v3_from:
        if args.worker_cache or args.recommendation_only:
            parser.error("V3 candidate repair cannot combine fixtures or recommendation-only")
        import semantic_v3_contract_repair as candidate_repair
        try:
            state_path = args.out_dir / "compiler-state.v1.json"
            if semantic_compiler._artifact_io_path(state_path).exists() and json.loads(semantic_compiler._artifact_io_path(state_path).read_text(encoding="utf-8")).get("state") == "plan-ready":
                raise ValueError("V3 candidate repair requires a failed or unpublished output directory")
            correction = candidate_repair.load_repair(args.v3_contract_repair, args.requirements)
            if (args.resume_planning_observation_from or args.v1_classification_repair) and set(correction) != {
                    "schema", "requirements_sha256", "authorizes", "obligation_contracts"}:
                raise ValueError("planning observation reference requires the four-field plain V3 candidate repair")
            if "dependency_revision" in correction:
                raise ValueError("dependency revision requires a validated published predecessor")
            if args.companion and "source_index_sha256" not in correction:
                raise ValueError("V3 companion repair requires complete source-index identity and test path scope")
            candidate_repair.install(correction)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.error(str(exc))
    # ADR-0041: a thin read-only admission before any semantic worker or query.
    # Existing repair modes above retain their own no-worker admission contracts.
    from execution_preflight import inspect_admission
    admission = inspect_admission(semantic_compiler, ROOT, args.requirements,
        args.companion, profile=args.profile, execution_profile=args.execution_profile,
        recovery=args.out_dir if args.resume_from else None)
    if args.admission_only or admission["status"] == "blocked":
        result = {"status": "repair-vdd" if admission["status"] == "blocked" else "admission-only",
                  "admission": admission, "authorizes": []}
        if args.result_json:
            args.result_json.parent.mkdir(parents=True, exist_ok=True)
            args.result_json.write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(result, sort_keys=True))
        return 1 if admission["status"] == "blocked" else 0
    cache = None
    if args.worker_cache:
        value = json.loads(semantic_compiler._artifact_io_path(args.worker_cache).read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise SystemExit("worker cache must be a JSON object")
        cache = value
    prepared_query = None
    planning_decision_context = None
    planning_request = None
    try:
        # ADR-0048/AD-5: read-only advice precedes semantic scope, independent of governance.
        # Recommendation-only retains its existing side-effect-free contract.
        previous_worker = semantic_compiler.invoke_worker
        import semantic_resume_cache
        semantic_resume_cache.configure(root=ROOT, out_dir=args.out_dir, session=args.resume_worker_session)
        if args.v3_contract_repair and not args.repair_published_v3_from and "source_index_sha256" in correction:
            # Keep admission first and use the normal structured failure path;
            # invalid complete input must not depend on a device publication.
            candidate_repair.validate_active_input(
                semantic_compiler.build_source_index(ROOT, args.requirements, args.companion or ()),
                root=ROOT, companions=args.companion or ())
        if not args.recommendation_only and not args.worker_cache:
            sys.path.insert(0, str(ROOT))
            from scripts.toolchain.knowledge_query import adapter
            inputs = [p.resolve().relative_to(ROOT.resolve()).as_posix()
                      for p in [args.requirements, *(args.companion or [])]]
            planning_request = {
                "stage": "vdd-repair" if args.resume_from or args.v3_contract_repair or published else "vdd-create",
                "operation": "repair" if args.resume_from or args.v3_contract_repair or published else "create",
                "task_id": args.out_dir.resolve().relative_to(ROOT.resolve()).as_posix(),
                "inputs": inputs, "scope": list(dict.fromkeys([*inputs,
                    *(p for p, _h in scope.dependencies)])) if scope is not None else inputs,
                "query": "current source callers tests contracts " + " ".join(inputs),
                "record_path": args.out_dir.resolve().relative_to(ROOT.resolve()).as_posix() + "/execution-record.md"}
            if args.resume_planning_observation_from:
                from planning_observation_resume import reference
                prepared_query, planning_decision_context = reference(root=ROOT, out_dir=args.out_dir,
                    origin=args.resume_planning_observation_from, request=planning_request, profile=args.profile,
                    predecessor_revision=args.resume_v1_predecessor_revision)
            else:
                prepared_query = adapter.prepare_consumption(planning_request, ROOT)
            if prepared_query["status"] == "blocked":
                raise ValueError("PLANNING_QUERY_BLOCKED:" + prepared_query["query_result"]["reason_code"])
            def with_planning_context(**kwargs):
                kwargs["payload"] = {**kwargs["payload"], "planning_source_observations": prepared_query}
                kwargs["prompt"] += adapter.consumption_instructions(prepared_query)
                return previous_worker(**kwargs)
            semantic_compiler.invoke_worker = with_planning_context
        import semantic_v3_checkpoint
        classification_context = nullcontext()
        if args.v1_classification_repair:
            import semantic_v1_classification_repair as classification
            classification_input = classification.load(args.v1_classification_repair,
                root=ROOT,requirements=args.requirements,out_dir=args.out_dir)
            classification_context = classification.session(classification_input,
                root=ROOT,requirements=args.requirements,out_dir=args.out_dir)
        with classification_context, semantic_v3_checkpoint.session(
            root=ROOT, out_dir=args.out_dir,
            enabled=bool((args.stop_after or args.resume_from) and not args.worker_cache
                         and not published and not args.v3_contract_repair and not args.v1_classification_repair),
            resume=bool(args.resume_from),
        ):
            result = compile_plan(
                requirements=args.requirements,
                out_dir=args.out_dir,
                companions=args.companion,
                profile=args.profile,
                worker_cache=cache,
                recommendation_only=args.recommendation_only,
                resume_from=args.resume_from,
                stop_after=args.stop_after,
                published_v3_repair=published is not None,
                candidate_v3_repair=args.v3_contract_repair is not None,
            )
        if published is not None and result.get("status") == "plan-ready":
            current = json.loads((semantic_compiler._artifact_io_path(args.out_dir / "semantic-plan-bundle.v1.json")).read_text(encoding="utf-8"))
            if dependency_revision is not None:
                candidate_repair.check_dependency_revision(published["bundle"], current, dependency_revision)
                result["dependency_revision"] = {**dependency_revision["input"],
                    **dependency_revision["impact"], "authorizes": [], "v4_reuse": False}
            else:
                candidate_repair.check_unaffected_published_semantics(
                    published["bundle"], current, set(correction["obligation_contracts"]),
                    set(extension["obligation_contracts"]) if extension else set(),
                    {
                        **({old: item["obligation_id"] for old, item in replacement["normalized_replacements"].items()}
                           if replacement else {}),
                        **({split["replaced_obligation_id"]: [item["obligation_id"] for item in split["normalized_obligations"]]}
                           if split else {}),
                    })
        if published is not None and result.get("status") == "plan-ready":
            import published_runtime_roles
            published_runtime_roles.publish(args.out_dir, current)
        if prepared_query is not None:
            _record_planning_decisions(prepared=(planning_decision_context if planning_decision_context is not None
                                                else prepared_query), request=planning_request,
                                       result=result, out_dir=args.out_dir)
    except WorkerTransportError as exc:
        result = {"status": "repair-vdd", "stage": exc.stage, "repair_class": "transport",
                  "transport_category": exc.category, "attempts": exc.attempts,
                  "reason": str(exc), "authorizes": []}
    except HostWorkerStopped as exc:
        result = {"status": "repair-vdd", "stage": exc.stage, "reason": str(exc),
                  "transport_exit_code": exc.code, "authorizes": []}
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
        if published is not None and (semantic_compiler._artifact_io_path(args.out_dir / "compiler-state.v1.json")).is_file():
            from semantic_compiler_authority import _archive_repair_publications
            _archive_repair_publications(args.out_dir)
        result = {"status": "repair-vdd", "reason": str(exc)}
    semantic_compiler.invoke_worker = previous_worker
    if args.resume_planning_observation_from and prepared_query is not None:
        result["planning_observation_reuse"] = prepared_query
    result["admission"] = admission
    result["worker_cache_reuse"] = semantic_resume_cache.statistics()
    if scope is not None:
        result["source_scope"] = {"sha256": scope.identity, "authorizes": []}
    semantic_resume_cache.configure(root=ROOT, out_dir=args.out_dir, session=None)
    if args.result_json:
        args.result_json.parent.mkdir(parents=True, exist_ok=True)
        args.result_json.write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return result.get("transport_exit_code", 0 if result.get("status") in {"plan-ready", "recommendation-only", "paused"} else 1)


if __name__ == "__main__":
    raise SystemExit(main())
