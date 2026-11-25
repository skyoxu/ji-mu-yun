"""ADR-0041/0062. Current-run journal, persistent dispatch ownership and event history."""
from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import threading
import time

from skill_receipt_plan import identity


AREA = 'logs/receipt-runs'
EMPTY_BANK = {'spent': 0, 'failures': 0}
ACTIVE = ('reserved', 'launching', 'returned', 'debt')
DDL = """
CREATE TABLE run(id TEXT PRIMARY KEY, version TEXT NOT NULL, fingerprint TEXT NOT NULL,
                 creator TEXT NOT NULL, waivers INTEGER NOT NULL, head INTEGER NOT NULL,
                 control TEXT NOT NULL, manifest TEXT NOT NULL, provenance TEXT NOT NULL);
CREATE TABLE attempt(id TEXT PRIMARY KEY, gid TEXT NOT NULL, state TEXT NOT NULL,
                     bank TEXT NOT NULL, prior TEXT NOT NULL, created REAL NOT NULL,
                     deadline REAL NOT NULL, pid INTEGER NOT NULL, members TEXT NOT NULL,
                     proof TEXT, end_bank TEXT, cost REAL NOT NULL DEFAULT 0,
                     diagnostic TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '{}');
CREATE INDEX attempts_by_group ON attempt(gid);
CREATE UNIQUE INDEX one_active_group ON attempt(gid) WHERE state IN ('reserved','launching','returned','debt');
CREATE TABLE receipt(id TEXT PRIMARY KEY, instance TEXT NOT NULL, attempt TEXT NOT NULL REFERENCES attempt(id),
                     outcome TEXT NOT NULL, UNIQUE(instance,attempt));
CREATE INDEX member_receipts ON receipt(instance);
CREATE TABLE event(request TEXT PRIMARY KEY, op TEXT NOT NULL, actor TEXT NOT NULL, time TEXT NOT NULL,
                   instance TEXT NOT NULL, target TEXT NOT NULL, reason TEXT NOT NULL,
                   original TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE certificate(head INTEGER PRIMARY KEY, reference TEXT NOT NULL);
CREATE TABLE input_watch(gid TEXT PRIMARY KEY, description TEXT NOT NULL, stamp TEXT NOT NULL);
"""


def utc():
    return datetime.now(timezone.utc).isoformat()


def caller():
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        system_directory=ctypes.WinDLL('kernel32',use_last_error=True).GetSystemDirectoryW
        system_directory.argtypes=(wintypes.LPWSTR,wintypes.UINT)
        system_directory.restype=wintypes.UINT
        buffer=ctypes.create_unicode_buffer(32768)
        if not 0<system_directory(buffer,len(buffer))<len(buffer):
            raise OSError('receipt-system-directory-unavailable')
        whoami=Path(buffer.value)/'whoami.exe'
        value = subprocess.check_output([str(whoami), '/user', '/fo', 'csv', '/nh'], encoding='oem')
        _, sid = next(csv.reader(value.splitlines()))
        if not re.fullmatch(r'S-1-[\d-]+', sid):
            raise ValueError('receipt-caller-token-unavailable')
        return sid
    return 'uid-' + str(os.getuid())


def directory(api, root, run):
    if (not isinstance(run, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,47}', run)
            or run in {'con', 'prn', 'aux', 'nul', *('com'+str(i) for i in range(10)), *('lpt'+str(i) for i in range(10))}):
        api.fail('receipt-invalid-run-id')
    return api.path(root, AREA + '/' + run, exists=False)


def slot_id(api,run,version,oid):
    return 'slot-' + identity(api,[run,version,oid])


@contextmanager
def fence(file, *, wait=0):
    """The OS releases our byte-range lock on process exit. Never unlink its inode."""
    file.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait
    with file.open('a+b') as stream:
        if not file.stat().st_size:
            stream.write(b'0')
            stream.flush()
        while True:
            stream.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (PermissionError, BlockingIOError, OSError) as error:
                if time.monotonic() >= deadline:
                    raise BlockingIOError('receipt-owner-fence-held') from error
                time.sleep(.03)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


