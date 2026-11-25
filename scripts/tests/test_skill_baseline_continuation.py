"""ADR-0041: real frozen continuation, immutable failures and bounded retries."""
import hashlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
import skill_baseline as baseline
import skill_baseline_continuation as frozen
from scripts.tests.test_skill_baseline import small_root, put, candidate_file, invoke


def _root(directory, *, flaky=False, permanent=False):
    root = small_root(directory)
    for relative in ('scripts/skill_baseline_continuation.py', 'scripts/sc/skill_replay_runtime.py',
                     'scripts/sc/skill_replay_windows_job.py'):
        target = root / relative; target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / relative).read_bytes())
    # ADR-0041: scratch storage and original evidence locations are independent.
    source = '''import json,os,sys
from pathlib import Path
def test_actual_fixture():
    assert len({'real','process'}) == 2
    request_path = Path(sys.orig_argv[sys.orig_argv.index('_collect') + 1])
    request = json.loads(request_path.read_text())
    attempt = request.get('frozen', {})
'''
    if flaky:
        source += "    if attempt.get('unit') == 'quick-dev:0':\n        assert attempt['attempt'] > 0\n"
    if permanent:
        source += "    if attempt.get('unit') == 'quick-dev:0':\n        assert attempt['attempt'] < 0\n"
    put(root, 'tests/test_feature.py', source)
    policy = baseline.read_json(root / baseline.POLICY)
    history = baseline.read_json(root / policy['bootstrap_history'])
    for value in history['skills'].values():
        value['families'][0]['tests'] = ['tests/test_feature.py::test_actual_fixture']
    put(root, policy['bootstrap_history'], json.dumps(history))
    pointer, enrolled = candidate_file(root)
    boot = invoke(root, 'test', '--candidate', pointer.relative_to(root).as_posix(), '--out', 'logs/boot', '--bootstrap')
    assert boot.returncode == 0, boot.stdout + boot.stderr
    return root, pointer, enrolled


def _run(root, candidate, name, *extra):
    return invoke(root, 'test', '--candidate', candidate.relative_to(root).as_posix(), '--out', 'logs/' + name,
                  '--frozen-session', '--defer-admission', *extra)


def _session(root, name):
    return frozen.evidence.read_session(baseline,root,'logs/'+name+'/session.json')


@pytest.mark.skipif(os.name!='nt',reason='Windows session sharing violations')
@pytest.mark.parametrize('failures',[1,5])
def test_session_file_sharing_is_bounded_and_preserves_first_error(tmp_path,monkeypatch,capsys,failures):
    import ctypes
    path=tmp_path/'session.json'
    errors=[]
    def reader(file):
        assert file==path
        if len(errors)<failures:
            error=ctypes.WinError(32 if not errors else 33)
            errors.append(error)
            raise error
        return {'status':'running'}
    delays=[]
    monkeypatch.setattr(frozen.evidence.time,'sleep',delays.append)
    if failures==1:
        assert frozen.evidence.read_session_file(path,reader)=={'status':'running'}
        assert len(delays)==1
    else:
        with pytest.raises(frozen.evidence.SessionReadRefused) as refused:
            frozen.evidence.read_session_file(path,reader)
        assert len(delays)==4 and refused.value.__cause__ is errors[0] and str(path) in str(refused.value)
    diagnostic=json.loads(capsys.readouterr().err)
    assert diagnostic['event']=='frozen-session-read-retry' and diagnostic['message']==str(errors[0])


def _bank(root, candidate, target='tests/test_feature.py'):
    key = baseline.digest(baseline.wire({'candidate': candidate, 'target': target, 'platform': baseline.platform_key()}))
    return root / 'logs/workflow-unit-budgets/skill-baseline' / (key + '.json')


def test_frozen_real_complete_measurement_and_normal_admit(tmp_path):
    root, candidate, enrolled = _root(tmp_path/'repo')
    before = (root/baseline.STORE/'current.json').read_bytes()
    result = _run(root, candidate, 'first')
    assert result.returncode == 0, result.stdout + result.stderr
    assert (root/baseline.STORE/'current.json').read_bytes() == before
    session = _session(root, 'first')
    assert session['status'] == 'complete' and all(u['state']=='passed' for u in session['units'].values())
    assert len(session['events']) == 2
    for unit in session['units'].values():
        actual = unit['attempts'][0]
        assert actual['outcome']=='passed'
        report = baseline.read_json(root/actual['source']['path'])
        assert report['frozen']['context_sha256']==session['context_sha256']
    approved = invoke(root, 'admit', '--measurement', 'logs/first/measurement.json')
    assert approved.returncode == 0, approved.stdout + approved.stderr
    assert invoke(root, 'check').returncode == 0


