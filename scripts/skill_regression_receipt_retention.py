"""Optional cross-process receipt retention for a trusted serial publisher."""
import hashlib
import hmac
from pathlib import Path
import tempfile


class CollectedSources(dict):
    reused = 0


class ReceiptRetention:
    """The supervisor keeps the ephemeral key. Only writer acknowledgements cross groups.

    A restarted supervisor uses a new key and authenticates its first head in full.
    Sources and the final admission reader never consume this key or these hints.
    """

    def __init__(self, session_key, acknowledgement=None):
        if not isinstance(session_key, bytes) or len(session_key) != 32:
            raise ValueError("receipt retention requires a fresh 32-byte session key")
        self._key = session_key
        self.ack = acknowledgement
        self.publication_error = None
        self._validated_reader = None
        self.base_proof = None
        self.verified = 0
        self.reused = 0

    def _tag(self, api, data):
        return hmac.new(self._key, api.wire(data), hashlib.sha256).hexdigest()

    def _reader(self, api):
        from skill_regression_modes import git_state
        return git_state(api, Path(__file__).resolve().parents[1], require_clean=True)

    def read(self, api, root, head):
        from skill_baseline_continuation import _read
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
            packet = _read(api,root,data['proof'])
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
        self.reused = entries.reused
        self.verified = len(entries) - self.reused