class Journal:
    def __init__(self, api, root, run):
        self.api, self.root, self.id = api, root, run
        self._read_lock=threading.Lock()
        self._physical_reads={}
        self.directory = directory(api, root, run)
        self.file = api.path(root, (self.directory / 'journal.sqlite').relative_to(root).as_posix())
        with self.connection() as db:
            row = db.execute('SELECT * FROM run WHERE id=?', (run,)).fetchone()
            if row is None:
                api.fail('receipt-run-id-mismatch')
            self.version, self.fingerprint = row['version'], row['fingerprint']
            self.manifest = json.loads(row['manifest'])
            scope = {k: self.manifest[k] for k in ('names', 'all_members', 'members', 'groups')}
            if (identity(api, scope) != self.fingerprint or self.manifest['input_fingerprint'] != self.fingerprint
                    or self.version != self.manifest['source_version']):
                api.fail('receipt-manifest-binding')

    @classmethod
    def create(cls, api, root, run, manifest, provenance, waivers):
        path = directory(api, root, run)
        staging=api.path(root,'logs/receipt-run-creation',exists=False)
        with fence(staging/'locks'/(run+'.lock'),wait=30):
            if path.exists():
                api.fail('receipt-run-id-already-published')
            path.parent.mkdir(parents=True,exist_ok=True)
            # A crash here leaves only private metadata. Neither named nor
            # current resolution can observe or adopt an unpublished database.
            prepared=staging/'pending'/(run+'-'+secrets.token_hex(12))
            prepared.mkdir(parents=True,exist_ok=False)
            file=prepared/'journal.sqlite'
            try:
                db=sqlite3.connect(file)
                try:
                    db.executescript(DDL)
                    db.execute('INSERT INTO run VALUES(?,?,?,?,?,0,?,?,?)', (run, manifest['source_version'],
                        manifest['input_fingerprint'], caller(), int(waivers), 'running', _encode(manifest), _encode(provenance)))
                    db.commit()
                finally:
                    db.close()
                prepared.rename(path)
            finally:
                # Remove only this invocation's own unpublished files on an
                # ordinary failure. A hard stop leaves its staging evidence.
                if prepared.exists():
                    for leaf in ('journal.sqlite','journal.sqlite-journal'):
                        (prepared/leaf).unlink(missing_ok=True)
                    prepared.rmdir()
        return cls(api, root, run)

    @contextmanager
    def connection(self, *, write=False):
        db = sqlite3.connect(self.file.as_uri() + ('?mode=rw' if write else '?mode=ro'), uri=True,
                             timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            if hasattr(self, 'version'):
                bound = db.execute('SELECT id,version,fingerprint FROM run').fetchone()
                if tuple(bound or ()) != (self.id, self.version, self.fingerprint):
                    self.api.fail('receipt-journal-binding-changed')
            yield db
            db.commit()
        finally:
            db.close()

    @staticmethod
    def touch(db):
        db.execute('UPDATE run SET head=head+1')

    def slot(self, oid):
        return slot_id(self.api,self.id,self.version,oid)

    def record_verification(self,aid):
        with self._read_lock:
            self._physical_reads[aid]=self._physical_reads.get(aid,0)+1

    def verification_counts(self):
        with self._read_lock:
            return dict(self._physical_reads)

    def bank_key(self, gid):
        return 'receipt-' + identity(self.api, [self.id, self.fingerprint, gid])

    def bank(self, key):
        from skill_baseline_continuation import _bank_path
        file = _bank_path(self.api, self.root, key)
        return self.api.read_json(file) if file.exists() else dict(EMPTY_BANK)

    def lease(self, key):
        return self.api.path(self.root, 'logs/workflow-unit-budgets/skill-baseline/.leases/'+key+'.json', exists=False)

    def attempt(self, aid, db):
        row = db.execute('SELECT * FROM attempt WHERE id=?', (aid,)).fetchone()
        if row is None:
            self.api.fail('receipt-unknown-attempt')
        return dict(row)

    def expected_bank(self, db, gid):
        row = db.execute('SELECT end_bank FROM attempt WHERE gid=? AND end_bank IS NOT NULL ORDER BY rowid DESC LIMIT 1',
                         (gid,)).fetchone()
        return json.loads(row[0]) if row else dict(EMPTY_BANK)

    def reserve(self, aid, gid, requested, *, generation=None):
        group = self.manifest['groups'][gid]
        key = self.bank_key(gid)
        with self.connection(write=True) as db:
            if db.execute('SELECT control FROM run').fetchone()[0] != 'running':
                return []
            current=db.execute('SELECT count(*) FROM attempt WHERE gid=?',(gid,)).fetchone()[0]
            if generation is not None and generation!=current:
                return []
            if db.execute("SELECT 1 FROM attempt WHERE gid=? AND state IN ('reserved','launching','returned','debt')", (gid,)).fetchone():
                return []
            states = self.member_states(db)
            members = sorted(oid for oid in requested if oid in group['members']
                             and states[oid]['dispatchable'])
            if not members:
                return []
            before = self.expected_bank(db, gid)
            if self.bank(key) != before or self.lease(key).exists():
                self.api.fail('receipt-bank-or-live-lease-mismatch')
            if before['failures'] >= 2 or before['spent'] >= 1800:
                self.api.fail('receipt-native-budget-exhausted')
            count = db.execute("SELECT count(*) FROM attempt WHERE gid=? AND state!='unstarted'", (gid,)).fetchone()[0]
            if count >= 3:
                self.api.fail('receipt-native-attempt-limit')
            now = time.time()
            db.execute('INSERT INTO attempt(id,gid,state,bank,prior,created,deadline,pid,members) VALUES(?,?,?,?,?,?,?,?,?)',
                       (aid, gid, 'reserved', key, _encode(before), now, now + 1800-before['spent'],
                        os.getpid(), _encode(members)))
            self.touch(db)
        return members

    def phase(self, aid, previous, state, reason=''):
        with self.connection(write=True) as db:
            if previous=='reserved' and state=='launching':
                if db.execute('SELECT control FROM run').fetchone()[0]!='running':
                    self.api.fail('receipt-control-before-dispatch')
                row=self.attempt(aid,db)
                current=self.member_states(db)
                if any(current[oid]['skip'] or current[oid]['waiver'] for oid in json.loads(row['members'])):
                    self.api.fail('receipt-operator-decision-before-dispatch')
            if db.execute('UPDATE attempt SET state=?,diagnostic=? WHERE id=? AND state=?',
                          (state, reason, aid, previous)).rowcount != 1:
                self.api.fail('receipt-attempt-phase-conflict')
            self.touch(db)

    def debt(self, aid, reason, *, due):
        with self.connection(write=True) as db:
            row = self.attempt(aid, db)
            if row['state'] not in ACTIVE:
                return
            control = db.execute('SELECT control FROM run').fetchone()[0]
            detail=json.loads(row['detail'])
            if (row['state']!='debt' or row['diagnostic']!=reason or
                    due and (not detail.get('receipt_due') or control=='running')):
                detail.setdefault('first_error',reason)
                detail['receipt_due']=bool(due or detail.get('receipt_due'))
                db.execute("UPDATE attempt SET state='debt',diagnostic=?,detail=? WHERE id=?", (reason,_encode(detail),aid))
                if due and control == 'running':
                    db.execute("UPDATE run SET control='receipt-due'")
                self.touch(db)

    def settle(self, aid, verified):
        # The caller supplies the native verifier's observed run, frozen
        # membership and budget endpoints. A receipt cannot select its destination.
        with self.connection(write=True) as db:
            row = self.attempt(aid, db)
            group = self.manifest['groups'][row['gid']]
            if ((verified['run_id'], verified['source_version'], verified['input_fingerprint'], verified['attempt_id'],
                 verified['group_id'], sorted(verified['members']), verified['bank_key']) !=
                (self.id, self.version, self.fingerprint, aid, row['gid'], json.loads(row['members']), row['bank'])
                    or not set(verified['members']) <= set(group['members'])):
                self.api.fail('receipt-cross-run-or-attempt')
            ref = _encode(verified['reference'])
            if row['proof'] is not None:
                if row['proof'] != ref:
                    self.api.fail('receipt-conflicting-settlement')
                return False
            before, end = verified['prior'], verified['end']
            if (row['state'] not in ('launching', 'returned', 'debt') or before != json.loads(row['prior'])
                    or self.expected_bank(db, row['gid']) != before or self.bank(row['bank']) != end
                    or self.lease(row['bank']).exists()):
                self.api.fail('receipt-native-bank-settlement-mismatch')
            outcome = verified['outcome']
            for oid in verified['members']:
                receipt = 'receipt-' + identity(self.api, [self.id, aid, oid])
                db.execute('INSERT INTO receipt VALUES(?,?,?,?)', (receipt, oid, aid, outcome))
            detail=dict(verified['detail'])
            first_error=json.loads(row['detail']).get('first_error')
            if first_error:
                detail['first_error']=first_error
            db.execute('UPDATE attempt SET state=?,proof=?,end_bank=?,cost=?,detail=?,diagnostic=? WHERE id=?',
                       ('settled', ref, _encode(end), end['spent']-before['spent'], _encode(detail),
                        verified['detail'].get('cause',''), aid))
            if 'input_watch' in verified:
                db.execute('INSERT OR REPLACE INTO input_watch VALUES(?,?,?)',
                    (row['gid'],_encode(verified['input_watch']),verified['input_stamp']))
            self.touch(db)
            return True

    def record_report_loss(self, verified):
        """Retire a paid pass without rewriting its receipt or charging again."""
        aid = verified['attempt_id']
        with self.connection(write=True) as db:
            row = self.attempt(aid, db)
            receipts = db.execute('SELECT instance,outcome FROM receipt WHERE attempt=?', (aid,)).fetchall()
            if (row['state'] != 'settled' or verified['outcome'] != 'evidence-missing'
                    or (verified['run_id'],verified['source_version'],verified['input_fingerprint'],verified['group_id'],verified['bank_key'])
                        != (self.id,self.version,self.fingerprint,row['gid'],row['bank'])
                    or verified['reference'] != json.loads(row['proof']) or verified['end'] != json.loads(row['end_bank'])
                    or verified['prior'] != json.loads(row['prior']) or verified['end']['spent']-verified['prior']['spent'] != row['cost']
                    or sorted((r['instance'],r['outcome']) for r in receipts) != sorted((oid,'passed') for oid in verified['members'])):
                self.api.fail('receipt-loss-settlement-mismatch')
            detail = json.loads(row['detail'])
            if 'evidence_loss' not in detail:
                detail['evidence_loss'] = {'cause':'case-report-missing', 'observed_at':utc()}
                db.execute('UPDATE attempt SET detail=? WHERE id=?', (_encode(detail),aid))
                self.touch(db)

    def member_states(self, db):
        members = {oid: {**member, 'slot': self.slot(oid), 'history': [], 'skip': None, 'waiver': None,
                         'review': None, 'state': 'unexecuted', 'active_attempt': None}
                   for oid, member in self.manifest['members'].items()}
        for row in db.execute("SELECT r.*,json_extract(a.detail,'$.evidence_loss.cause') AS loss "
                              "FROM receipt r JOIN attempt a ON r.attempt=a.id ORDER BY a.rowid"):
            item = {k: row[k] for k in ('id','attempt','outcome')}
            if row['loss']=='case-report-missing':
                item.update(original_outcome=row['outcome'],outcome='evidence-missing')
            members[row['instance']]['history'].append(item)
        revoked = set()
        for row in db.execute("SELECT data,op FROM event WHERE op='revoke' ORDER BY rowid"):
            data = json.loads(row['data'])
            if row['op'] == 'revoke':
                revoked.add(data['grant'])
        for row in db.execute('SELECT request,op,instance,data,target FROM event ORDER BY rowid'):
            member = members.get(row['instance'])
            if member and row['request'] not in revoked and row['op'] in ('skip','waive','review'):
                if (row['op'] in ('waive','skip') and row['target'] not in (row['instance'],member['slot'])
                        and (not member['history'] or member['history'][-1]['id']!=row['target'])):
                    continue
                key = {'waive':'waiver', 'skip':'skip', 'review':'review'}[row['op']]
                member[key] = {'request': row['request'], **json.loads(row['data'])}
        for row in db.execute('SELECT id,state,members FROM attempt ORDER BY rowid'):
            if row['state'] in ACTIVE:
                for oid in json.loads(row['members']):
                    members[oid]['active_attempt'] = row['id']
                    members[oid]['state'] = {'reserved':'reserved', 'launching':'executing', 'returned':'pending-settlement',
                                             'debt':'unsettled'}[row['state']]
        for member in members.values():
            history = member['history']
            failed = max((i for i, r in enumerate(history) if r['outcome']=='failed'), default=-1)
            review = member['review']
            prefix = next((i for i in range(failed+3, len(history)+1) if failed>=0 and review
                           and all(r['outcome']=='passed' for r in history[i-2:i])
                           and identity(self.api, history[:i]) == review['prefix']), None)
            member['failure_open'] = failed >= 0 and prefix is None
            member['history_sha256'] = identity(self.api,history)
            if history and not member['active_attempt']:
                member['state'] = history[-1]['outcome']
            member['accepted_pass'] = member['state']=='passed' and not member['failure_open']
            confirmations = sum(r['outcome']=='passed' for r in history[-2:]) if len(history)>1 else 0
            member['review_eligible'] = member['failure_open'] and confirmations==2
            member['dispatchable'] = (not member['active_attempt'] and not member['accepted_pass']
                and not member['skip'] and not member['waiver'] and not (
                    member['failure_open'] and confirmations==2))
        return members

    def event(self, op, request, target, reason, *, data=None, scope=None):
        if not request or not reason or not reason.strip():
            self.api.fail('receipt-request-id-and-reason-required')
        actor = caller()
        data = dict(data or {})
        with self.connection(write=True) as db:
            meta = db.execute('SELECT * FROM run').fetchone()
            if meta['creator'] != actor or (op=='waive' and not meta['waivers']):
                self.api.fail('receipt-operator-authorization-required')
            states = self.member_states(db)
            exact = [oid for oid,m in states.items() if target in (oid, m['slot']) or any(
                h['id']==target for h in m['history'])]
            if len(exact) != 1:
                self.api.fail('receipt-exact-target-not-in-run')
            oid = exact[0]
            if scope is not None and oid not in scope:
                self.api.fail('receipt-exception-target-outside-requested-scope')
            prior = db.execute('SELECT * FROM event WHERE request=?', (request,)).fetchone()
            if prior:
                if (prior['op'], prior['target'], prior['actor'], prior['reason'], prior['data']) != (
                        op, target, actor, reason, _encode(data)):
                    self.api.fail('receipt-request-id-conflict')
                return
            if op == 'revoke':
                grant = db.execute('SELECT * FROM event WHERE request=?', (data.get('grant'),)).fetchone()
                if not grant or grant['instance']!=oid or grant['op'] not in ('skip','waive'):
                    self.api.fail('receipt-revocation-target-mismatch')
            elif op == 'review':
                history = states[oid]['history']
                if (not states[oid]['failure_open'] or len(history)<3
                        or [x['outcome'] for x in history[-2:]] != ['passed','passed']
                        or data.get('prefix') != identity(self.api, history)
                        or not isinstance(data.get('impact'),str) or not data['impact'].strip()
                        or not isinstance(data.get('protection'),list) or not data['protection']):
                    self.api.fail('receipt-protected-two-confirmation-prefix-required')
                self.protection(data)
            elif op not in ('skip','waive'):
                self.api.fail('receipt-unknown-exception-action')
            original={k:states[oid][k] for k in ('state','failure_open','active_attempt','history_sha256','waiver','skip')}
            db.execute('INSERT INTO event VALUES(?,?,?,?,?,?,?,?,?)', (request, op, actor, utc(), oid, target,
                       reason, _encode(original), _encode(data)))
            self.touch(db)

    def protection(self, data):
        from skill_baseline_continuation import file_sha256
        for ref in data['protection']:
            if (not isinstance(ref,dict) or set(ref)!={'path','sha256'}
                    or not isinstance(ref['sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',ref['sha256'])):
                self.api.fail('receipt-protection-reference-shape')
            file = self.api.path(self.root, ref['path'])
            if file_sha256(self.api,file)!=ref['sha256']:
                self.api.fail('receipt-protection-evidence-changed')

    def status(self, db):
        meta = db.execute('SELECT head,control,creator,waivers,provenance FROM run').fetchone()
        members = self.member_states(db)
        attempts = [dict(row) for row in db.execute('SELECT a.*,'
            '(SELECT r.outcome FROM receipt r WHERE r.attempt=a.id LIMIT 1) AS native_outcome FROM attempt a ORDER BY a.rowid')]
        for row in attempts:
            for key in ('members','prior','end_bank','proof','detail'):
                if row[key] is not None:
                    row[key] = json.loads(row[key])
        for gid,group in self.manifest['groups'].items():
            history=[a for a in attempts if a['gid']==gid and a['state']!='unstarted']
            bank=self.expected_bank(db,gid)
            if len(history)>=3 or bank['spent']>=1800 or bank['failures']>=2:
                for oid in group['members']:
                    members[oid]['dispatchable']=False
                    members[oid]['budget_exhausted']=True
        required = [oid for oid, m in members.items() if m['required']]
        passed = [i for i in required if members[i]['accepted_pass']]
        waived = [i for i in required if i not in passed and members[i]['waiver']]
        pending = sorted(set(required) - set(passed) - set(waived))
        debts = [a['id'] for a in attempts if a['state'] in ACTIVE]
        return {'run_id': self.id, 'source_version': self.version, 'input_fingerprint': self.fingerprint,
                'head': meta['head'], 'control': meta['control'], 'all_members': self.manifest['all_members'],
                'groups':self.manifest['groups'],
                'creator': meta['creator'], 'waiver_policy': bool(meta['waivers']),
                'provenance': json.loads(meta['provenance']), 'required': len(required), 'members': members,
                'passes': passed, 'waived': waived, 'pending': pending, 'active_or_unsettled': debts,
                'physical_executions': sum(a['proof'] is not None for a in attempts),
                'settled_physical_proofs':sum(a['proof'] is not None for a in attempts),
                'settled_native_seconds': sum(a['cost'] for a in attempts), 'attempts': attempts,
                'events': [{**dict(r), 'data': json.loads(r['data']), 'original': json.loads(r['original'])}
                           for r in db.execute('SELECT * FROM event ORDER BY rowid')]}