def test_frozen_retry_retains_failure_reuses_green_and_requires_two_confirmations_review(tmp_path):
    root, candidate, enrolled = _root(tmp_path/'repo', flaky=True)
    first = _run(root, candidate, 'first')
    assert first.returncode == 1
    initial = _session(root,'first'); original = initial['units']['quick-dev:0']['attempts'][0]
    good = initial['units']['vdd:0']['attempts'][0]
    failed_raw = {name:(root/ref['path']).read_bytes() for name,ref in original['artifacts'].items()}
    retry1 = _run(root,candidate,'retry1','--resume-from','logs/first/session.json','--retry-target','tests/test_feature.py')
    assert retry1.returncode == 1
    one = _session(root,'retry1')
    assert one['units']['quick-dev:0']['state']=='confirmation-required'
    assert one['units']['vdd:0']['attempts']==[good]
    assert not (root/'logs/retry1/measurement.json').exists()
    assert not (root/'logs/retry1/vdd').exists()
    retry2 = _run(root,candidate,'retry2','--resume-from','logs/retry1/session.json','--retry-target','tests/test_feature.py')
    assert retry2.returncode == 1
    two = _session(root,'retry2'); chain=two['units']['quick-dev:0']['attempts']
    assert [r['outcome'] for r in chain]==['failed','passed','passed']
    assert two['status']=='review-required' and not (root/'logs/retry2/measurement.json').exists()
    assert all((root/original['artifacts'][n]['path']).read_bytes()==raw for n,raw in failed_raw.items())
    # Corrupting only terminal status cannot bypass the explicit review gate.
    terminal=root/'logs/retry2/session.json'; original_session=terminal.read_bytes()
    forged={**two,'status':'complete'};terminal.write_bytes(baseline.wire(forged))
    units={}
    for name, skill in enrolled['skills'].items():
        units[name]=[]
        for index,target in enumerate(skill['suite']['targets']):
            last=forged['units'][name+':'+str(index)]['attempts'][-1]
            units[name].append({'target':target,'nonce':last['nonce'],'source':last['source']['path'],'sha256':last['source']['sha256']})
    counterfeit={'schema':'toolchain.skill-baseline-measurement.v1','candidate':enrolled,
                 'predecessor':baseline.current(root),'bootstrap':False,'increments':{},'history':None,'units':units,
                 'continuation':{'session':{'path':'logs/retry2/session.json','sha256':baseline.digest(terminal.read_bytes())},
                 'context_sha256':two['context_sha256'],'prior_failed_attempts':1,'review':None}}
    put(root,'logs/missing-review-measurement.json',json.dumps(counterfeit))
    try:
        refused=invoke(root,'admit','--measurement','logs/missing-review-measurement.json')
        assert refused.returncode==1 and 'frozen-retry-review-required' in refused.stdout+refused.stderr
    finally:
        terminal.write_bytes(original_session)
    evidence = put(root,'logs/retry-impact.json',json.dumps({'kind':'controlled retry-fixture evidence','original_failure':'intentional attempt-zero assertion; no production authority'}))
    review = {'schema':frozen.REVIEW,'candidate_sha256':two['candidate_sha256'],'context_sha256':two['context_sha256'],
              'authorizes':[],'units':{'quick-dev:0':{'attempts_sha256':baseline.digest(baseline.wire(chain)),
              'decision':'accept-recorded-intermittency','impact_assessment':'This framework fixture deliberately fails attempt zero; both real confirmations completed and original failure remains visible.',
              'protection_evidence':[{'path':evidence.relative_to(root).as_posix(),'sha256':baseline.digest(evidence.read_bytes())}]}}}
    put(root,'logs/review.json',json.dumps(review))
    spent = _bank(root,enrolled).read_bytes()
    accepted = _run(root,candidate,'reviewed','--resume-from','logs/retry2/session.json','--retry-review','logs/review.json')
    assert accepted.returncode == 0, accepted.stdout+accepted.stderr
    assert _bank(root,enrolled).read_bytes()==spent
    measurement=baseline.read_json(root/'logs/reviewed/measurement.json')
    assert measurement['continuation']['prior_failed_attempts']==1
    assert measurement['units']['vdd'][0]['source']==good['source']['path']
    assert invoke(root,'admit','--measurement','logs/reviewed/measurement.json').returncode==0
    pointer=baseline.current(root)
    record=baseline.record(root,pointer['platforms'][baseline.platform_key()]['quick-dev'])
    assert record['continuation']['quality']=='prior-failures-retained'
    assert record['continuation']['prior_failed_attempts']==1
    assert baseline.read_json(_bank(root,enrolled))['failures']==1
    # G6: consume only the original owner's real verified closure; retain bytes.
    links=frozen.known_banks(baseline,root,'tests/test_feature.py')
    assert any(link.get('resolved_by_original_owner') is True for link in links)
    original_bank=_bank(root,enrolled).read_bytes()
    current=invoke(root,'run','--skill','quick-dev','--out','logs/current-after-owner',
        '--target','tests/test_feature.py')
    assert current.returncode==0,current.stdout+current.stderr
    assert _bank(root,enrolled).read_bytes()==original_bank


