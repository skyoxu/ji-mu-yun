"""Batch the current cycle-lineage discovery for one retained-parent validation."""
import hashlib
import json
from pathlib import Path


class AuthorityViewChanged(Exception):
    pass


class CurrentScopes:
    def __init__(self, api):
        self.api = api
        self.folders = {}
        self.banks = {}
        self.cycles = {}

    def registered(self, root, registry):
        if root not in self.cycles:
            self.cycles[root] = registry(self.api, root)
        return self.cycles[root]

    def _bytes(self, root, file):
        path = self.api.path(root, file.relative_to(root).as_posix(), exists=False)
        with self.api._cleanup_io_path(path, force=True).open('rb') as stream:
            raw = stream.read(self.api.JSON_RECORD_BYTES + 1)
        if len(raw) > self.api.JSON_RECORD_BYTES:
            raise ValueError('record too large for scoped discovery')
        return raw

    def _bank(self, root, key):
        from skill_baseline_continuation import _bank_path
        # Non-cycle banks may be redirected to an external owner. The ordinary
        # guard resolves those. Only simple local names can enter this view.
        if not key.startswith('cycle-') or Path(key).name != key or '/' in key or '\\' in key:
            return False
        pair = root, key
        if pair not in self.banks:
            path = _bank_path(self.api, root, key)
            try:
                raw = self._bytes(root, path)
            except FileNotFoundError:
                self.banks[pair] = (None, True)
            else:
                value = json.loads(raw.decode('utf-8'))
                settled = isinstance(value, dict) and 'active_attempt' not in value
                self.banks[pair] = (hashlib.sha256(raw).digest(), settled)
        return self.banks[pair][1]

    def _inspect(self, root, file, known):
        from skill_baseline_continuation import _lineage_hints
        try:
            raw = self._bytes(root, file)
            value = json.loads(raw.decode('utf-8'))
            hints, malformed = _lineage_hints(value, known.get(file.stem, ''))
            if (malformed or not value.get('selectors') or not all(
                    self._bank(root, key) for key in value['banks'])):
                return None, None
            return tuple(s for s in hints if s), hashlib.sha256(raw).digest()
        except (OSError, ValueError):
            # Classification is optional. Forward uncertain input to the
            # original owner guard, including its existing rejection behavior.
            return None, None

    def candidates(self, root, folder, selector, known):
        from skill_baseline_continuation import _scope_overlaps
        if folder not in self.folders:
            rows = {file:self._inspect(root,file,known) for file in sorted(folder.glob('*.json'))}
            self.folders[folder] = root, rows
        _, rows = self.folders[folder]
        return [file for file,(hints,_) in rows.items()
                if not hints or any(_scope_overlaps(scope,selector) for scope in hints)]

    def verify(self, registry):
        from skill_baseline_continuation import _bank_path
        try:
            for root, cycles in self.cycles.items():
                if cycles != registry(self.api, root):
                    raise AuthorityViewChanged()
            for folder, (root, rows) in self.folders.items():
                if set(folder.glob('*.json')) != rows.keys():
                    raise AuthorityViewChanged()
                for file, (_, digest) in rows.items():
                    if digest is not None and hashlib.sha256(self._bytes(root,file)).digest() != digest:
                        raise AuthorityViewChanged()
            for (root,key), (digest, _) in self.banks.items():
                path = _bank_path(self.api, root, key)
                try:
                    actual = hashlib.sha256(self._bytes(root,path)).digest()
                except FileNotFoundError:
                    actual = None
                if actual != digest:
                    raise AuthorityViewChanged()
        except (OSError, ValueError) as error:
            raise AuthorityViewChanged() from error
