"""Optional cross-process receipt retention for a trusted serial publisher."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import tempfile


def read_proof(api, root, reference):
    """Authenticate and parse the same bounded bytes for a retained decision."""
    if not isinstance(reference, dict) or set(reference) != {'path', 'sha256'}:
        api.fail('frozen-reference-shape')
    path = api.path(root, reference['path'])
    if not path.is_relative_to(root / 'logs'):
        api.fail('frozen-reference-changed')
    with api._cleanup_io_path(path, force=True).open('rb') as stream:
        raw = stream.read(api.JSON_RECORD_BYTES + 1)
    if len(raw) > api.JSON_RECORD_BYTES:
        api.fail('oversized-record')
    if api.digest(raw) != reference['sha256']:
        api.fail('frozen-reference-changed')
    return json.loads(raw.decode('utf-8'))


class CollectedSources(dict):
    reused = 0


class ReceiptTransaction:
    """ADR-0041. Only ordinary local receipts use these publication-scoped reads."""

    def __init__(self, api, root):
        self.api = api
        self.root = root
        self.candidates = {}
        self.contracts = {}
        self.attempts = {}
        self.runs = {}
        self.files = {}
        self.run_inputs = {}
        self.records = {}
        self.base = None
        self.active_attempt = None
        self.obligation = None
        self.consumers = {}
        self.recheck = {}

    def _observe(self, kind, key):
        self.consumers.setdefault((kind, key), set()).add(self.obligation)

    def run(self, reference):
        self.track(reference)
        return self.load_run(reference)

    def load_run(self, reference):
        from skill_baseline_continuation import _run_read
        key = (reference['path'], reference['sha256'])
        if key not in self.runs:
            self.runs[key] = _run_read(self.api, self.root, reference=reference)
        return self.runs[key]

    def inputs(self, reference):
        from skill_regression_orchestrator import _sealed_run_inputs
        from skill_baseline_continuation import _reference
        key = (reference['path'], reference['sha256'])
        if key not in self.run_inputs:
            run_file = self.api.path(self.root, reference['path'])
            inputs = _sealed_run_inputs(self.api, self.root, reference, run_file)
            gate = run_file.parents[1].relative_to(self.root).as_posix() + '.launch.json'
            inputs['launch'] = _reference(self.api, self.root, self.api.path(self.root, gate))
            self.run_inputs[key] = inputs
        for dependency in self.run_inputs[key].values():
            self.track(dependency)
        return self.run_inputs[key]

    def record(self, reference):
        key = (reference['path'], reference['sha256'])
        self.track(reference)
        if key not in self.records:
            self.records[key] = read_proof(self.api, self.root, reference)
        return self.records[key]

    def track(self, reference):
        key = (reference['path'], reference['sha256'])
        self._observe('file', key)
        self.files[key] = reference

    def candidate(self, names):
        key = tuple(names)
        self._observe('candidate', key)
        if key not in self.candidates:
            self.candidates[key] = self.api.candidate(self.root, list(key))
        return self.candidates[key]

    def contract(self, row):
        import skill_baseline_evidence as evidence
        key = self.api.wire(row)
        self._observe('contract', key)
        if key not in self.contracts:
            self.contracts[key] = (row, evidence.input_contract(self.api, self.root, row))
        return self.contracts[key][1]

    def remember_native(self, ref, native):
        # Called only after the ordinary original verifier authenticated this
        # exact attempt, its candidate, cycle and artifact closure.
        key = (ref['path'], ref['sha256'])
        self._observe('attempt', key)
        self.attempts[key] = native

    def native(self, ref):
        from skill_regression_orchestrator import _retained_native
        key = (ref['path'], ref['sha256'])
        self._observe('attempt', key)
        if key not in self.attempts:
            self.attempts[key] = _retained_native(self.api, self.root, ref, read_original=read_proof)
        return self.attempts[key]

    def current(self, entries):
        import skill_baseline_evidence as evidence
        from skill_regression_orchestrator import _retained_native
        affected = set()
        from skill_regression_orchestrator import _verify_retained_file
        # Every static projection depends on the same base snapshot. A changed
        # base needs a new parent evaluation, not a recheck using the old plan.
        for ref in (self.base or {}).values():
            try:
                _verify_retained_file(self.api, self.root, ref)
            except (ValueError, OSError):
                return False
        for key, reference in self.files.items():
            try:
                _verify_retained_file(self.api, self.root, reference)
            except (ValueError, OSError):
                affected.update(self.consumers['file', key])
        for names, value in self.candidates.items():
            if self.api.candidate(self.root, list(names)) != value:
                affected.update(self.consumers['candidate', names])
        for key, (row, value) in self.contracts.items():
            if evidence.input_contract(self.api, self.root, row) != value:
                affected.update(self.consumers['contract', key])
        for (path, digest), value in self.attempts.items():
            try:
                unchanged = _retained_native(self.api, self.root, {'path': path, 'sha256': digest}, read_original=read_proof) == value
            except (ValueError, OSError):
                unchanged = False
            if not unchanged:
                affected.update(self.consumers['attempt', (path, digest)])
        # A changed input between collection and sealing gets the untouched
        # projection for just the obligations that consumed it.
        return affected <= self.recheck.keys() and all(self.recheck[oid](entries) for oid in sorted(affected))


class ReceiptRetention:
    """The supervisor keeps the ephemeral key. Only writer acknowledgements cross groups.

    A restarted supervisor uses a new key and authenticates its first head in full.
    Sources and the final admission reader never consume this key or these hints.
    """

    def __init__(self, session_key, acknowledgement=None, *, admission_journal=None):
        if not isinstance(session_key, bytes) or len(session_key) != 32:
            raise ValueError("receipt retention requires a fresh 32-byte session key")
        # The serial supervisor supplies its own authoritative journal while
        # holding its ordinary lock. A writer acknowledgement alone is pending.
        self.admission_journal = Path(admission_journal).resolve() if admission_journal is not None else None
        self._local_receipt = None
        self._key = session_key
        self.ack = acknowledgement
        self.publication_error = None
        self._validated_reader = None
        self.base_proof = None
        self.verified = 0
        self.reused = 0

    def local_checkpoint(self):
        return self.ack and self._local_receipt == (os.getpid(), self.ack['tag'])

    def _tag(self, api, data):
        return hmac.new(self._key, api.wire(data), hashlib.sha256).hexdigest()

    def _reader(self, api):
        from skill_regression_modes import git_state
        return git_state(api, Path(__file__).resolve().parents[1], require_clean=True)

    def read(self, api, root, head):
        self.verified = self.reused = 0
        self.publication_error = None
        self._validated_reader = None
        self.base_proof = None
        try:
            self._validated_reader = self._reader(api)
            if not self.ack:
                return {}
            data = self.ack['binding']
            if not hmac.compare_digest(self._tag(api,data),self.ack['tag']):
                return {}
            if data['root'] != str(root) or data['head'] != head or data['reader'] != self._validated_reader:
                return {}
            packet = read_proof(api, root, data['proof'])
            if packet['head'] != head or packet['root'] != str(root) or packet['schema'] != 'toolchain.receipt-retention.v1':
                return {}
            entries = packet['entries']
            self.base_proof = packet.get('base_proof')
            return entries
        except (KeyError, TypeError, ValueError, OSError):
            return {}

    def publish(self, api, root, parent, head, entries):
        from skill_baseline_continuation import _reference
        if self._validated_reader is None or self._validated_reader != self._reader(api):
            api.fail('regression-receipt-retention-reader-changed')
        packet = {'schema':'toolchain.receipt-retention.v1','root':str(root),'parent':parent,
                  'head':head,'entries':entries,'base_proof':getattr(entries,'base_proof',None)}
        raw = api.wire(packet)
        relative = 'logs/skill-regression-receipt-retention/' + api.digest(raw) + '.json'
        file = api.path(root,relative,exists=False)
        file.parent.mkdir(parents=True,exist_ok=True)
        if not file.exists():
            # A complete content-addressed file is visible before acknowledgement.
            with tempfile.TemporaryDirectory(dir=file.parent) as temp:
                stage = Path(temp)/'proof.json'
                stage.write_bytes(raw)
                try:
                    stage.rename(file)
                except OSError:
                    if not file.is_file():
                        raise
        reference = _reference(api,root,file)
        if reference['sha256'] != api.digest(raw):
            api.fail('regression-receipt-retention-conflict')
        data = {'head':head,'root':str(root),'proof':reference,'reader':self._validated_reader}
        self.ack = {'binding':data,'tag':self._tag(api,data)}
        self._local_receipt = (os.getpid(), self.ack['tag'])
        self.reused = entries.reused
        self.verified = len(entries) - self.reused