@pytest.mark.parametrize('change',['environment','source','input','report','reservation'])
def test_frozen_resume_rejects_inconsistent_or_unknown_context_before_launch(tmp_path,monkeypatch,change):
    root,candidate,enrolled=_root(tmp_path/'repo',flaky=True)
    assert _run(root,candidate,'first').returncode==1
    session=_session(root,'first')
    if change=='environment':monkeypatch.setenv('FROZEN_CONTEXT_MUST_MATCH','changed')
    elif change=='source':put(root,'shared.py','VALUE = 999\n')
    elif change=='input':put(root,'input-not-in-Core-fingerprint.json','{"changed":true}')
    elif change=='report':
        report=root/session['units']['vdd:0']['attempts'][0]['source']['path']
        report.write_bytes(report.read_bytes()+b'\n')
    else:
        bank=_bank(root,enrolled);value=baseline.read_json(bank);value['active_attempt']={'unknown':'must remain'}
        bank.write_bytes(baseline.wire(value))
    before=_bank(root,enrolled).read_bytes()
    stopped=_run(root,candidate,'no-launch','--resume-from','logs/first/session.json','--retry-target','tests/test_feature.py')
    assert stopped.returncode==1
    assert not (root/'logs/no-launch').exists()
    assert _bank(root,enrolled).read_bytes()==before


def test_frozen_second_failure_blocks_more_attempts_and_keeps_original_budget(tmp_path):
    root,candidate,enrolled=_root(tmp_path/'repo',permanent=True)
    assert _run(root,candidate,'first').returncode==1
    assert _run(root,candidate,'retry','--resume-from','logs/first/session.json','--retry-target','tests/test_feature.py').returncode==1
    bank=_bank(root,enrolled);raw=bank.read_bytes();value=baseline.read_json(bank)
    assert value['failures']==2 and value['spent']>0
    denied=_run(root,candidate,'denied','--resume-from','logs/retry/session.json','--retry-target','tests/test_feature.py')
    assert denied.returncode==1 and not (root/'logs/denied').exists()
    assert bank.read_bytes()==raw


def test_frozen_same_parent_cannot_fork_retry_history(tmp_path):
    root,candidate,enrolled=_root(tmp_path/'repo',flaky=True)
    assert _run(root,candidate,'first').returncode==1
    assert _run(root,candidate,'retry','--resume-from','logs/first/session.json','--retry-target','tests/test_feature.py').returncode==1
    before=_bank(root,enrolled).read_bytes()
    fork=_run(root,candidate,'fork','--resume-from','logs/first/session.json','--retry-target','tests/test_feature.py')
    assert fork.returncode==1 and _bank(root,enrolled).read_bytes()==before


