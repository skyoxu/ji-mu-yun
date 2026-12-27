"""ADR-0041: source-bound V1 replay, not a compiler program-counter restore.

Legacy caller-session results require the original native receipt and cache.
No response, timeout, log line or caller-authored state alone grants reuse.
All returned candidates still pass the normal current compiler validators.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Mapping

import semantic_compiler as sc
from semantic_worker_errors import WorkerTransportError

_legacy = None
_stats = {}
_PREFIX = ("You are a read-only semantic compiler worker. Do not modify files. "
           "Return JSON only. Do not invent requirements or runtime evidence.\n\n")
_ADVISORY = re.compile(r'(\nPlanning source observations \(advisory, not requirement authority\):\n)[^\n]*\n')


def configure(*, root: Path, out_dir: Path, session: Path | None):
    global _legacy, _stats
    _legacy = None
    _stats = {'source_content_replays': 0, 'legacy_v1_replays': 0}
    if session is None:
        return
    if session.is_symlink():
        raise ValueError('resume worker session must not be a symlink')
    session = session.resolve()
    root = root.resolve()
    if not out_dir.resolve().is_relative_to(root):
        raise ValueError('resume output scope must be inside repository')
    if not session.is_relative_to(root / 'logs') or session.is_symlink():
        raise ValueError('resume worker session must be an explicit repository logs directory')
    data = _read(session / 'session.json')
    if (data.get('schema') != 'jimuyun.host-session.v1' or data.get('authorizes') != []
            or not isinstance(data.get('repository_root'), str)
            or Path(data.get('repository_root', '')).resolve() != root):
        raise ValueError('resume worker session repository identity mismatch')
    requests = {}
    for path in sorted(session.glob('*/request.json')):
        request = _read(path)
        match = re.fullmatch(r'(v1-[A-Za-z0-9_.-]+)-[0-9a-f]{24}-last-message\.json',
                             Path(request.get('output_path', '')).name)
        if match:
            requests.setdefault(match[1], []).append((path, request))
    _legacy = (root, out_dir.resolve(), session, data['session_id'], requests)


def statistics():
    return dict(_stats)


def _planning_identity(prepared):
    """Compare fresh advice, excluding only per-output query bookkeeping."""
    from copy import deepcopy
    if prepared.get("status") != "prepared" or prepared.get("authorizes") != []:
        raise ValueError("published V4 requires current planning advice")
    value = deepcopy(prepared)
    query = value.get("query_result", {})
    if query.get("outcome") in ("blocked", "cancelled", "budget_exhausted"):
        raise ValueError("published V4 planning query blocked")
    query.pop("episode_id", None)
    query.get("result", {}).pop("request_id", None)
    for key in ("recorded_at", "intent_hash", "evidence_refs"):
        query.get("diagnostic", {}).pop(key, None)
    return sc.sha256_value(value)


def _witness_path(origin, relative):
    path = origin / relative
    if path.resolve() != path or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                                     for p in (path, *path.parents) if p.is_relative_to(origin)):
        raise ValueError("unsafe published V4 witness")
    return sc._artifact_io_path(path)


def _interrupted_siblings(root, out, origin):
    """Read lineage without granting replay. Revalidate it inside the supervisor."""
    out = out.resolve()
    out.relative_to(root.resolve())
    seen = {out}
    while origin is not None:
        if (origin.is_symlink() or getattr(origin, "is_junction", lambda: False)()
                or origin.resolve().parent != out.parent or origin.resolve() in seen):
            raise ValueError("published V4 requires a distinct interrupted sibling")
        origin = origin.resolve()
        seen.add(origin)
        if any(_witness_path(origin, p).exists() for p in (
                "semantic-plan-bundle.v1.json", "compiler-state.v1.json", PublishedV4.closed)):
            raise ValueError("published V4 origin must be interrupted and unpublished")
        data = _read(_witness_path(origin, PublishedV4.marker))
        prior = data.get("prior")
        if (data.get("schema") != "vdd.published-v4-input.v1" or data.get("authorizes") != []
                or data.get("out") != str(origin) or "prior" not in data
                or prior is not None and (not isinstance(prior, str) or not Path(prior).is_absolute())):
            raise ValueError("published V4 resume binding changed")
        yield origin, data
        origin = Path(prior) if prior else None


def published_budget_scope(root, out, origin):
    scope = out.resolve()
    for scope, _ in _interrupted_siblings(root, out, origin):
        pass
    return scope


class PublishedV4:
    """ADR-0041/0048: replay only native, fully covered source partitions.

    The fresh repair still validates its predecessor, obtains fresh advice,
    runs every other stage and independently checks the whole candidate.
    """
    marker = ".compiler-work/published-v4-input.v1.json"
    closed = ".compiler-work/published-v4-finished.v1.json"

    def __init__(self, root, out, origin, binding, prepared):
        self.out = out.resolve()
        self.out.relative_to(root.resolve())
        self.binding = binding
        self.prepared = prepared
        self.origins = []
        self.budget_scope = self.out
        for origin, data in _interrupted_siblings(root, self.out, origin):
            if (data.get("binding") != binding
                    or not isinstance(data.get("prepared"), dict)
                    or _planning_identity(data["prepared"]) != _planning_identity(prepared)):
                raise ValueError("published V4 resume binding changed")
            self.origins.append((origin, data["prepared"]))
            self.budget_scope = origin

    def finish(self):
        if sc._artifact_io_path(self.out / self.marker).exists():
            sc.atomic_json(self.out / self.closed, {"finished": True, "authorizes": []})

    def invoke(self, worker, **kwargs):
        from scripts.toolchain.knowledge_query.adapter import consumption_instructions
        stage, payload, prompt = kwargs["stage"], kwargs["payload"], kwargs["prompt"]
        if re.fullmatch(r"v4-source-chunk-[0-9]{2,}", stage) and kwargs.get("worker_cache") is None:
            sc.atomic_json(self.out / self.marker, {"schema": "vdd.published-v4-input.v1",
                "out": str(self.out), "binding": self.binding, "prepared": self.prepared,
                "prior": str(self.origins[0][0]) if self.origins else None, "authorizes": []})
            for origin, advice in self.origins:
                prior_input = {**payload, "planning_source_observations": advice}
                prior_prompt = prompt + consumption_instructions(advice)
                value = self._verified(origin, stage, prior_input, prior_prompt)
                if value is not None:
                    key = sc._worker_cache_key(stage, payload, prompt)
                    sc.atomic_json(self.out / ".compiler-work" / "published-v4-replays" / key,
                        {"origin": str(origin), "stage": stage, "input_sha256": sc.sha256_value(prior_input),
                         "prompt_sha256": sc.sha256_bytes(prior_prompt.encode()),
                         "result_sha256": sc.sha256_value(value), "authorizes": []})
                    _stats["published_v4_replays"] = _stats.get("published_v4_replays", 0) + 1
                    return value
        kwargs["payload"] = {**payload, "planning_source_observations": self.prepared}
        kwargs["prompt"] = prompt + consumption_instructions(self.prepared)
        return worker(**kwargs)

    @staticmethod
    def _verified(origin, stage, payload, prompt):
        from semantic_worker_transport_patch import _source_role_contract
        from semantic_compiler_gate import _worker_schema_findings
        input_sha, prompt_sha = sc.sha256_value(payload), sc.sha256_bytes(prompt.encode())
        work = Path(".compiler-work")
        path = _witness_path(origin, work / "worker-receipts" /
                            f"{stage}-{input_sha[7:19]}-{prompt_sha[7:19]}.json")
        if not path.exists():
            return None
        receipt = _read(path)
        if receipt.get("exit_status") != "ok" or receipt.get("schema_repair_attempted") is not False:
            return None
        cache = sc._worker_cache_key(stage, {"source_role_contract": _source_role_contract(stage),
                                            "input": payload, "prompt": prompt})
        output = sc._worker_cache_key(stage, payload)[:-5] + "-last-message.json"
        value = _read(_witness_path(origin, Path(".compiler-cache") / cache))
        message = _witness_path(origin, work / output)
        if (receipt.get("schema") != "vdd.semantic-worker-receipt.v1" or receipt.get("stage") != stage
                or receipt.get("worker_authority") != "read-only-semantic-candidate"
                  or receipt.get("authorizes") != [] or receipt.get("model") == "injected-worker-cache"
                  or receipt.get("prompt_version") != "vdd-ch456-semantic-worker.v1"
                  or any(not isinstance(receipt.get(k), str) or not receipt[k].strip()
                         for k in ("model", "model_version"))
                  or type(receipt.get("duration_ms")) is not int or receipt["duration_ms"] < 0
                or receipt.get("schema_valid") is not True or receipt.get("schema_findings") != []
                or receipt.get("input_sha256") != input_sha or receipt.get("prompt_sha256") != prompt_sha
                or receipt.get("result_sha256") != sc.sha256_value(value)
                or message.stat().st_size > 4 * 1024 * 1024
                or sc._parse_json_output(message.read_text(encoding="utf-8")) != value):
            raise ValueError("published V4 native witness mismatch")
        active = {o["obligation_id"] for o in payload["obligations"]}
        if (_worker_schema_findings("v4", value) or value["missing_obligation_ids"]
                or value["misaligned_acceptance_ids"] or value["invented_obligation_ids"]
                or value["repairs"] or not all(isinstance(x, str) for x in value["covered_obligation_ids"])
                or sorted(value["covered_obligation_ids"]) != sorted(active)):
            return None
        return value


def _read(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError('resume artifact missing, oversized or unsafe: ' + str(path))
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('resume artifact must be an object: ' + str(path))
    return value


def _digest_request(value):
    return 'sha256:' + hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                               separators=(',', ':')).encode()).hexdigest()


def content_identity(stage, payload, prompt, role_contract):
    """V1 explicitly extracts only its frozen source, not advisory query facts."""
    source = payload.get('source')
    if not stage.startswith('v1-') or not isinstance(source, Mapping):
        return None
    required = ('source_ref', 'source_text', 'text_sha256', 'requirement_id')
    if any(not isinstance(source.get(k), str) or not source[k] for k in required):
        return None
    if sc.sha256_bytes(source['source_text'].encode()) != source['text_sha256']:
        raise WorkerTransportError(stage, 'artifact-integrity', 0, 'V1 source text hash mismatch')
    # File identity/position is rechecked by V0A. A sibling anchor changing bytes
    # or lines must not invalidate extraction of an identical frozen section.
    source = {k: v for k, v in source.items() if k not in ('source_sha256', 'line', 'source_order')}
    semantic = {k: v for k, v in payload.items() if k != 'planning_source_observations'}
    semantic['source'] = source
    import task_bindings
    binding = task_bindings.description()
    if binding is not None:
        semantic['task_bindings_ref'] = binding
    prompt = _ADVISORY.sub(r'\1<current advisory; not extraction authority>\n', prompt)
    return {'schema': 'vdd.v1-source-replay.v1', 'stage': stage,
            'input': semantic, 'prompt': prompt, 'source_role_contract': role_contract}


def _path(out_dir, identity):
    return Path(out_dir) / '.compiler-cache' / 'source-replay' / (sc.sha256_value(identity)[7:] + '.json')


def save(*, out_dir, identity, value, origin):
    if identity is None:
        return
    path = _path(out_dir, identity)
    envelope = {'identity': identity, 'candidate': dict(value),
                'candidate_sha256': sc.sha256_value(value), 'origin': origin, 'authorizes': []}
    if path.exists():
        old = _read(path)
        if old['identity'] != identity or old['candidate_sha256'] != sc.sha256_value(value):
            raise WorkerTransportError(identity['stage'], 'artifact-integrity', 0, 'source replay candidate changed')
        return
    sc.atomic_json(path, envelope)


def lookup(*, root, out_dir, stage, payload, prompt, role_contract):
    identity = content_identity(stage, payload, prompt, role_contract)
    if identity is None:
        return None, identity
    path = _path(out_dir, identity)
    if path.exists():
        try:
            envelope = _read(path)
            value = envelope['candidate']
            if (envelope['identity'] != identity or not isinstance(value, dict)
                    or envelope['candidate_sha256'] != sc.sha256_value(value) or envelope.get('authorizes') != []):
                raise ValueError('source replay content binding mismatch')
        except (OSError, KeyError, ValueError) as exc:
            raise WorkerTransportError(stage, 'artifact-integrity', 0, str(exc)) from exc
        _stats['source_content_replays'] = _stats.get('source_content_replays', 0) + 1
        return value, identity
    if _legacy is None:
        return None, identity
    expected_root, expected_out, session, session_id, requests = _legacy
    if expected_root != Path(root).resolve() or expected_out != Path(out_dir).resolve():
        raise ValueError('resume cache scope mismatch')
    found = []
    # Explicit transcript inventory, never an adjacent-plan or latest-success scan.
    for request_path, request in requests.get(stage, []):
        output = Path(request.get('output_path', ''))
        if not re.fullmatch(re.escape(stage) + r'-[0-9a-f]{24}-last-message\.json', output.name):
            continue
        full = request.get('prompt', '')
        if not full.startswith(_PREFIX) or '\n\nINPUT:\n' not in full:
            continue
        prior_prompt, raw = full[len(_PREFIX):].rsplit('\n\nINPUT:\n', 1)
        if role_contract and not prior_prompt.endswith(role_contract):
            continue
        if role_contract:
            prior_prompt = prior_prompt[:-len(role_contract)]
        prior_payload = json.loads(raw)
        if content_identity(stage, prior_payload, prior_prompt, role_contract) != identity:
            continue
        call = request_path.parent
        if not (call / 'result.json').is_file() or not (call / 'response.json').is_file():
            continue  # An unconsumed answer is not an accepted native result.
        result, response = _read(call / 'result.json'), _read(call / 'response.json')
        if result.get('status') != 'returned':
            continue
        binding = _digest_request(request)
        cache_payload = {'source_role_contract': role_contract, 'prompt': prior_prompt, 'input': prior_payload}
        cache_path = expected_out / '.compiler-cache' / sc._worker_cache_key(stage, cache_payload)
        receipt_path = expected_out / '.compiler-work/worker-receipts' / (
            f"{stage}-{sc.sha256_value(prior_payload)[7:19]}-{sc.sha256_bytes(prior_prompt.encode())[7:19]}.json")
        try:
            value, receipt = _read(cache_path), _read(receipt_path)
            if (request.get('session_id') != session_id or request.get('request_id') != call.name
                    or not isinstance(request.get('repository_root'), str)
                    or Path(request.get('repository_root', '')).resolve() != expected_root
                    or output.resolve().parent != expected_out / '.compiler-work'
                    or request.get('mode') != 'read-only' or request.get('authorizes') != []
                    or request.get('schema') != 'jimuyun.host-request.v1'
                    or result.get('backend') != 'host-session'
                    or response.get('schema') != 'jimuyun.host-response.v1'
                    or any(x.get('request_sha256') != binding or x.get('request_id') != call.name
                           or x.get('authorizes') != [] for x in (result, response))
                    or response.get('session_id') != session_id
                    or sc._parse_json_output(response['output_text']) != value
                    or not output.is_file() or output.is_symlink()
                    or sc._parse_json_output(output.read_text(encoding='utf-8')) != value
                    or receipt.get('stage') != stage or receipt.get('schema_valid') is not True
                    or receipt.get('schema') != 'vdd.semantic-worker-receipt.v1'
                    or receipt.get('worker_authority') != 'read-only-semantic-candidate'
                    or receipt.get('schema_findings') != [] or receipt.get('authorizes') != []
                    or receipt.get('exit_status') not in ('ok', 'cache-reused')
                    or receipt.get('input_sha256') != sc.sha256_value(prior_payload)
                    or receipt.get('prompt_sha256') != sc.sha256_bytes(prior_prompt.encode())
                    or receipt.get('result_sha256') != sc.sha256_value(value)):
                raise ValueError('legacy source replay witness mismatch')
        except (OSError, KeyError, ValueError) as exc:
            raise WorkerTransportError(stage, 'artifact-integrity', 0, str(exc)) from exc
        found.append(value)
    if not found:
        return None, identity
    if any(value != found[0] for value in found[1:]):
        raise WorkerTransportError(stage, 'artifact-integrity', 0, 'ambiguous legacy source replay')
    # No cache/receipt is synthesized here. Current native validation owns replay.
    _stats['legacy_v1_replays'] = _stats.get('legacy_v1_replays', 0) + 1
    return found[0], identity