def test_frozen_cleanup_uncertainty_keeps_reservation_and_cannot_be_a_pass(tmp_path,monkeypatch):
    root,candidate,enrolled=_root(tmp_path/'repo')
    import sc.skill_replay_runtime as transport
    real=transport.close_owned
    def uncertain(process):
        real(process)
        raise OSError('controlled cleanup confirmation failure')
    monkeypatch.setattr(transport,'close_owned',uncertain)
    key=baseline.digest(baseline.wire({'candidate':enrolled,'target':'tests/test_feature.py','platform':baseline.platform_key()}))
    with pytest.raises(OSError):
        frozen.run_unit(baseline,root,'tests/test_feature.py',root/'logs/unknown/quick-dev/0/0','',key,
                        {'controlled-negative-test':'no authority'})
    value=baseline.read_json(_bank(root,enrolled))
    assert 'active_attempt' in value
    result=baseline.read_json(root/'logs/unknown/quick-dev/0/0/exit.json')
    assert result['cleanup']=='unconfirmed'
    assert not (root/'logs/unknown/quick-dev/0/0/budget-end.json').exists()


def test_frozen_admit_rechecks_non_core_input_and_environment(tmp_path, monkeypatch):
    root,candidate,enrolled=_root(tmp_path/'repo')
    assert _run(root,candidate,'first').returncode==0
    before=(root/baseline.STORE/'current.json').read_bytes()
    monkeypatch.setenv('FROZEN_ADMISSION_CONTEXT_CHANGED','must refuse')
    denied=invoke(root,'admit','--measurement','logs/first/measurement.json')
    assert denied.returncode==1 and 'frozen-context-changed' in denied.stdout+denied.stderr
    assert (root/baseline.STORE/'current.json').read_bytes()==before


@pytest.mark.parametrize('change',['file','empty-directory'])
def test_frozen_explicit_log_inputs_bind_files_and_empty_directories(tmp_path,change):
    root,candidate,enrolled=_root(tmp_path/'repo',flaky=True)
    put(root,'logs/fixture/input.json','{"value":1}')
    put(root,'logs/input-manifest.json',json.dumps({'schema':'toolchain.regression-inputs.v1','roots':['logs/fixture']}))
    assert _run(root,candidate,'first','--frozen-inputs','logs/input-manifest.json').returncode==1
    before=_bank(root,enrolled).read_bytes()
    if change=='file':
        put(root,'logs/fixture/input.json','{"value":2}')
    else:
        (root/'logs/fixture/new-empty-input').mkdir()
    stopped=_run(root,candidate,'refused','--resume-from','logs/first/session.json','--retry-target','tests/test_feature.py')
    assert stopped.returncode==1 and not (root/'logs/refused').exists()
    assert _bank(root,enrolled).read_bytes()==before


def test_frozen_verification_failure_keeps_raw_failure_but_cannot_be_retried(tmp_path, monkeypatch):
    root,candidate,enrolled=_root(tmp_path/'repo')
    import sc.skill_replay_runtime as transport
    real=transport.close_owned
    def corrupt_after_exit(process):
        real(process)
        report=root/'logs/verify/quick-dev/0/0/case-report.json'
        if report.exists():
            value=baseline.read_json(report);value['nonce']='wrong-observer-nonce'
            report.write_bytes(baseline.wire(value))
    monkeypatch.setattr(transport,'close_owned',corrupt_after_exit)
    key=baseline.digest(baseline.wire({'candidate':enrolled,'target':'tests/test_feature.py','platform':baseline.platform_key()}))
    out=root/'logs/verify/quick-dev/0/0'
    binding={'fixture':'invalid observer must block'}
    with pytest.raises(ValueError,match='regression-failed'):
        frozen.run_unit(baseline,root,'tests/test_feature.py',out,'',key,binding)
    assert baseline.read_json(_bank(root,enrolled))['failures']==1
    assert (out/'case-report.json').exists() and (out/'budget-end.json').exists()
    with pytest.raises(ValueError,match='frozen-attempt-unconfirmed'):
        frozen.attempt(baseline,root,'tests/test_feature.py',out,binding)


def test_frozen_fresh_session_cannot_erase_failed_origin(tmp_path):
    root,candidate,enrolled=_root(tmp_path/'repo',flaky=True)
    assert _run(root,candidate,'first').returncode==1
    before=_bank(root,enrolled).read_bytes()
    denied=_run(root,candidate,'fresh')
    assert denied.returncode==1 and not (root/'logs/fresh').exists()
    assert _bank(root,enrolled).read_bytes()==before


def test_frozen_failure_cannot_escape_through_legacy_run_or_measurement(tmp_path):
    root,candidate,enrolled=_root(tmp_path/'repo',flaky=True)
    # Obtain a genuine earlier ordinary success; no frozen attempt exists yet.
    ordinary=invoke(root,'test','--candidate','logs/candidate.json','--out','logs/ordinary','--defer-admission')
    assert ordinary.returncode==0, ordinary.stdout+ordinary.stderr
    assert _run(root,candidate,'first').returncode==1
    before=_bank(root,enrolled).read_bytes()
    denied=invoke(root,'test','--candidate','logs/candidate.json','--out','logs/legacy-escape','--defer-admission')
    assert denied.returncode==1 and 'frozen-origin-requires-continuation' in denied.stdout+denied.stderr
    assert not (root/'logs/legacy-escape').exists() and _bank(root,enrolled).read_bytes()==before
    pointer=(root/baseline.STORE/'current.json').read_bytes()
    denied=invoke(root,'admit','--measurement','logs/ordinary/measurement.json')
    assert denied.returncode==1 and 'frozen-origin-requires-bound-measurement' in denied.stdout+denied.stderr
    assert (root/baseline.STORE/'current.json').read_bytes()==pointer
    assert _bank(root,enrolled).read_bytes()==before


def test_frozen_real_collector_observes_live_owned_job_identities(tmp_path,monkeypatch):
    root,candidate,enrolled=_root(tmp_path/'repo')
    import sc.skill_replay_runtime as transport
    actual=transport.start_owned;observations=[]
    def start(command,**options):
        process=actual(command,**options)
        job=getattr(process,'_tc_d1_job',None)
        if job is not None:
            observe=job.observe
            def observed(**kwargs):
                observations.append(process.poll() is None)
                return observe(**kwargs)
            job.observe=observed
        return process
    monkeypatch.setattr(transport,'start_owned',start)
    key=baseline.digest(baseline.wire({'candidate':enrolled,'target':'tests/test_feature.py','platform':baseline.platform_key()}))
    result=frozen.run_unit(baseline,root,'tests/test_feature.py',root/'logs/observe/quick-dev/0/0','',key,{'fixture':'real live observation'})
    assert result['target']=='tests/test_feature.py'
    if os.name=='nt':
        assert any(observations), 'Pin real creation identities before the leader exits.'
    assert baseline.read_json(root/'logs/observe/quick-dev/0/0/exit.json')['cleanup']=='confirmed'


def test_frozen_unknown_cleanup_preserves_actual_controller_error_and_reservation(tmp_path,monkeypatch):
    root,candidate,enrolled=_root(tmp_path/'repo')
    import sc.skill_replay_runtime as transport
    actual=transport.close_owned
    def uncertain(process):
        actual(process)
        raise OSError('controlled original cleanup observation error')
    monkeypatch.setattr(transport,'close_owned',uncertain)
    with pytest.raises((OSError,ValueError)):
        frozen.run(baseline,root,enrolled,'logs/controller-unknown')
    first_skill=next(iter(enrolled['skills']))
    error=baseline.read_json(root/('logs/controller-unknown/'+first_skill+'/0/0/controller-error.json'))
    assert error['exception_type']=='OSError' and error['message']=='controlled original cleanup observation error'
    assert error['unit']==first_skill+':0' and error['attempt']==0
    assert _session(root,'controller-unknown')['status']=='blocked'
    assert 'active_attempt' in baseline.read_json(_bank(root,enrolled))
    assert not (root/'logs/controller-unknown/measurement.json').exists()


def test_frozen_workflow_keeps_real_supervisor_environment_across_review_calls(tmp_path,monkeypatch):
    from scripts.tests.test_skill_baseline import native_python_flags
    root,candidate,enrolled=_root(tmp_path/'repo')
    monkeypatch.setenv('FROZEN_TEST_CONTROLLER_TRACE_ID','original-workflow')
    environment=dict(os.environ,PYTHONDONTWRITEBYTECODE='1')
    environment.pop(baseline.CHANNEL,None)
    def execute(*args):
        return baseline.subprocess.run([sys.executable,*native_python_flags(),str(root/'scripts/skill_baseline.py'),*args],
            cwd=root,env=environment,capture_output=True,text=True,timeout=180)
    measured=execute('test','--candidate','logs/candidate.json','--out','logs/stable-supervisor',
                     '--frozen-session','--defer-admission')
    assert measured.returncode==0,measured.stdout+measured.stderr
    session=_session(root,'stable-supervisor');original=(root/'logs/stable-supervisor/session.json').read_bytes()
    # A new review request changes the caller's trace, while the real workflow
    # supervisor remains alive with its original environment. No field is ignored.
    monkeypatch.setenv('FROZEN_TEST_CONTROLLER_TRACE_ID','later-review-request')
    denied=invoke(root,'admit','--measurement','logs/stable-supervisor/measurement.json')
    assert denied.returncode==1 and 'frozen-context-changed' in denied.stdout+denied.stderr
    admitted=execute('admit','--measurement','logs/stable-supervisor/measurement.json')
    assert admitted.returncode==0,admitted.stdout+admitted.stderr
    assert execute('check').returncode==0
    assert (root/'logs/stable-supervisor/session.json').read_bytes()==original
    assert os.environ['FROZEN_TEST_CONTROLLER_TRACE_ID']=='later-review-request'


# ADR-0041: actual source scope and guards remain unchanged by path arithmetic.
import stat
import subprocess
from pathlib import PureWindowsPath

def _context_path_fixture_api():
    def fail(message):raise ValueError(message)
    return SimpleNamespace(SKIP_PARTS={'__pycache__','.git'},STORE='.agents/skill-baselines/admissions',
        _cleanup_io_path=lambda file,force=False:Path(file),fail=fail,
        policy=lambda root:{'bootstrap_history':'history.json'},read_json=lambda file:json.loads(Path(file).read_text()),
        path=lambda root,name:Path(root)/name,CHANNEL='PRIVATE_CONTEXT_CHANNEL',
        digest=lambda raw:hashlib.sha256(raw).hexdigest(),wire=lambda value:json.dumps(value,sort_keys=True).encode())

def test_context_relative_spelling_matches_original_windows_path_operations():
    for root in [PureWindowsPath('C:/source'),PureWindowsPath('//?/C:/source'),PureWindowsPath('//server/share/source')]:
        for relative in ['.','docs','docs/sub directory','docs/'+'long-name-'*30]:
            directory=root/relative;prefix=directory.relative_to(root).as_posix()
            prefix='' if prefix=='.' else prefix+'/'
            for name in ['ACTUAL.md','.config','source with spaces.json','\u6e90\u6587\u4ef6.json','mixed-\u00e9.txt']:
                assert prefix+name==(directory/name).relative_to(root).as_posix()

def test_context_path_change_preserves_actual_sources_exclusions_metadata_and_git(tmp_path,monkeypatch):
    api=_context_path_fixture_api();root=tmp_path/'repo';root.mkdir();(root/'docs/sub directory').mkdir(parents=True)
    sources={'history.json':b'{"skills":{}}','docs/ACTUAL.md':b'Actual source',
             'docs/sub directory/source with spaces.json':b'{"source":true}'}
    for name,payload in sources.items():(root/name).write_bytes(payload)
    excluded=['logs/excluded','__pycache__/excluded','.git/excluded',api.STORE+'/excluded']
    for name in excluded:
        path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'Excluded derived data')
    subprocess.run(['git','-C',str(root),'init','-b','main'],capture_output=True,check=True)
    subprocess.run(['git','-C',str(root),'add','docs','history.json'],capture_output=True,check=True)
    subprocess.run(['git','-C',str(root),'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                    'commit','-qm','Actual context path fixture'],capture_output=True,check=True)
    monkeypatch.setattr(frozen.importlib.metadata,'distributions',lambda:[])
    original=Path.read_bytes
    def protected(path):
        if path.is_relative_to(root):assert path.relative_to(root).as_posix() not in excluded
        return original(path)
    monkeypatch.setattr(Path,'read_bytes',protected)
    value=frozen.context(api,root,{'skills':{}})
    for name,payload in sources.items():
        metadata=(root/name).lstat()
        assert value['inputs'][name]=={'mode':metadata.st_mode,'attributes':getattr(metadata,'st_file_attributes',0),
                                       'sha256':hashlib.sha256(payload).hexdigest()}
    assert not any(name.startswith(('logs/','.git/','__pycache__/',api.STORE+'/')) for name in value['inputs'])
    assert value['inputs']['.']['mode']==root.lstat().st_mode
    actual=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD','refs/heads/main'],text=True).splitlines()
    assert value['git']==actual

@pytest.mark.parametrize('fault',['reparse','object','unreadable'])
def test_context_path_change_cannot_bypass_reparse_object_or_read_failure(tmp_path,monkeypatch,fault):
    root=tmp_path/'repo';root.mkdir();(root/'history.json').write_text('{"skills":{}}');bad=root/'untrusted';bad.write_bytes(b'Actual protected source')
    original_stat=Path.lstat;original_read=Path.read_bytes
    def metadata(path,*args,**kwargs):
        if path==bad and fault!='unreadable':
            return SimpleNamespace(st_mode=stat.S_IFREG if fault=='reparse' else stat.S_IFIFO,
                st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT if fault=='reparse' else 0)
        return original_stat(path,*args,**kwargs)
    def protected(path):
        if path==bad:
            assert fault=='unreadable','Guarded objects cannot be read'
            raise PermissionError('Controlled current source read denial')
        return original_read(path)
    monkeypatch.setattr(Path,'lstat',metadata);monkeypatch.setattr(Path,'read_bytes',protected)
    expected=PermissionError if fault=='unreadable' else ValueError
    reason='current source read denial' if fault=='unreadable' else 'frozen-context-'+fault
    with pytest.raises(expected,match=reason):frozen.context(_context_path_fixture_api(),root,{'skills':{}})


def test_canonical_budget_prefix_preserves_every_binding_dimension():
    # ADR-0041: preserve the exact existing bank domain, not a new budget key.
    candidates=[{'skills':{}},{'skills':{'vdd':{'source':'\u4e2d\u6587 \U0001f512','bytes':[1,2,3]}}}]
    targets=['tests/test_a.py','tests/test_b.py::Group::test_x','tests/\u4e2d\u6587.py::test_"quoted"','a\\b\nline']
    for candidate in candidates:
        for platform in ('Windows-x64-py312','other-platform'):
            actual=frozen.evidence.budget_keys(baseline,candidate,targets,platform)
            expected={target:baseline.digest(baseline.wire({'candidate':candidate,'target':target,'platform':platform})) for target in targets}
            assert actual==expected
            assert len(set(actual.values()))==len(targets)
    candidate={'skills':{'vdd':{'revision':1}}}
    before=frozen.evidence.budget_keys(baseline,candidate,targets,'platform')
    candidate['skills']['vdd']['revision']=2
    after=frozen.evidence.budget_keys(baseline,candidate,targets,'platform')
    assert all(before[target]!=after[target] for target in targets)
    assert before==frozen.evidence.budget_keys(baseline,{'skills':{'vdd':{'revision':1}}},targets,'platform')


@pytest.mark.skipif(os.name!='nt',reason='Windows extended-path budget visibility regression')
def test_existing_long_path_budget_is_preserved_and_unknown_or_exhausted_budget_still_blocks(tmp_path):
    # ADR-0041: the logical spelling can report absent beyond MAX_PATH.
    suffix='b'*max(1,270-len(str(tmp_path/'logs/workflow-unit-budgets/skill-baseline'/('0'*64+'.json'))))
    root,candidate,enrolled=_root(tmp_path/suffix)
    bank=_bank(root,enrolled);physical=baseline._cleanup_io_path(bank,force=True)
    assert len(str(bank))>260 and physical.is_file()
    prior={'spent':47.25,'failures':0}
    physical.write_bytes(baseline.wire(prior))
    result=_run(root,candidate,'long-bank-real','--workers','1')
    assert result.returncode==0,result.stdout+result.stderr
    session=_session(root,'long-bank-real')
    key=bank.stem
    assert session['base_budgets'][key]==prior
    actual=baseline.read_json(bank)
    assert actual['spent']>=prior['spent'] and actual['failures']==0 and 'active_attempt' not in actual
    for index,blocked in enumerate(({'spent':actual['spent'],'failures':0,'active_attempt':{'nonce':'unsettled-test-reservation'}},
                                    {'spent':1800,'failures':0})):
        physical.write_bytes(baseline.wire(blocked));raw=physical.read_bytes()
        refused=_run(root,candidate,'blocked-long-bank-'+str(index),'--workers','1')
        assert refused.returncode!=0 and 'frozen-budget-unsettled-or-exhausted' in refused.stdout
        assert physical.read_bytes()==raw
