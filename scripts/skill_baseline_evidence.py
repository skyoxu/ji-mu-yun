"""Immutable shared inputs and explicit physical execution coverage contracts."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import hashlib,json,re
import errno
import os
import sys
import time

SESSION='toolchain.frozen-regression-session.v2'
CERTIFICATE='toolchain.frozen-regression-certificate.v2'
_CANDIDATE_IDENTITIES=ContextVar('regression_candidate_identities',default=None)
PROSPECTIVE_INPUT = ContextVar('regression_prospective_input', default=None)
_RETAINED_CANDIDATE_VIEWS=ContextVar('regression_retained_candidate_views',default=None)


_RETAINED_ATTEMPT_READER=ContextVar('regression_retained_attempt_reader',default=None)


@contextmanager
def retained_attempt_reader(reader):
    """Use the terminal owner's verified inputs only during startup checks."""
    token=_RETAINED_ATTEMPT_READER.set(reader)
    try:
        yield
    finally:
        _RETAINED_ATTEMPT_READER.reset(token)


def read_lineage_attempt(api,root,reference):
    reader=_RETAINED_ATTEMPT_READER.get() or verify_attempt
    return reader(api,root,reference)


@contextmanager
def candidate_identity_cache():
    """Memoize only canonical identities, within one orchestration operation."""
    token=_CANDIDATE_IDENTITIES.set({})
    try:
        yield
    finally:
        _CANDIDATE_IDENTITIES.reset(token)

@contextmanager
def retained_candidate_views(*, enabled=True):
    """ADR-0041: private parsed views scoped to one retained-proof preflight."""
    token=_RETAINED_CANDIDATE_VIEWS.set({} if enabled else None)
    try:
        yield
    finally:
        _RETAINED_CANDIDATE_VIEWS.reset(token)


def target_cases(skill,target):
    values={key:value for key,value in skill['suite']['cases'].items()
            if key==target or key.startswith(target+'::')}
    if not values:raise ValueError('Physical target has no declared case inventory')
    return values

def coverage_subjects(api,candidate):
    return {name:{'skill_sha256':api.digest(api.wire(skill)),
        'fingerprint_sha256':skill['fingerprint']['sha256'],
        'suite_sha256':skill['suite_sha256'],'targets':skill['suite']['targets'],
        'case_digests':{target:api.digest(api.wire(target_cases(skill,target)))
                        for target in skill['suite']['targets']}}
        for name,skill in candidate['skills'].items()}

def groups(api,candidate,context_sha256,profile):
    return groups_from_subjects(api,coverage_subjects(api,candidate),
        api.digest(api.wire(candidate)),context_sha256,profile)

def groups_from_subjects(api,subjects,candidate_sha256,context_sha256,profile):
    dedup=set(profile.get('deduplicate_targets',[]));buckets={}
    for skill,subject in subjects.items():
        for index,target in enumerate(subject['targets']):
            obligation=skill+':'+str(index)
            key=('shared',target) if target in dedup else ('single',obligation)
            buckets.setdefault(key,[]).append({'obligation':obligation,'skill':skill,
                'index':index,'target':target,'skill_sha256':subject['skill_sha256'],
                'fingerprint_sha256':subject['fingerprint_sha256'],'suite_sha256':subject['suite_sha256'],
                'case_digest':subject['case_digests'][target]})
    result={}
    for members in buckets.values():
        members=sorted(members,key=lambda item:item['obligation']);representative=members[0]['obligation']
        if len({item['case_digest'] for item in members})!=1:
            api.fail('physical-coverage-case-contract-mismatch')
        identity={'candidate_sha256':candidate_sha256,'context_sha256':context_sha256,
                  'target':members[0]['target'],'members':members}
        result[representative]={'physical_group_id':api.digest(api.wire(identity)),
            'target':members[0]['target'],'members':members}
    return result

def binding(api,session,snapshot,representative,index):
    group=session['physical_groups'][representative]
    return {'candidate_sha256':session['candidate_sha256'],'context_sha256':session['context_sha256'],
            'unit':representative,'attempt':index,'producer_root':snapshot['root'],
            'executable':snapshot['executable'],'physical_group_id':group['physical_group_id'],
            'physical_execution_id':api.digest(api.wire({'group':group['physical_group_id'],'attempt':index})),
            'coverage_obligations':[item['obligation'] for item in group['members']]}

def synchronize(session):
    for representative,group in session['physical_groups'].items():
        physical=session['units'][representative]
        for member in group['members']:
            unit=session['units'][member['obligation']]
            unit['attempts']=list(physical['attempts']);unit['state']=physical['state']
            unit['physical_representative']=representative

def store_candidate(api,root,candidate):
    raw=api.wire(candidate)+b'\n';digest=api.digest(raw)
    logical='logs/frozen-regression-inputs/'+digest+'.json'
    path=api.path(root,logical,exists=False);physical=api._cleanup_io_path(path,force=True)
    physical.parent.mkdir(parents=True,exist_ok=True)
    try:
        with physical.open('xb') as stream:
            stream.write(raw);stream.flush()
            import os
            os.fsync(stream.fileno())
    except FileExistsError:
        if physical.read_bytes()!=raw:api.fail('shared-candidate-content-conflict')
    return {'path':logical,'sha256':digest,'candidate_sha256':api.digest(api.wire(candidate))}

def read_candidate(api,root,reference):
    return _read_candidate_view(api,root,reference,_RETAINED_CANDIDATE_VIEWS.get() if 'receipt_run' in reference else None)


def _read_candidate_view(api,root,reference,views):
    expected='logs/frozen-regression-inputs/'+reference['sha256']+'.json'
    if 'receipt_run' in reference:
        from skill_receipt_store import directory
        folder=directory(api,root,reference['receipt_run'])/'inputs'
        expected=(folder/(reference['sha256']+'.json')).relative_to(root).as_posix()
    if reference['path']!=expected:api.fail('shared-candidate-location')
    file=api._cleanup_io_path(api.path(root,expected),force=True)
    before=None
    if views is not None and 'receipt_run' in reference:
        from skill_receipt_plan import file_stamp
        try:before=file_stamp(file)
        except OSError:pass
        cached=views.get(('receipt',str(file),reference['sha256'],reference['candidate_sha256']))
        if before is not None and cached and cached[0]==before:
            return cached[1]
    import os
    with file.open('rb') as stream:
        size=os.fstat(stream.fileno()).st_size
        if size>64*1024*1024:api.fail('oversized-candidate')
        raw=stream.read(size+1)
        if len(raw)!=size:api.fail('shared-candidate-corrupt')
    raw_identity=api.digest(raw)
    if raw_identity!=reference['sha256']:api.fail('shared-candidate-corrupt')
    # Authenticate the current bytes on every read. Only parsing is shared.
    location=(id(api),str(root),expected,raw_identity)
    cached=views.get(location) if views is not None else None
    if cached is not None:
        candidate,subject=cached
    else:
        candidate=json.loads(raw)
        identities=_CANDIDATE_IDENTITIES.get()
        key=(id(api),raw_identity)
        subject=identities.get(key) if identities is not None else None
        if subject is None:
            subject=api.digest(api.wire(candidate))
            if identities is not None:identities[key]=subject
    if subject!=reference['candidate_sha256']:
        api.fail('shared-candidate-subject')
    if before is not None:
        try:after=file_stamp(file)
        except OSError:after=None
        if before!=after:api.fail('shared-candidate-changed-during-read')
        views[('receipt',str(file),raw_identity,subject)]=(before,candidate)
        return candidate
    if views is not None and cached is None:
        if len(views)>=2:views.pop(next(iter(views)))
        views[location]=(candidate,subject)
    return candidate

class SessionReadRefused(PermissionError):
    """A frozen-session read still hit Windows sharing contention after retries."""


def read_session_file(file, reader):
    first = None
    for delay in (0.05, 0.1, 0.2, 0.4, None):
        try:
            return reader(file)
        except PermissionError as error:
            winerror = getattr(error, 'winerror', None)
            if os.name != 'nt' or not (winerror in (32, 33) or winerror is None and error.errno == errno.EACCES):
                raise
            if first is None:
                first = error
                # Keep the cause even if the next open succeeds. This is a
                # controller diagnostic, never a native case or receipt.
                sys.stderr.write(json.dumps({'event':'frozen-session-read-retry', 'file':str(file),
                    'exception_type':type(error).__name__, 'message':str(error)})+'\n')
            if delay is None:
                raise SessionReadRefused(str(file) + ': ' + str(first)) from first
            time.sleep(delay)


def read_session(api,root,path):
    session=read_session_file(api.path(root,path),api.read_json)
    if session.get('schema')==SESSION:
        candidate=read_candidate(api,root,session['candidate_ref'])
        if 'candidate' in session and session['candidate']!=candidate:
            api.fail('shared-candidate-inline-disagrees')
        session['candidate']=candidate
    return session

def write_session(api,root,path,session,*,replace=False):
    payload={key:value for key,value in session.items() if key!='candidate'}
    if session['schema']!=SESSION:payload=session
    elif session['candidate_ref']['candidate_sha256']!=session['candidate_sha256']:
        api.fail('shared-candidate-session-subject')
    api.atomic(path,payload,replace=replace)

def validate_groups(api,session,snapshot):
    expected=groups(api,session['candidate'],session['context_sha256'],snapshot['execution'])
    if session.get('physical_groups')!=expected:api.fail('physical-coverage-map-changed')
    for representative,group in expected.items():
        physical=session['units'][representative]
        for member in group['members']:
            logical=session['units'][member['obligation']]
            if (logical.get('physical_representative')!=representative
                    or logical['attempts']!=physical['attempts'] or logical['state']!=physical['state']):
                api.fail('physical-coverage-projection-mismatch')
    return expected

def representatives(session):
    return session.get('physical_groups',session['units'])

def failed_count(session):
    return sum(attempt['outcome']=='failed' for key in representatives(session)
               for attempt in session['units'][key]['attempts'])

def verify_certificate(api,data,admission=None):
    subjects=data['coverage_subjects']
    if not subjects or not all(isinstance(name,str) and re.fullmatch(r'[a-z][a-z0-9-]*',name) for name in subjects) or set(subjects)!=set(data['skills']):
        api.fail('physical-certificate-skill-domain')
    if any(subject['skill_sha256']!=data['skills'][name] for name,subject in subjects.items()):
        api.fail('physical-certificate-skill-subject')
    if admission is not None:
        name=admission['skill'];skill=admission['candidate_skill']
        own=coverage_subjects(api,{'skills':{name:skill}})[name]
        if subjects.get(name)!=own:api.fail('physical-certificate-coverage-subject')
    expected=groups_from_subjects(api,subjects,data['candidate_sha256'],data['context_sha256'],data['execution'])
    if data['physical_groups']!=expected:api.fail('physical-certificate-map')
    required={member['obligation'] for group in expected.values() for member in group['members']}
    if set(data['units'])!=required:api.fail('physical-certificate-missing-obligation')
    nonces=set()
    for key,group in expected.items():
        unit=data['units'][key]
        for index,attempt in enumerate(unit['attempts']):
            actual_id=api.digest(api.wire({'group':group['physical_group_id'],'attempt':index}))
            required_binding={'candidate_sha256':data['candidate_sha256'],'context_sha256':data['context_sha256'],
                'unit':key,'attempt':index,'producer_root':data['producer_root'],'executable':data['executable'],
                'physical_execution_id':actual_id,'physical_group_id':group['physical_group_id'],
                'coverage_obligations':[item['obligation'] for item in group['members']]}
            if (attempt['binding']!=required_binding
                    or attempt['nonce'] in nonces):api.fail('physical-certificate-attempt')
            nonces.add(attempt['nonce'])
        for member in group['members']:
            other=data['units'][member['obligation']]
            if ((other['skill'],other['index'],other['target'])!=(member['skill'],member['index'],member['target'])
                    or other.get('physical_representative')!=key or other['attempts']!=unit['attempts'] or other['state']!=unit['state']):
                api.fail('physical-certificate-projection')
    if failed_count(data)!=data['prior_failed_attempts']:api.fail('physical-certificate-failure-count')
    return data

def verify_proof_claim(api,data,admission,index,row,report):
    key=admission['skill']+':'+str(index)
    unit=data['units'].get(key)
    if unit is None or not unit['attempts']:api.fail('physical-proof-coverage-missing')
    attempt=unit['attempts'][-1]
    if (unit['target']!=row['target'] or attempt['nonce']!=row['nonce']
            or row.get('physical_execution_id')!=attempt['binding']['physical_execution_id']
            or row.get('coverage_obligation')!=key or report.get('frozen')!=attempt['binding']):
        api.fail('physical-proof-claim-mismatch')


def budget_keys(api,candidate,targets,platform):
    """ADR-0041: exact legacy SHA-256, with canonical prefix bytes shared locally.

    The byte snapshot exists only for this call. Files, candidate validation,
    ancestry, nonce, history and live-budget reads are never cached or omitted.
    Sorted canonical keys are candidate, platform, target, in that order.
    """
    raw=api.wire({'candidate':candidate,'platform':platform})
    prefix=hashlib.sha256(raw[:-1]+b',"target":')
    result={}
    for target in targets:
        state=prefix.copy();state.update(api.wire(target));state.update(b'}')
        result[target]=state.hexdigest()
    return result


# ADR-0041/ADR-0062, adopted regression architecture AD-2 through AD-10.
# V1/V2 above remain immutable historical protocols. V3 has separate current
# requests, sealed origin facts and per-obligation applicability claims.
PLAN = 'toolchain.skill-regression-plan.v3'
RUN = 'toolchain.skill-regression-run.v3'
OBSERVATION = 'toolchain.native-regression-unverified-observation.v1'
OBSERVATION_ACCOUNTING = 'toolchain.native-regression-observation-accounting.v1'
ATTEMPT = 'toolchain.skill-regression-attempt.v3'
COVERAGE = 'toolchain.skill-regression-coverage.v3'
MEASUREMENT = 'toolchain.skill-baseline-measurement.v2'
ADMISSION = 'toolchain.skill-admission.v2'
CURRENT_CERTIFICATE = 'toolchain.skill-regression-certificate.v3'


def _id(api, value):
    return api.digest(api.wire(value))


def catalog_rows(api, root, names, *, policy_=None):
    """One catalog; v1 keeps its required suite semantics and unknown inputs."""
    p = api.policy(root) if policy_ is None else policy_
    if 'catalog' in p:
        return [dict(row, consumers=[c for c in row['consumers'] if c['consumer'] in names])
                for row in p['catalog']['targets']
                if any(c['consumer'] in names for c in row['consumers'])]
    import skill_baseline_catalog as catalog
    result = {}
    for name in names:
        for index, selector in enumerate(p['skills'][name]['suites']):
            tid = catalog.target_id(selector)
            row = result.setdefault(selector, {'target_id':tid,'selector':selector,
                'contract_revision':'legacy-v1','actual_owner':'unknown',
                'required_by':[], 'consumers':[], 'dependency_contract':{'status':'unknown'},
                'environment_profile':{'status':'unknown'}, 'isolation':{'state_completeness':'unknown'},
                'resource_keys':[], 'grouping_constraints':{}})
            row['required_by'].append(name)
            row['consumers'].append({'consumer':name,'obligation_id':catalog.obligation_id(tid,name),
                'role':'primary','relationship':'required','legacy_index':index,
                'rationale':'Legacy mandatory suite; input completeness unknown'})
    return list(result.values())


LEGACY_CONTROLLED_PYTEST = 'controlled-pytest.v1'
CONTROLLED_PYTEST = 'controlled-pytest.v2'
EXECUTION_RECIPE = 'toolchain.pytest-execution-recipe.v2'
SCOPED_RESULT = 'toolchain.skill-regression-scoped-result.v1'
CONTROLLED_DISTRIBUTIONS = ('pytest','pluggy','colorama','iniconfig','packaging','pygments')
STARTUP_ENVIRONMENT = ('PYTEST_DISABLE_PLUGIN_AUTOLOAD','PYTEST_ADDOPTS','PYTEST_PLUGINS',
    'PYTHONUTF8','PYTHONIOENCODING','PYTHONDONTWRITEBYTECODE','PYTHONNOUSERSITE',
    'PYTHONCASEOK','PYTHONHASHSEED','JIMUYUN_RUN_LEGACY_WORKFLOW_TESTS',
    'PATH','PYTHONPATH','PYTHONHOME')


def environment_keys(profile):
    """ADR-0041: share exactly the sealed environment selection, including PATH."""
    declared=profile.get('environment_keys',[])
    keys=set(declared if isinstance(declared,list) else [])|{
        'PYTEST_DISABLE_PLUGIN_AUTOLOAD','PYTEST_ADDOPTS','PYTEST_PLUGINS',
        'PYTHONPATH','PYTHONHOME','PYTHONHASHSEED','PYTHONCASEOK','PATH'}
    if profile.get('execution_mode') in {CONTROLLED_PYTEST,LEGACY_CONTROLLED_PYTEST}:
        keys.update(STARTUP_ENVIRONMENT)
    return sorted(keys)


def execution_environment(api,root,profile,base):
    """A typed source declaration; never interpret metadata as a command."""
    import os,sys
    base=dict(base)
    if sys.flags.utf8_mode==1:base['PYTHONUTF8']='1'
    mode=profile.get('execution_mode')
    if mode is None:return dict(base)
    if mode not in {CONTROLLED_PYTEST,LEGACY_CONTROLLED_PYTEST}:api.fail('regression-unknown-execution-profile')
    import importlib.metadata
    names=set(profile.get('distributions',[]))|set(CONTROLLED_DISTRIBUTIONS)
    dependencies=sorted({str(Path(importlib.metadata.distribution(name).locate_file('')).resolve()) for name in names})
    # Explicit distribution roots permit declared user-installed dependencies
    # without executing user-site startup .pth files or loading optional plugins.
    result=dict(base,PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',PYTHONNOUSERSITE='1',
        PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=os.pathsep.join([str(root/'scripts'),str(root),*dependencies]))
    for name in ('PYTEST_ADDOPTS','PYTEST_PLUGINS'):result.pop(name,None)
    return result


def native_environment(api,root,profile,base):
    """ADR-0041: predict and launch the same child path context before sealing."""
    import os,sys
    environment=dict(base,PYTHONDONTWRITEBYTECODE='1')
    environment['PATH']=str(Path(sys.executable).parent)+os.pathsep+environment.get('PATH','')
    environment['PYTHONPATH']=str(root/'scripts')+os.pathsep+environment.get('PYTHONPATH','')
    return execution_environment(api,root,profile,environment)


def pytest_configuration(api,root,selectors):
    """Use only source-owned pytest configuration; never probe above root."""
    import os
    from _pytest.config.findpaths import load_config_dict_from_file
    directory=Path(os.path.commonpath([str((root/s.split('::',1)[0]).parent) for s in selectors]))
    while directory.is_relative_to(root):
        for name in ('pytest.toml','.pytest.toml','pytest.ini','.pytest.ini','pyproject.toml','tox.ini','setup.cfg'):
            file=directory/name
            if file.is_file() and load_config_dict_from_file(file) is not None:
                relative=file.relative_to(root).as_posix();api.path(root,relative)
                return {'path':relative,'sha256':api.digest(file.read_bytes())}
        if directory==root:break
        directory=directory.parent
    return None


def native_scratch(binding,producer):
    """Sealed owned short path, or the unchanged historical record geometry."""
    owned=binding.get('owned_scratch')
    if owned is None:return producer/'scratch'
    if (not isinstance(owned,dict) or set(owned)!={'schema','owner_root','path','owner_nonce','execution_root','output'}
        or owned.get('schema') not in {'toolchain.native-owned-scratch.v1','toolchain.native-owned-scratch.v2'}
        or owned.get('execution_root')!=binding.get('producer_root')
        or owned.get('output')!=producer.relative_to(Path(binding['producer_root'])).as_posix()
        or not isinstance(owned.get('owner_nonce'),str) or len(owned['owner_nonce'])!=48
        or any(c not in '0123456789abcdef' for c in owned['owner_nonce'])):
        raise ValueError('regression-owned-scratch-binding')
    owner=Path(owned['owner_root']);scratch=Path(owned['path'])
    if not owner.is_absolute() or '..' in owner.parts or scratch!=owner/'t':
        raise ValueError('regression-owned-scratch-binding')
    return scratch


def native_cache(binding,producer):
    """ADR-0041: new Windows owners keep explicit compilation paths short.

    Old raw recipe argv remains unchanged, including v1 owned scratch records.
    """
    owned=binding.get('owned_scratch')
    if owned and owned.get('schema')=='toolchain.native-owned-scratch.v2':
        native_scratch(binding,producer)  # Validate the existing owner binding.
        return Path(owned['owner_root'])/'c'
    return producer/'bytecode-cache'


def native_argv(binding,producer):
    """Versioned new recipe; old raw argv remains byte-for-byte readable."""
    root=Path(binding['producer_root']);argv=[binding['executable'],'-u','-B']
    recipe=binding.get('execution_recipe')
    if recipe is not None:
        if recipe!=EXECUTION_RECIPE:raise ValueError('regression-unknown-execution-recipe')
        if binding.get('execution_profile',{}).get('execution_mode') in {CONTROLLED_PYTEST,LEGACY_CONTROLLED_PYTEST}:argv.append('-S')
        argv+=['-X','pycache_prefix='+str(native_cache(binding,producer))]
    argv += [str(root/'scripts/skill_baseline.py'),'_collect',str(producer/'request.json'),str(producer/'case-report.json'),*binding['selectors'],
        '-v','-p','no:cacheprovider','--basetemp',str(native_scratch(binding,producer)),'-o','tmp_path_retention_policy=failed',
        '-o','tmp_path_retention_count=1','--junitxml',str(producer/'junit.xml')]
    if recipe is not None:
        configuration=binding.get('pytest_configuration')
        config=root/configuration['path'] if configuration else producer/'pytest.ini'
        argv+=['-c',str(config),'--rootdir',str(root),'--confcutdir',str(root)]
    return argv


# ADR-0041: absence is a diagnostic, never an incomplete executable contract.
INPUT_UNAVAILABLE = 'toolchain.regression-input-unavailable.v1'
INPUT_CONTRACT = 'toolchain.regression-input-contract.v1'


def inputs_unavailable(api, contract):
    schema=contract.get('schema')
    if schema not in {INPUT_CONTRACT,INPUT_UNAVAILABLE}:api.fail('regression-unknown-input-schema')
    if schema!=INPUT_UNAVAILABLE:return False
    if contract.get('complete') is not False or not contract.get('unavailable'):
        api.fail('regression-unavailable-input-shape')
    return True


def unavailable_claim(api, obligation, *, reference=None, attempt=None, fresh=False):
    contract=obligation['input_contract']
    if not inputs_unavailable(api,contract):api.fail('regression-inputs-not-unavailable')
    causes={item['cause'] for item in contract['unavailable']}
    result={'schema':'toolchain.skill-regression-claim.v3',
        'obligation_id':obligation['obligation_id'],'target_id':obligation['target_id'],
        'required_by':obligation['required_by'],
        'evidence_state':'incomplete' if reference else 'unavailable',
        'origin':('fresh' if fresh else 'reused') if reference else 'none',
        'cause':next(iter(causes)) if len(causes)==1 else 'mixed',
        'affected_obligations':[obligation['obligation_id']],
        'input_contract_sha256':_id(api,contract),'reasons':contract['reasons'],
        'references':([reference] if reference else [])+contract['unavailable'],
        'next_action':'restore-declared-inputs','authorizes':[]}
    if reference:result.update(attempt=reference,attempt_id=attempt['binding'].get('attempt_id',attempt['binding'].get('physical_execution_id')))
    return result


def current_distributions(api,requested,controlled,applicability):
    import importlib.metadata
    unavailable=[]
    plugins = {}
    plugin_names=set() if controlled else {d.metadata['Name'] for d in importlib.metadata.distributions()
        if any(ep.group=='pytest11' for ep in d.entry_points)}
    required_distributions=set(CONTROLLED_DISTRIBUTIONS) if controlled else set()
    selected_distributions=set(requested)|plugin_names|required_distributions
    if applicability:
        from skill_regression_applicability import distribution_closure
        selected_distributions=distribution_closure(selected_distributions)
    for name in sorted(selected_distributions):
        try:distribution = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            # The exception belongs to this one named distribution lookup only.
            unavailable.append({'kind':'distribution','name':name,'cause':'environment'})
            continue
        current = {}
        for item in distribution.files or []:
            if str(item).endswith(('.pyc','.pyo')): continue
            file = Path(distribution.locate_file(item)).resolve()
            if file.is_file(): current[str(item)] = api.digest(file.read_bytes())
        plugins[name] = {'version':distribution.version,'files':current}
    return plugins,unavailable


def resolution_namespace(api,root,specification,missing):
    recursive=True;kind='all'
    if isinstance(specification,dict):
        if set(specification)!={'path','recursive','kind'} or type(specification['recursive']) is not bool or specification['kind'] not in {'all','python'}:
            api.fail('regression-namespace-declaration')
        relative=specification['path'];recursive=specification['recursive'];kind=specification['kind']
    else:relative=specification
    base = api.path(root,relative,exists=False)
    # Exact declared absence remains diagnostic; never invent an empty namespace.
    if relative in missing or any(Path(m).is_relative_to(relative) for m in missing) and not base.exists():
        return None
    base = api.path(root,relative)
    names = []
    entries=base.rglob('*') if recursive else base.iterdir()
    for entry in sorted(entries):
        if set(entry.relative_to(base).parts) & api.SKIP_PARTS: continue
        if entry.suffix in {'.pyc','.pyo'}: continue
        if kind=='python' and not entry.is_dir() and entry.suffix.casefold() not in {'.py','.pyd','.dll'}:continue
        # Reparse points in a declared resolution namespace fail closed.
        api.path(root,entry.relative_to(root).as_posix())
        names.append([entry.relative_to(base).as_posix(), 'dir' if entry.is_dir() else 'file'])
    return {'declaration':specification,'entries':names}


def input_contract(api, root, row, *, policy_reader=None, namespace_reader=None, distribution_reader=None,
                   include_runner=True):
    """Conservative file closure plus explicit dynamic/config/data declarations.

    Completeness is an explicit source declaration. Static imports alone never
    promote an unknown cohort. Namespace listings bind negative import inputs.
    Interpreter/distribution bytes and requested environment are freshly read.
    """
    import os, platform, sys
    declaration = row.get('dependency_contract', {})
    profile = row.get('environment_profile', {})
    if isinstance(declaration.get('applicability'),str):
        policy = (policy_reader or api.policy)(root)
        declared=policy.get('catalog',{}).get('applicability_profiles',{}).get(declaration['applicability'])
        if not isinstance(declared,dict):api.fail('regression-applicability-profile-missing')
        declaration={**declaration,'applicability':declared}
    reasons = []
    if declaration.get('status') != 'complete': reasons.append('unknown-dependencies')
    if profile.get('status') != 'complete': reasons.append('unknown-environment')
    categories = ('implementation','fixtures','configuration','data','dynamic_inputs')
    if any(not isinstance(declaration.get(k), list) for k in categories):
        reasons.append('missing-dependency-categories')
    roots = declaration.get('namespace_roots')
    if not isinstance(roots, list) or not roots: reasons.append('unknown-resolution-namespace')
    if declaration.get('services') not in ([], None): reasons.append('service-requires-current-execution')
    selector = row['selector']
    sources = {selector.split('::',1)[0], *api.test_configuration(root,[selector])}
    for key in categories:
        sources.update(v for v in declaration.get(key,[]) if isinstance(v,str))
    sources.update(declaration.get('collector_rules',[]))
    if any(profile.get(k) for k in ('executables','git_refs','python_requirements')):
        from skill_regression_modes import source_inputs
        sources.update(source_inputs(profile))
    # ADR-0041: legacy receipts include the runner. A current-run receipt seals
    # the executor independently, retaining any runner code the test itself uses.
    sources.update(p for p in ('scripts/skill_case_collector.py','scripts/skill_baseline_evidence.py',
        'scripts/skill_baseline_continuation.py','scripts/skill_baseline_scheduler.py',
        'scripts/skill_baseline.py','scripts/workflow_unit_budget.py',
        'scripts/sc/skill_replay_runtime.py','scripts/sc/skill_replay_windows_job.py') if include_runner and (root/p).is_file())
    unavailable=[];missing=set()
    for category in categories:
        for relative in declaration.get(category,[]):
            # Reuse containment/reparse checks before checking exact absence.
            file=api.path(root,relative,exists=False)
            if not api._cleanup_io_path(file,force=True).exists():
                if file.relative_to(root).as_posix().startswith(('logs/',api.STORE+'/',api.COMPONENT_STORE+'/')):
                    api.fail('circular-or-private-input')
                missing.add(relative)
                unavailable.append({'kind':'file','category':category,'path':relative,
                    'cause':'component' if row.get('actual_owner') in {'shared','toolchain-component'} else 'unknown'})
    for relative in sorted(sources):api.path(root,relative,exists=relative not in missing)
    # Validate every obtainable source without presenting this partial inventory
    # as a complete contract when a required declared input is absent.
    inventory = api.dependency_closure(root, api.files(root, sorted(sources-missing)))
    namespaces = {}
    for specification in roots or []:
        value = (namespace_reader or resolution_namespace)(api,root,specification,missing)
        if value is not None:
            namespaces[_id(api,specification)] = value
    controlled=profile.get('execution_mode') in {CONTROLLED_PYTEST,LEGACY_CONTROLLED_PYTEST}
    requested=profile.get('distributions',['pytest','pluggy'])
    plugins,missing_distributions=(distribution_reader or current_distributions)(
        api,requested,controlled,bool(declaration.get('applicability')))
    unavailable.extend(missing_distributions)
    if profile.get('execution_mode') not in {None,CONTROLLED_PYTEST,LEGACY_CONTROLLED_PYTEST}:
        api.fail('regression-unknown-execution-profile')
    executable_sha256=api.digest(Path(sys.executable).read_bytes())
    configuration=pytest_configuration(api,root,[selector])
    if unavailable:
        unavailable=sorted(unavailable,key=lambda item:_id(api,item))
        return {'schema':INPUT_UNAVAILABLE,'complete':False,'selector':selector,
            'contract_revision':row['contract_revision'],'declaration':declaration,'profile':profile,
            'reasons':sorted({'declared-input-missing:'+item['path'] if item['kind']=='file'
                else 'distribution-unavailable:'+item['name'] for item in unavailable}),
            'unavailable':unavailable,**({'available_inputs':{'files':inventory,'namespaces':namespaces,
                'distributions':plugins,'executable_sha256':executable_sha256,'pytest_configuration':configuration}}
                if not include_runner else {})}
    effective_env=execution_environment(api,root,profile,os.environ)
    env_keys = profile.get('environment_keys',[])
    if not isinstance(env_keys,list): reasons.append('unknown-environment-keys'); env_keys=[]
    env_keys=environment_keys(profile)
    environment = {'platform':platform.platform(),'python':platform.python_version(),
        'executable':str(Path(sys.executable).resolve()),
        'executable_sha256':executable_sha256,
        'distributions':plugins, 'environment_sha256':_id(api,{k:effective_env.get(k) for k in env_keys}),
        'pythonpath':profile.get('import_search_path', ['.', 'scripts']), 'flags':{'optimize':sys.flags.optimize,'utf8':sys.flags.utf8_mode}}
    if controlled:environment['execution_mode']=CONTROLLED_PYTEST
    if any(profile.get(k) for k in ('executables','git_refs','python_requirements')):
        from skill_regression_modes import input_snapshot
        snapshot,missing_requirements=input_snapshot(api,root,profile)
        environment['launch_requirements']=snapshot
        reasons.extend(missing_requirements)
    result={'schema':'toolchain.regression-input-contract.v1', 'complete':not reasons,
        'reasons':sorted(set(reasons)), 'selector':selector,'contract_revision':row['contract_revision'],
        'declaration':declaration, 'profile':profile,'files':inventory,
        'namespaces':namespaces,'environment':environment,
        'cases':api.test_inventory(root,[selector]),'execution_recipe':EXECUTION_RECIPE,
        'pytest_configuration':configuration,'target_files':_target_files(api,root,row),
        'collector_semantics_version':'module.v1',
        'collector_semantics':_collector_semantics(api.path(root,'scripts/skill_case_collector.py').read_text(encoding='utf-8'))
            if (root/'scripts/skill_case_collector.py').is_file() else None}
    if declaration.get('applicability') is not None:
        from skill_regression_applicability import observations
        result['applicability_observations']=observations(api,root,result,profile)
    if 'prospective_declaration' in row:
        result['prospective_declaration'] = row['prospective_declaration']
        result['prospective_git_inputs'] = _observe_budget_replay(api, root, row)
    return result


PROSPECTIVE_DECLARATION = 'prospective_declaration'
BUDGET_REPLAY_SELECTOR = 'scripts/quick_dev/tests/test_approved_budget_replay.py'
BUDGET_REPLAY_OBLIGATION = 'obligation-e5966ba921a184dffe2100a29b86bbb1d79d20f1102ce5c7ed427576b11558f2'
BUDGET_REPLAY_COMMIT = '14d9476932eed2a5ac089f8045d5ec861701f5b6'
BUDGET_REPLAY_PARENT_CONTRACT = '65803c14b49ccdfbd5986baad0363971ac1e78a01a51a2bacc6d8b8e7b0c2cee'
BUDGET_REPLAY_NODES = [
    "scripts/quick_dev/tests/test_approved_budget_replay.py::test_changed_owner_adapter_is_not_compatible",
    "scripts/quick_dev/tests/test_approved_budget_replay.py::test_contract_reconstructs_only_pinned_adapter_and_preserves_extra_files",
    "scripts/quick_dev/tests/test_approved_budget_replay.py::test_current_budget_proof_keeps_current_budget_identity",
    "scripts/quick_dev/tests/test_approved_budget_replay.py::test_extra_semantic_change_rejects_instead_of_masking",
    "scripts/quick_dev/tests/test_approved_budget_replay.py::test_malformed_or_forged_binding_rejects[bad0]",
    "scripts/quick_dev/tests/test_approved_budget_replay.py::test_malformed_or_forged_binding_rejects[bad1]",
    "scripts/quick_dev/tests/test_approved_budget_replay.py::test_malformed_or_forged_binding_rejects[bad2]",
    "scripts/quick_dev/tests/test_approved_budget_replay.py::test_reads_original_bytes_only_inside_explicit_q8_context",
    "scripts/quick_dev/tests/test_approved_budget_replay.py::test_unrelated_fixture_and_exception_cleanup_remain_strict"
]
# Each object was identified from materialize(), replay_budget_transition() and
# the two fixed owner revisions. The parent expression must resolve at runtime.
BUDGET_REPLAY_OBJECTS = {
    "1b1bf3d8bb694c6f3932039118647a9eb59921ba:scripts/sc/skill_replay_runtime.py": [
        "010e35b913b03ea163475f5fd1f56fc9934ac8d3",
        "59b78931bba52c1a7bb22de1d9d5ca511ac3872477ac035a9fc4c1a162c67e91"
    ],
    "1b1bf3d8bb694c6f3932039118647a9eb59921ba:scripts/sc/tests/tc_d1_cer/conftest.py": [
        "2eb33e285e9d6e5db4187690d27ee90c8fe85c18",
        "d6c138d63ac497a41f61484e4abb62da6ac0487df8afd24ed2cc87c94279982a"
    ],
    "1b1bf3d8bb694c6f3932039118647a9eb59921ba^:scripts/sc/skill_replay_runtime.py": [
        "e765b95277398af7453776c11817ea102e12ad4d",
        "2e9b5846c3834651a23c9f801e9d19b323b576e139a94bce1024c5df244ad822"
    ],
    "1b1bf3d8bb694c6f3932039118647a9eb59921ba^:scripts/sc/tests/tc_d1_cer/conftest.py": [
        "aeadbbc49b8e5f9909830b134e04ba97002bb867",
        "17e663061a91d9c4579431301911da4e750047363dabb2342f60bd801728e30d"
    ],
    "1b1bf3d8bb694c6f3932039118647a9eb59921ba^:docs/adr/ADR-0058-toolchain-skill-replay-portability-and-evaluation-seeds.md": [
        "a9b38543759df89ab67502fda01567707d921357",
        "12871d598db76e8eadfb00ecabd368e164cc77338ef8266ed4be689d1dc8a31e"
    ],
    "c15c2839f1ccaa3e4e4ca0febd67f3b009aed3dd:.agents/skills/quick-dev-tdd-adapter/tools/behavior_routing.py": [
        "bf0142bf2f54001fd7b74d19c32255a80123ab98",
        "c5e6d9402e456866299c51be9f21d17c9f1a20c93dcdeb67459342994638750f"
    ],
    "c15c2839f1ccaa3e4e4ca0febd67f3b009aed3dd:.agents/skills/quick-dev-tdd-adapter/tools/coverage_predicates.py": [
        "b9b324a685d4106360f42d52664db14841a9fb31",
        "9e8c0343d5a15f51c1257d4f388633972484d0599efe5fc39ac80afaecb0fcc8"
    ],
    "5f0dd99c398a711c2d5f501756fca64a1a7cc44c:.agents/skills/quick-dev-tdd-adapter/tools/behavior_routing.py": [
        "9880b7c4393cc283dfca94c30eaafbddfef2c0c9",
        "ba2c3b3259bb052d5111231c4e79b5b22d72192b557da327f4e71554c3efcb2b"
    ],
    "5f0dd99c398a711c2d5f501756fca64a1a7cc44c:.agents/skills/quick-dev-tdd-adapter/tools/coverage_predicates.py": [
        "036406009d8c31fecbc61bfc3dd0f05d40e64648",
        "5738f983bfbc2d9f7a200b8614cfb942d995171597c46f18b9c16f4df922986f"
    ]
}
BUDGET_REPLAY_ADR = 'docs/adr/ADR-0058-toolchain-skill-replay-portability-and-evaluation-seeds.md'
BUDGET_REPLAY_TOOLS = '.agents/skills/quick-dev-tdd-adapter/tools'
BUDGET_REPLAY_ADAPTER = 'scripts/quick_dev/approved_budget_replay.py'


def budget_replay_row(api, row, binding):
    if (row['selector'] != BUDGET_REPLAY_SELECTOR or [c['obligation_id'] for c in row['consumers']] != [BUDGET_REPLAY_OBLIGATION]
            or binding['checkout'] != BUDGET_REPLAY_COMMIT or binding['obligation'] != BUDGET_REPLAY_OBLIGATION
            or binding['original_contract'] != BUDGET_REPLAY_PARENT_CONTRACT):
        api.fail('regression-prospective-scope-mismatch')
    directories = [BUDGET_REPLAY_TOOLS, 'scripts/quick_dev', 'scripts/quick_dev/tests']
    declarations = {
        'status': 'complete', 'implementation': [BUDGET_REPLAY_ADAPTER, BUDGET_REPLAY_TOOLS + '/runtime_evidence.py'],
        'fixtures': [BUDGET_REPLAY_SELECTOR], 'configuration': [], 'data': [BUDGET_REPLAY_ADR],
        'dynamic_inputs': [BUDGET_REPLAY_ADAPTER, BUDGET_REPLAY_SELECTOR],
        'namespace_roots': [{'path': d, 'recursive': False, 'kind': 'python'} for d in directories],
        'services': [],
    }
    profile = {**row['environment_profile'], 'status': 'complete',
               'executables': [{'name': 'git'}],
               'environment_keys': ['PYTHONNOUSERSITE','PYTHONUTF8','PYTHONDONTWRITEBYTECODE'],
               'distributions': ['pytest','pluggy','pygments','iniconfig','packaging','colorama']}
    return {**row, PROSPECTIVE_DECLARATION: binding, 'dependency_contract': declarations, 'environment_profile': profile}


def _observe_budget_replay(api, root, row):
    import os
    import shutil
    from skill_regression_modes import _git, _git_blob
    environment = native_environment(api, root, row['environment_profile'], os.environ)
    environment['GIT_NO_LAZY_FETCH'] = '1'
    git = shutil.which('git', path=environment.get('PATH'))
    if not git:
        api.fail('regression-prospective-git-missing')
    if environment.get('PYTEST_DISABLE_PLUGIN_AUTOLOAD') != '1' or any(
            environment.get(k) for k in ('PYTEST_ADDOPTS', 'PYTEST_PLUGINS')):
        api.fail('regression-prospective-unreviewed-plugins')
    if api.digest(api.path(root, BUDGET_REPLAY_ADR).read_bytes()) != 'ec8e23b87687dc692723c99e77e614962605e71028c7d0e3801b2c247a7233cf':
        api.fail('regression-prospective-input-drift:' + BUDGET_REPLAY_ADR)
    observations = {}
    commits = {}
    for expression, (oid, expected) in BUDGET_REPLAY_OBJECTS.items():
        revision, path = expression.split(':', 1)
        if revision not in commits:
            proc = _git(git, root, environment, 'rev-parse', '--verify', revision+'^{commit}')
            if proc.returncode:
                api.fail('regression-prospective-git-revision:' + revision)
            commits[revision] = proc.stdout.strip()
        actual = _git_blob(api, git, root, environment, {'commit': commits[revision], 'path': path},
                           stdout_limit=8 * 1024 * 1024)
        if actual != {'object_id': oid, 'sha256': expected}:
            api.fail('regression-prospective-input-drift:' + expression)
        observations[expression] = {'commit': commits[revision], **actual}
    return observations


def budget_replay_binding(api, parent_ref, base_ref, state, checkout):
    ob = state['plan']['obligations'].get(BUDGET_REPLAY_OBLIGATION)
    if (checkout != BUDGET_REPLAY_COMMIT or not ob or not ob['required'] or ob['selector'] != BUDGET_REPLAY_SELECTOR
            or ob['consumer'] != 'quick-dev' or BUDGET_REPLAY_OBLIGATION in state['claims']
            or api.digest(api.wire(ob['input_contract'])) != BUDGET_REPLAY_PARENT_CONTRACT):
        api.fail('regression-prospective-parent-mismatch')
    return {'parent': parent_ref, 'base': base_ref, 'coverage': state['coverage_request_id'],
            'candidate': state['candidate_ref'], 'checkout': checkout, 'obligation': BUDGET_REPLAY_OBLIGATION,
            'original_contract': BUDGET_REPLAY_PARENT_CONTRACT,
            'authority_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def declared_rows(api, rows):
    binding = PROSPECTIVE_INPUT.get()
    if binding is None:
        return rows
    if len(rows) != 1:
        api.fail('regression-prospective-scope-mismatch')
    return [budget_replay_row(api,rows[0],binding)]


def plan(api, root, names, selectors=None, *, workers=3, batch=True, execution_policy=None, verification_cycle=None,
         reuse_evidence_roots=(), admission_supplement=None):
    if type(workers) is not int or workers not in (1,3): api.fail('regression-workers-must-be-one-or-three')
    if execution_policy is not None:
        from skill_regression_modes import validate_execution_policy
        validate_execution_policy(api, execution_policy, names)
    if reuse_evidence_roots and (not execution_policy or execution_policy['mode']!='reuse'):
        api.fail('regression-external-reference-reuse-only')
    mode = (execution_policy or {}).get('mode')
    clean = mode in {'clean','fresh-shared'}
    registered = api.registered_skills(root)
    if not names or not set(names)<=set(registered): api.fail('regression-unknown-consumer')
    rows = sorted(catalog_rows(api,root,names),key=lambda r:r['target_id'])
    requested = sorted(set(selectors)) if selectors is not None else sorted(r['selector'] for r in rows)
    unknown = sorted(set(requested)-{r['selector'] for r in rows})
    rows = [r for r in rows if r['selector'] in requested]
    rows = declared_rows(api, rows)
    obligations, physical, rejections = {}, {}, []
    for row in rows:
        contract = input_contract(api,root,row)
        if 'prospective_declaration' in row and not contract['complete']:
            api.fail('regression-prospective-current-inputs-incomplete')
        buckets = {}
        for consumer in sorted(row['consumers'],key=lambda c:c['obligation_id']):
            oid = consumer['obligation_id']
            unrelated = consumer.get('unrelated_evidence')
            if consumer['role']=='incidental':
                source = unrelated['source'].split('::',1)[0] if unrelated else ''
                if not unrelated or api.digest(api.path(root,source).read_bytes()) != unrelated['source_sha256']:
                    api.fail('regression-incidental-evidence-changed')
            # Consumer-specific executable inputs must explicitly agree.
            context = consumer.get('execution_context',{})
            semantic = {'input_contract':contract,'consumer_context':context,
                'required_by':row['required_by'],'isolation':row.get('isolation'),
                'resources':row.get('resource_keys'), 'grouping':row.get('grouping_constraints')}
            key = _id(api,semantic) if contract['complete'] and not clean else oid
            buckets.setdefault(key,[]).append(oid)
            obligations[oid] = {'obligation_id':oid,'target_id':row['target_id'],'selector':row['selector'],
                'consumer':consumer['consumer'],'role':consumer['role'],
                'required':consumer['relationship']!='unrelated','actual_owner':row['actual_owner'],
                'required_by':row['required_by'],'rationale':consumer['rationale'],
                'input_contract':contract,'execution_context':context, 'isolation':row.get('isolation'),
                'resource_keys':row.get('resource_keys'),'grouping_constraints':row.get('grouping_constraints')}
        from skill_baseline_native_bridge import current_equivalence, BLOCKER
        native_blocker=None
        try:native_equivalence=None if mode=='fresh-shared' or inputs_unavailable(api,contract) else current_equivalence(api,root,row,contract)
        except (ValueError,OSError,KeyError,TypeError) as error:
            native_equivalence=None
            native_blocker={'schema':BLOCKER,'reasons':[str(error)],'authorizes':[]}
        if native_equivalence and not clean:
            buckets={_id(api,native_equivalence):[oid for ids in buckets.values() for oid in ids]}
        if len(buckets)>1 and not clean:
            rejections.append({'selector':row['selector'],'reason':'effective-contract-not-equivalent',
                'details':contract['reasons'] or ['consumer-execution-context-differs']})
        for key,members in sorted(buckets.items()):
            gid = _id(api,{'target_id':row['target_id'],'effective_contract':key})
            physical[gid] = {'group_id':gid,'selector':row['selector'],'members':members,
                'row':row, 'input_contract':contract,
                'execution_contexts':{oid:obligations[oid]['execution_context'] for oid in members}}
            if native_equivalence and not clean:physical[gid]['bridge_equivalence']=native_equivalence
            if native_blocker:physical[gid]['bridge_blocker']=native_blocker
    batches = []
    shareable = {}
    for gid,group in sorted(physical.items()):
        row = group['row']; isolation = row.get('isolation',{}); constraints=row.get('grouping_constraints',{})
        if inputs_unavailable(api,group['input_contract']):
            rejections.append({'selector':group['selector'],'group_id':gid,'reason':'declared-input-unavailable'})
            continue
        if any(group['execution_contexts'].values()):
            rejections.append({'selector':group['selector'],'group_id':gid,'reason':'unsupported-execution-context'})
            continue
        from skill_baseline_native_bridge import descriptors, related
        bridge_scope=mode!='fresh-shared' and any(related(d,selector=group['selector'],target_ids={row['target_id']})
            for d in descriptors(api,root))
        declaration=group['input_contract'].get('declaration',{})
        if (mode=='fresh-shared' and group['input_contract']['complete'] and not bridge_scope
                and not group.get('bridge_blocker') and isolation.get('state_completeness')=='complete'
                and declaration.get('services')==[] and declaration.get('dynamic_inputs')==[]
                and not row.get('resource_keys') and obligations[group['members'][0]]['required']):
            shareable.setdefault(row['target_id'],[]).append(group['members'][0])
        compatible = (batch and not bridge_scope and group['input_contract']['complete'] and
            isolation.get('state_completeness')=='complete' and constraints.get('batch')=='compatible'
            and constraints.get('order_independent') is True and not row.get('resource_keys'))
        stage = min((obligations[oid]['consumer'] for oid in group['members']),
            key=execution_policy['consumer_order'].index) if execution_policy else None
        signature = _id(api,{**({'consumer_stage':stage} if execution_policy else {}),'module':row['selector'].split('::',1)[0], 'profile':row.get('environment_profile'), 'isolation':isolation,
            'budget':constraints.get('budget_contract','native-1800-600-2-3'),
            'state':constraints.get('state_contract'), 'required_by':row['required_by'],
            'execution_contexts':sorted({_id(api,v) for v in group['execution_contexts'].values()})}) if compatible else gid
        destination=next((b for b in batches if b['compatibility']==signature and group['selector'] not in b['selectors']),None)
        if destination is None:
            destination={'compatibility':signature,'groups':[],'selectors':[], 'parallel':True,'resource_keys':[]}
            if execution_policy:destination['consumer_stage']=stage
            batches.append(destination)
        destination['groups'].append(gid);destination['selectors'].append(group['selector'])
        registered_parallel=api.policy(root).get('regression_execution',{}).get('parallel_targets',[])
        destination['parallel'] &= bool(row['selector'] in registered_parallel and isolation.get('parallel_safe') is True and
            isolation.get('state_completeness')=='complete')
        destination['resource_keys']=sorted(set(destination['resource_keys'])|set(row.get('resource_keys',[])))
        if not compatible: rejections.append({'selector':group['selector'],'reason':'batch-compatibility-unproved'})
    batches.sort(key=lambda b:(min(0 if obligations[oid]['required'] else 1 for gid in b['groups'] for oid in physical[gid]['members']),b['groups']))
    for item in batches: item['batch_id']=_id(api,{'groups':item['groups'],'selectors':item['selectors']})
    result={'schema':PLAN,'consumers':sorted(names),'requested_selectors':requested,'unknown_selectors':unknown,
        'workers':workers,'obligations':obligations,'physical_groups':physical,'batches':batches,
        'rejections':rejections,'status':'blocked' if unknown else 'planned','authorizes':[]}
    if execution_policy:result['execution_policy']=execution_policy
    if mode=='fresh-shared':
        stage_order=execution_policy['consumer_order']
        sources={}
        for members in shareable.values():
            ordered=sorted(members,key=lambda oid:stage_order.index(obligations[oid]['consumer']))
            if ordered and obligations[ordered[0]]['consumer']==stage_order[0]:
                sources.update({oid:ordered[0] for oid in ordered[1:]})
        result['same_run_sources']=sources
    if verification_cycle is not None:result['verification_cycle']=verification_cycle
    if reuse_evidence_roots:result['reuse_evidence_roots']=sorted({str(Path(p).resolve()) for p in reuse_evidence_roots})
    from skill_baseline_scheduler import ADMISSION_SUPPLEMENT
    supplement=admission_supplement if admission_supplement is not None else ADMISSION_SUPPLEMENT.get()
    if supplement:
        identity=supplement['parent']['identity']
        obligation=obligations.get(identity['obligation_id'],{})
        exact=[g for g in physical.values() if g['members']==[identity['obligation_id']]]
        scopes={r['selector'] for r in catalog_rows(api,root,sorted(names))}
        if (sorted(names)!=['quick-dev','vdd'] or mode!='reuse' or workers!=1 or batch
                or set(requested)!=scopes or not obligation.get('required') or len(exact)!=1
                or any(obligation.get(k)!=identity[k] for k in ('obligation_id','target_id','selector','consumer'))
                or exact[0]['row']['actual_owner']!=identity['actual_owner']):
            api.fail('regression-admission-supplement-plan-scope')
        result['admission_supplement']=supplement
        if 'settled_distinct_sibling' in supplement:
            # The owner prepares the target lineage on its first physical group.
            first=exact[0]['group_id']
            result['physical_groups']={first:physical[first],**physical}
    result['coverage_request_id']=_id(api,result)
    return result


def project(api, report, exit_, selector, expected_cases):
    """Project an intact batch. Only ordinary call assertions have local scope."""
    reasons=[]
    selected=report.get('selected',[])
    expected={n.split('[',1)[0] for n in expected_cases}
    nodes=[n for n in selected if n==selector or n.startswith(selector+'::') or n.startswith(selector+'[')]
    if (report.get('schema')!='toolchain.skill-baseline-case-report.v1' or not report.get('complete')
        or not selected or len(set(selected))!=len(selected) or set(selected)!=set(report.get('collected',{}))
        or report.get('errors') or exit_.get('timeout') is not None or exit_.get('cleanup')!='confirmed'
        or exit_.get('reader_complete') is not True or report.get('exit_code')!=exit_.get('exit_code')
        or exit_.get('exit_code') not in (0,1)):
        reasons.append('batch-incomplete-or-cleanup-unknown')
    events={}
    for event in report.get('events',[]):
        key=(event.get('node_id'),event.get('phase'))
        if key in events: reasons.append('duplicate-phase')
        events[key]=event
        if key[0] not in selected or key[1] not in {'setup','call','teardown'}: reasons.append('unknown-phase')
        if event.get('outcome') not in {'passed','failed'} or event.get('xfail'): reasons.append('unauthorized-skip-or-xfail')
        if event.get('outcome')=='failed' and (key[1]!='call' or event.get('assertion_failure') is not True):
            reasons.append('shared-failure-scope-unknown')
    if exit_.get('exit_code') != 0 and not any(e.get('outcome')=='failed' for e in events.values()):
        reasons.append('unexplained-nonzero-exit')
    # A missing event anywhere makes collector/process integrity unknown.
    if any((node,phase) not in events for node in selected for phase in ('setup','call','teardown')):
        reasons.append('missing-phase')
    if not nodes or not expected <= {n.split('[',1)[0] for n in nodes}: reasons.append('missing-expected-cases')
    failed=[e for (n,_),e in events.items() if n in nodes and e.get('outcome')=='failed']
    from skill_baseline_native_bridge import inventory_reasons
    reasons.extend(inventory_reasons(report))
    state='incomplete' if reasons else 'failed' if failed else 'passed'
    return {'evidence_state':state,'cause':'unknown' if reasons else 'skill',
        'nodes':nodes,'phases':[e for e in report.get('events',[]) if e.get('node_id') in nodes],
        'reasons':sorted(set(reasons)),'batch_exit_code':exit_.get('exit_code')}


_INTAKE_ORIGINALS = ContextVar('regression_intake_originals', default=None)


@contextmanager
def intake_originals(root, references, *, authenticated=(), transaction=None):
    """One intake call only. A reference alone never seeds an authenticated verdict."""
    eligible = {(root, ref['path'], ref['sha256']) for ref in references
                if set(ref) == {'path', 'sha256'}}
    checked = {(root, ref['path'], ref['sha256']) for ref in authenticated
               if set(ref) == {'path', 'sha256'}}
    token = _INTAKE_ORIGINALS.set((eligible, checked & eligible, transaction))
    try:
        yield
    finally:
        _INTAKE_ORIGINALS.reset(token)


def verify_attempt(api, root, reference):
    current = _INTAKE_ORIGINALS.get()
    if current is None or set(reference) != {'path', 'sha256'}:
        return _verify_original_attempt(api, root, reference)
    eligible, authenticated, transaction = current
    key = (root, reference['path'], reference['sha256'])
    shared = transaction is not None and root == transaction.root and reference == transaction.active_attempt
    if key in authenticated:
        from skill_regression_orchestrator import _retained_native
        if shared:
            native = transaction.native(reference)
        else:
            native = _retained_native(api, root, reference)
        if native is not None:
            return native
    native = _verify_original_attempt(api, root, reference)
    if key in eligible:
        authenticated.add(key)
        if shared and retainable_native(native):
            transaction.remember_native(reference, native)
    return native


def retainable_native(native):
    return (native.get('schema') == ATTEMPT and 'execution_stability' not in native
            and 'budget_owner' not in native['binding'] and 'admission_supplement' not in native['binding'])


def _verify_original_attempt(api, root, reference, *, absent_receipt_report=False):
    if absent_receipt_report and set(reference) != {'path', 'sha256'}:
        api.fail('receipt-loss-requires-local-attempt')
    if reference.get('schema')=='toolchain.regression-external-attempt-reference.v1':
        from skill_regression_orchestrator import original_reference
        producer,original=original_reference(api,root,reference)
        return verify_attempt(api,producer,original)
    if reference.get('schema')==LEGACY_SUCCESS_REFERENCE:return verify_legacy_success(api,root,reference)
    if 'schema' in reference:api.fail('regression-unknown-original-reference')
    from skill_baseline_continuation import _read
    value=_read(api,root,reference)
    from skill_baseline_native_bridge import ATTEMPT as BRIDGE_ATTEMPT, OWNER, verify
    if value.get('schema') not in {ATTEMPT,BRIDGE_ATTEMPT}: api.fail('regression-unknown-attempt-schema')
    if absent_receipt_report and (value['schema'] != ATTEMPT or not value['binding'].get('receipt_run')):
        api.fail('receipt-loss-requires-current-run')
    if value['schema']==BRIDGE_ATTEMPT:
        owner=value['binding'].get('budget_owner',{})
        if (owner.get('schema')!=OWNER or owner.get('execution_root')!=value['binding']['producer_root']
            or value['binding'].get('schema')!=BRIDGE_ATTEMPT):api.fail('bridge-budget-owner-binding')
        verify(api,root,owner['origin'])
        if value['binding']['producer_root']!=str(root):api.fail('bridge-native-source-root')
        from skill_baseline_native_bridge import FROZEN, equivalence, frozen_current
        if owner['origin']['current_mode']==FROZEN:
            if any(g.get('bridge_equivalence')!=equivalence(api,owner['origin']) for g in value['groups'].values()):
                api.fail('bridge-frozen-equivalence-binding')
            frozen_current(api,root,value,live=False)
        elif 'frozen_current' in value['binding']:api.fail('bridge-unexpected-frozen-current-context')
        if any(g['input_contract']!=owner['origin']['current_input_contract']
            or g['row']!=owner['origin']['current_row'] for g in value['groups'].values()):
            api.fail('bridge-current-unit-contract-binding')
        if (value['binding']['budget_keys']!=[owner['origin']['bank_key']]
            or value['binding']['selectors']!=[owner['origin']['target']]):api.fail('bridge-original-unit-budget-binding')
    elif 'budget_owner' in value['binding']:api.fail('bridge-unversioned-budget-owner')
    elif any('bridge_equivalence' in g for g in value['groups'].values()):
        api.fail('bridge-unversioned-physical-equivalence')
    if _id(api,value['groups'])!=value['binding'].get('group_contract_sha256'):
        api.fail('regression-original-input-binding')
    views=_RETAINED_CANDIDATE_VIEWS.get()
    # Only this inventory reader borrows the private parsed object.
    origin=(read_candidate(api,root,value['origin_candidate']) if views is None
            else _read_candidate_view(api,root,value['origin_candidate'],views))
    if value['origin_candidate']['candidate_sha256']!=value['binding']['candidate_sha256']:
        api.fail('regression-original-candidate')
    for old in value['groups'].values():
        if inputs_unavailable(api,old['input_contract']):api.fail('regression-unavailable-original-inputs')
        for oid in old['members']:
            consumer=next(c['consumer'] for c in old['row']['consumers'] if c['obligation_id']==oid)
            original_cases=origin['skills'][consumer]['suite']['cases']
            expected_cases={k:v for k,v in original_cases.items() if k==old['selector'] or k.startswith(old['selector']+'::')}
            if expected_cases!=old['input_contract']['cases']:api.fail('regression-original-inventory')
    artifacts=value['artifacts']
    checked = artifacts
    if absent_receipt_report:
        report_path = (Path(reference['path']).parent / 'case-report.json').as_posix()
        if 'case-report.json' in artifacts and artifacts['case-report.json']['path'] != report_path:
            api.fail('receipt-artifact-owner-directory')
        try:
            api.path(root, report_path, exists=False).lstat()
        except FileNotFoundError:
            checked = {name: ref for name,ref in artifacts.items() if name != 'case-report.json'}
        else:
            api.fail('receipt-case-report-present')
    facts={name:_read(api,root,ref) for name,ref in checked.items() if name.endswith('.json')}
    # Non-JSON originals are equally mandatory and hash-checked.
    from skill_baseline_continuation import file_sha256
    for name,ref in checked.items():
        if name not in facts and file_sha256(api,api.path(root,ref['path']))!=ref['sha256']:
            api.fail('regression-original-corrupt:'+name)
    mandatory={'request.json','argv.json','exit.json','stdout.log','budget-start.json'}
    if not mandatory<=set(artifacts):api.fail('regression-originals-missing')
    request,report,exit_=facts['request.json'],facts.get('case-report.json',{}),facts['exit.json']
    if value['binding'].get('owned_scratch') is not None and facts.get('scratch-owner.json')!=value['binding']['owned_scratch']:api.fail('regression-owned-scratch-proof-missing')
    from skill_baseline_native_bridge import verify_execution_stability
    verify_execution_stability(api,root,value,facts)
    from skill_baseline_scheduler import verify_native_leases
    verify_native_leases(api,request,value['binding']['attempt_id'])
    if value['schema']==BRIDGE_ATTEMPT:
        active=facts['budget-start.json'].get('active_attempt',{})
        if (active.get('schema')!='toolchain.skill-unit-reservation.v2'
            or active.get('execution_root')!=str(root) or active.get('nonce')!=value['nonce']
            or active.get('out')!=Path(reference['path']).parent.as_posix()):api.fail('bridge-reservation-binding')
    if (request.get('frozen')!=value['binding'] or request['nonce']!=value['nonce']
        or len(value['nonce'])!=48 or request['run_id']!=Path(reference['path']).parent.name
        or (report and (report.get('frozen')!=value['binding'] or report.get('nonce')!=value['nonce']
        or report.get('run_id')!=request['run_id']))): api.fail('regression-original-binding')
    if any(not any(n==s or n.startswith(s+'::') or n.startswith(s+'[') for s in value['binding']['selectors'])
           for n in report.get('selected',[])):api.fail('regression-expanded-selector-scope')
    if sorted(set(value['budget_keys'].values()))!=value['binding']['budget_keys']:
        api.fail('regression-original-budget-binding')
    cycle=value['binding'].get('verification_cycle')
    if cycle:
        from skill_baseline_continuation import _cycle_bank_key
        manifest=_read(api,root,cycle['manifest'])
        if manifest.get('schema')!='toolchain.skill-verification-cycle.v1' or manifest.get('id')!=cycle.get('id') or manifest.get('root')!=str(root) or manifest.get('budget_policy',{}).get('unit')!=cycle.get('budget_unit'):api.fail('regression-cycle-manifest-binding')
    for gid,group in value['groups'].items():
        key=value['budget_keys'][gid]
        if cycle and key!=_cycle_bank_key(api,cycle,group['selector'],group):api.fail('regression-cycle-budget-binding')
        if (group['selector'] not in value['binding']['budget_selectors'][key]
            or value['binding']['selector_cases'][group['selector']]!=group['input_contract']['cases']):
            api.fail('regression-original-selector-budget-binding')
    binding=value['binding'];producer=Path(binding['producer_root'])/Path(reference['path']).parent
    expected=native_argv(binding,producer)
    if binding.get('execution_recipe') is not None:
        for group in value['groups'].values():
            if (group['input_contract'].get('execution_recipe')!=EXECUTION_RECIPE
                or group['input_contract'].get('pytest_configuration')!=binding.get('pytest_configuration')):
                api.fail('regression-original-recipe-binding')
        if not binding.get('pytest_configuration'):
            if 'pytest.ini' not in artifacts or api._cleanup_io_path(api.path(root,artifacts['pytest.ini']['path']),force=True).read_bytes()!=b'[pytest]\n':
                api.fail('regression-original-configuration-binding')
    if facts['argv.json']!=expected:api.fail('regression-original-argv')
    if report and binding.get('execution_profile',{}).get('execution_mode') in {CONTROLLED_PYTEST,LEGACY_CONTROLLED_PYTEST}:
        runtime=report.get('runtime',{})
        if (runtime.get('schema')!='toolchain.pytest-runtime-observation.v1'
            or runtime.get('executable')!=binding['executable'] or runtime.get('no_user_site')!=1
            or runtime.get('plugin_distributions')!=[]
            or runtime.get('startup_environment')!=binding.get('startup_environment')):
            api.fail('regression-controlled-runtime-mismatch')
        if binding.get('execution_recipe')==EXECUTION_RECIPE and (runtime.get('no_site')!=1
            or runtime.get('pycache_prefix')!=str(native_cache(binding,producer))
            or runtime.get('dont_write_bytecode') is not True or runtime.get('source_backed') is not True):
            api.fail('regression-controlled-recipe-mismatch')
    if report and binding.get('execution_recipe')==EXECUTION_RECIPE:
        runtime=report.get('runtime',{})
        if (runtime.get('schema')!='toolchain.pytest-runtime-observation.v1'
            or runtime.get('executable')!=binding['executable']
            or runtime.get('pycache_prefix')!=str(native_cache(binding,producer))
            or runtime.get('dont_write_bytecode') is not True or runtime.get('source_backed') is not True):
            api.fail('regression-source-backed-runtime-mismatch')
    if not absent_receipt_report and not report and exit_.get('exit_code')==0 and exit_.get('timeout') is None:
        api.fail('regression-success-report-missing')
    projections={gid:project(api,report,exit_,old['selector'],old['input_contract']['cases'])
                 for gid,old in value['groups'].items()}
    # A formerly present report can no longer prove its original projection.
    # Its sealed attempt still binds every other artifact, including the charge.
    if absent_receipt_report and 'case-report.json' in artifacts:
        return {**value, 'projections':projections}
    if projections!=value['projections']:api.fail('regression-original-projection')
    return value


def group_inputs_stable(value, group_id):
    """New Attempts isolate drift; old aggregate facts stay conservative."""
    if 'execution_stability' in value:
        from skill_baseline_native_bridge import STABILITY, STABILITY_V1
        boundary=value['execution_stability']
        if boundary.get('schema') not in {STABILITY,STABILITY_V1} or boundary.get('stable') is not True:return False
    if 'group_inputs_stable' in value:
        states=value['group_inputs_stable']
        if set(states)!=set(value['groups']) or any(type(v) is not bool for v in states.values()):
            raise ValueError('regression-group-input-stability-shape')
        return states[group_id]
    return value.get('inputs_stable') is True


def _execution_isolation(isolation):
    """Discovery ownership is evaluated live, independently of the producer recipe."""
    if not isinstance(isolation,dict):return isolation
    return {key:value for key,value in isolation.items() if key!='historical_owner_scope'}


def claim(api, root, plan_, obligation, reference, *, fresh=False, current_run=None, live=False, target_root=None):
    same_run_mode=plan_.get('execution_policy',{}).get('mode')=='fresh-shared'
    supplement=plan_.get('admission_supplement')
    if (supplement and supplement['parent']['identity']['obligation_id']==obligation['obligation_id']
            and reference.get('schema')):
        api.fail('regression-admission-supplement-fresh-receipt-required')
    if same_run_mode and reference.get('schema'):
        api.fail('regression-fresh-shared-original-must-be-native')
    if reference.get('schema')=='toolchain.regression-external-attempt-reference.v1':
        from skill_regression_orchestrator import external_claim
        return external_claim(api,root,plan_,obligation,reference,live=live)
    if reference.get('schema')==LEGACY_SUCCESS_REFERENCE:
        result=legacy_claim(api,root,plan_,obligation,reference,live=live)
        if live and plan_.get('execution_policy',{}).get('mode')=='reuse':
            from skill_regression_orchestrator import guard_reuse_history
            try:guard_reuse_history(api,root,obligation)
            except (ValueError,OSError,KeyError,TypeError) as error:
                result.update(evidence_state='incomplete',next_action='diagnose-associated-blocker')
                result['reasons']=sorted(set(result['reasons'])|{str(error)})
        return result
    value=verify_attempt(api,root,reference)
    fresh=bool(current_run and value['binding'].get('run_id')==current_run['run_id']
        and value['binding']['candidate_sha256']==current_run['candidate_sha256']
        and value['binding']['coverage_request_id']==plan_['coverage_request_id'])
    if same_run_mode and not fresh:api.fail('regression-fresh-shared-original-must-be-current-run')
    if 'admission_supplement' in value['binding'] or plan_.get('admission_supplement'):
        from skill_regression_orchestrator import verify_admission_supplement_claim
        verify_admission_supplement_claim(api,root,plan_,obligation,value,current_run,fresh)
    old=next((g for g in value['groups'].values() if obligation['obligation_id'] in g['members']),None)
    reasons=[]
    if live and plan_.get('execution_policy',{}).get('mode')=='reuse':
        from skill_regression_orchestrator import guard_reuse_history
        try:guard_reuse_history(api,root,obligation)
        except (ValueError,OSError,KeyError,TypeError) as error:reasons.append(str(error))
    projected_consumer=None
    current=obligation['input_contract']
    if old is not None and 'prospective_declaration' in old['row']:
        if (old['members'] != [obligation['obligation_id']]
                or current.get('prospective_declaration') != old['row']['prospective_declaration']):
            api.fail('regression-prospective-source-scope')
    if live:
        group=next(g for g in plan_['physical_groups'].values() if obligation['obligation_id'] in g['members'])
        current=input_contract(api,root,group['row'])
    if inputs_unavailable(api,current):
        result=unavailable_claim(api,{**obligation,'input_contract':current},reference=reference,attempt=value,fresh=fresh)
        result.update(coverage_request_id=plan_['coverage_request_id'],nodes=[],phase_count=0)
        return result
    native_frozen=False
    if value['schema']!=ATTEMPT and value['binding'].get('budget_owner'):
        from skill_baseline_native_bridge import frozen_current,FROZEN
        if value['binding']['budget_owner']['origin']['current_mode']==FROZEN:
            native_frozen=frozen_current(api,root,value,live=live)
            if not native_frozen:reasons.append('frozen-current-context-changed')
            if live and 'execution_stability' not in value:
                reasons.append('frozen-current-end-boundary-missing')
    source_id=plan_.get('same_run_sources',{}).get(obligation['obligation_id']) if same_run_mode else None
    if old is None and current['complete'] and (source_id or plan_.get('execution_policy',{}).get('mode')=='reuse'):
        # ADR-0041: derive applicability; never rewrite the producer's membership.
        for group in value['groups'].values():
            if (group['row']['target_id']!=obligation['target_id'] or group['selector']!=obligation['selector']
                    or not group['input_contract']['complete']):continue
            source=next((c for c in group['row']['consumers'] if c['obligation_id'] in group['members']
                and (source_id is None or c['obligation_id']==source_id)
                and c.get('execution_context',{})==obligation['execution_context']),None)
            if source is not None:
                old=group;projected_consumer=source;break
    comparison=None
    if old is None: reasons.append('origin-obligation-missing')
    else:
        source_files={}
        if (current.get('declaration',{}).get('applicability',{}).get('historical')=='sealed-source-closure'
                and not old['input_contract'].get('complete')):
            origin=read_candidate(api,root,value['origin_candidate'])
            for subject in origin['skills'].values():
                for key in ('fingerprint','runtime_fingerprint','validation_snapshot'):
                    for path,digest in subject.get(key,{}).get('files',{}).items():
                        if path in source_files and source_files[path]!=digest:api.fail('regression-original-input-facts-conflict')
                        source_files[path]=digest
        startup=value['binding'].get('startup_environment')
        if current.get('declaration',{}).get('applicability'):
            from skill_regression_applicability import recorded_startup
            startup=recorded_startup(api,root,value)
        if current.get('declaration',{}).get('applicability'):
            comparison=compare_contracts(api,target_root or root,old['input_contract'],current,old['row'],
                producer_root=Path(value['binding']['producer_root']),
                source_startup=startup,source_files=source_files)
        else:
            compatible=contracts_compatible(api,target_root or root,old['input_contract'],current,old['row'],
                producer_root=Path(value['binding']['producer_root']))
            comparison={'compatible':compatible,'reasons':[] if compatible else ['effective-inputs-changed'],
                'projections':[],'authorizes':[]}
        if not comparison['compatible']:reasons.extend(['effective-inputs-changed',*comparison['reasons']])
    if old is not None:
        old_consumer=projected_consumer or next((c for c in old['row']['consumers'] if c['obligation_id']==obligation['obligation_id']),{})
        if old_consumer.get('execution_context',{})!=obligation['execution_context']:
            reasons.append('consumer-execution-context-changed')
        if (_execution_isolation(old['row'].get('isolation'))!=_execution_isolation(obligation.get('isolation'))
                or any(old['row'].get(k)!=obligation.get(k) for k in ('required_by','resource_keys','grouping_constraints'))):
            reasons.append('effective-isolation-or-impact-changed')
    if obligation['execution_context']:reasons.append('unsupported-execution-context')
    if not current['complete']:
        # Only exact immutable current-run evidence may use the broad snapshot.
        # Unknown historical dependencies remain a local reuse miss.
        origin=read_candidate(api,root,value['origin_candidate'])
        snapshot_bound=(fresh and old is not None and old['input_contract']==current
            and _id(api,origin)==current_run['candidate_sha256'])
        if live and snapshot_bound:
            snapshot_bound=api.candidate(root,list(origin['skills']))==origin
        if not snapshot_bound and value['schema']!=ATTEMPT and value['binding'].get('budget_owner'):
            from skill_baseline_native_bridge import frozen_current
            snapshot_bound=(old is not None and old['input_contract']==current and native_frozen
                and (fresh or 'service-requires-current-execution' not in current['reasons']))
        if not snapshot_bound:reasons.extend(current['reasons'])
    if old is not None and not group_inputs_stable(value,old['group_id']):
        reasons.append('inputs-changed-during-execution')
    if old is not None:
        projected=value['projections'][old['group_id']]
        if projected['evidence_state']!='passed':reasons.extend(projected['reasons'] or [projected['evidence_state']])
    else:projected={'nodes':[],'phases':[]}
    cause='unknown' if reasons and reasons!=['failed'] else 'skill'
    if reasons==['failed']:
        owner=old['row'].get('actual_owner','unknown')
        cause=owner if owner in {'mixed','unknown'} else ('skill' if owner==obligation['consumer']
            else 'component' if owner in {'shared','toolchain-component'} or obligation['role']=='component' else 'unknown')
    result={'schema':'toolchain.skill-regression-claim.v3','coverage_request_id':plan_['coverage_request_id'],
        'obligation_id':obligation['obligation_id'],'origin':'same-run-reused' if same_run_mode and projected_consumer else
            'fresh' if fresh else 'reused',
        'attempt':reference,'attempt_id':value['binding']['attempt_id'],
        'input_contract_sha256':_id(api,current), 'nodes':projected['nodes'],
        'phase_count':len(projected['phases']), 'evidence_state':('failed' if reasons==['failed'] else 'incomplete') if reasons else 'passed',
        'cause':cause,'affected_obligations':[obligation['obligation_id']],
        'reasons':sorted(set(reasons)),'references':[reference],
        'next_action':('diagnose-input-contract' if not current['complete'] else 'run-associated-target') if reasons else 'none','authorizes':[]}
    if projected_consumer:result['equivalent_source_obligation']=projected_consumer['obligation_id']
    if comparison is not None and current.get('declaration',{}).get('applicability'):
        result['applicability']=comparison
    return result


def publication_claim(api, root, plan_, obligation, item, current_run, *, candidate_sha256,
                      successor=None, live):
    """ADR-0041: review and certificate verification authenticate the same source."""
    from skill_regression_orchestrator import EXTERNAL_REFERENCE, FRESH_VDD_OID, independent_materialized_claim

    oid = obligation['obligation_id']
    independent = (successor and oid == FRESH_VDD_OID and item['attempt'].get('schema') == EXTERNAL_REFERENCE
                   and not obligation['input_contract']['complete'])
    if live and plan_.get('reuse_evidence_roots'):
        from skill_regression_orchestrator import guard_related_root, original_reference, readonly_evidence_roots
        selected_source, _ = original_reference(api, root, item['attempt'])
        for producer, _ in readonly_evidence_roots(api, root, plan_['reuse_evidence_roots']):
            guard_related_root(api, root, producer, obligation, selected_source=selected_source,
                               admission_supplement=plan_.get('admission_supplement'),
                               published_independent=bool(independent))

    if independent:
        proof = {'receipt_successor': successor, 'plan': plan_, 'candidate_sha256': candidate_sha256}
        return independent_materialized_claim(api, root, proof, current_run, oid, item)
    return claim(api, root, plan_, obligation, item['attempt'], current_run=current_run, live=live)


def verify_coverage(api, root, value, enrolled, *, live=True):
    if value.get('schema')!=COVERAGE:api.fail('regression-unknown-coverage-schema')
    from skill_baseline_continuation import _read
    current_run=_read(api,root,value['run_origin'])
    plan_=value['plan']
    if (current_run.get('schema')!='toolchain.skill-regression-run-origin.v1'
        or current_run.get('candidate_sha256')!=value['candidate_sha256']
        or current_run.get('coverage_request_id')!=plan_['coverage_request_id']):api.fail('regression-run-origin-binding')
    if plan_.get('schema')!=PLAN:api.fail('regression-unknown-plan-schema')
    payload={k:v for k,v in plan_.items() if k!='coverage_request_id'}
    if _id(api,payload)!=plan_['coverage_request_id']:api.fail('regression-plan-identity')
    if value['candidate_sha256']!=_id(api,enrolled):api.fail('regression-current-candidate')
    if _id(api,value['policy'])!=enrolled['policy_sha256']:api.fail('regression-coverage-policy-binding')
    domain=required_targets(api,root,enrolled,api.policy(root) if live else value['policy'])
    expected={(name,target) for name,targets in domain.items() for target in targets}
    obligations=plan_['obligations']
    actual={(o['consumer'],o['selector']) for o in obligations.values() if o['required']}
    if not expected<=actual or set(value['claims'])!={k for k,o in obligations.items() if o['required']}:
        api.fail('regression-missing-required-obligations')
    if live:
        current=plan(api,root,plan_['consumers'],plan_['requested_selectors'],workers=plan_['workers'],
                     batch=any(len(b['selectors'])>1 for b in plan_['batches']),execution_policy=plan_.get('execution_policy'),verification_cycle=plan_.get('verification_cycle'),
                     reuse_evidence_roots=plan_.get('reuse_evidence_roots',()),
                     admission_supplement=plan_.get('admission_supplement'))
        required_now={k:o for k,o in current['obligations'].items() if o['required']}
        required_then={k:o for k,o in obligations.items() if o['required']}
        if required_now!=required_then or current.get('same_run_sources')!=plan_.get('same_run_sources'):
            api.fail('regression-current-inputs-changed')
    adopted=value.get('adopted_lineages',{})
    if not isinstance(adopted,dict) or not adopted.keys()<=value['claims'].keys():
        api.fail('regression-adopted-lineage-scope')
    cycle=current_run.get('verification_cycle')
    composed=plan_.get('execution_policy',{}).get('mode')=='reuse'
    for oid,item in value['claims'].items():
        if oid in adopted or (live and composed) or adopted:
            alternate=False
            if composed and cycle and item['origin']=='reused' and not item['attempt'].get('schema'):
                source=verify_attempt(api,root,item['attempt'])['binding'].get('verification_cycle')
                alternate=source is not None and source!=cycle
            if alternate!=(oid in adopted) or (oid in adopted and not isinstance(adopted[oid],dict)):
                api.fail('regression-adopted-lineage-scope')
        actual = publication_claim(api, root, plan_, obligations[oid], item, current_run,
            candidate_sha256=value['candidate_sha256'], successor=value.get('receipt_successor'), live=live)
        if actual!=item or actual['evidence_state']!='passed':api.fail('regression-claim-invalid:'+oid)
        from skill_baseline_continuation import verify_lineage_claim
        verify_lineage_claim(api,root,obligations[oid],item,live=live,
            sealed=None if live else value['lineages'][obligations[oid]['target_id']],
            sealed_origin=adopted.get(oid),
            separate_members=plan_.get('execution_policy',{}).get('mode')=='fresh-shared')
    return value


def read_coverage_certificate(api,root,admission,*,live=False):
    import gzip
    ref=admission['coverage'];file=api.path(root,ref['path'])
    if not file.is_relative_to(root/api.STORE) or api.digest(api._cleanup_io_path(file,force=True).read_bytes())!=ref['sha256']:
        api.fail('regression-certificate-corrupt')
    with gzip.open(api._cleanup_io_path(file,force=True),'rb') as stream:
        raw=stream.read(api.COMPOSED_PROOF_BYTES+1)
    if len(raw)>api.COMPOSED_PROOF_BYTES:api.fail('regression-certificate-oversized')
    data=json.loads(raw)
    if data.get('schema')!=CURRENT_CERTIFICATE:api.fail('regression-unknown-certificate-schema')
    if data['candidate']['skills'].get(admission['skill'])!=admission['candidate_skill']:
        api.fail('regression-certificate-current-subject')
    verify_coverage(api,root,data['coverage'],data['candidate'],live=live)
    return data['coverage']


def verify_current_proof(api,root,coverage,admission,index,row,report):
    selector=required_targets(api,root,{'skills':{admission['skill']:admission['candidate_skill']}},coverage['policy'])[admission['skill']][index]
    matches=[oid for oid,o in coverage['plan']['obligations'].items()
        if o['consumer']==admission['skill'] and o['selector']==selector]
    if len(matches)!=1:api.fail('regression-proof-obligation')
    oid=matches[0];item=coverage['claims'][oid]
    original=verify_attempt(api,root,item['attempt'])
    producer=root
    if item['attempt'].get('schema')=='toolchain.regression-external-attempt-reference.v1':
        from skill_regression_orchestrator import original_reference
        producer,_=original_reference(api,root,item['attempt'])
    expected=api.read_json(api.path(producer,original['artifacts']['case-report.json']['path']))
    if (row.get('coverage_obligation')!=oid or row.get('physical_execution_id')!=item['attempt_id']
        or row['nonce']!=original['nonce'] or report!=expected):api.fail('regression-proof-claim-mismatch')



def required_targets(api,root,enrolled,policy_):
    """Compute necessity from the selected source catalog, never a sealed suite."""
    names=list(enrolled['skills'])
    rows=catalog_rows(api,root,names,policy_=policy_)
    required={(c['consumer'],row['selector']) for row in rows for c in row['consumers']
              if c['relationship']!='unrelated'}
    return {name:[target for target in skill['suite']['targets'] if (name,target) in required]
            + sorted(target for consumer,target in required if consumer==name and target not in skill['suite']['targets'])
            for name,skill in enrolled['skills'].items()}


# ADR-0041: typed references retain native v2 identity; they are not v3 Attempts.
LEGACY_SUCCESS_REFERENCE='toolchain.legacy-success-reference.v1'
LEGACY_SUCCESS_ORIGINAL='toolchain.legacy-success-original.v1'


def case_inputs_equal(old,current):
    if old==current:return True
    # The source/body/semantic identity is unchanged; only a previously empty
    # extraction gains the existing literal-helper representation.
    return (isinstance(old,dict) and isinstance(current,dict)
        and old.get('assertions')==[] and bool(current.get('assertions'))
        and all(k in old for k in ('semantic_sha256','body','signature','decorators'))
        and {k:v for k,v in old.items() if k!='assertions'}==
            {k:v for k,v in current.items() if k!='assertions'})


def _target_files(api,root,row):
    declaration=row.get('dependency_contract',{})
    sources={row['selector'].split('::',1)[0],*api.test_configuration(root,[row['selector']])}
    for name in ('implementation','fixtures','configuration','data','dynamic_inputs'):
        sources.update(declaration.get(name,[]))
    profile=row.get('environment_profile',{})
    if any(profile.get(k) for k in ('executables','git_refs','python_requirements')):
        from skill_regression_modes import source_inputs
        sources.update(source_inputs(profile))
    return api.dependency_closure(root,api.files(root,sorted(sources)))


def controlled_root_environment_equal(api,producer_root,target_root,old,current):
    """Verify two sealed digests from the same actual context, varying only root.

    No historical variable value is invented or ignored. The authenticated
    producer root and the current target must each reproduce their own digest.
    A real PATH, startup flag, distribution or declared-variable change fails.
    """
    import os
    profile=current.get('profile',{})
    if (profile.get('execution_mode')!=CONTROLLED_PYTEST or old.get('profile')!=profile
            or not old.get('complete') or not current.get('complete')):return False
    before=old.get('environment',{});after=current.get('environment',{})
    if ({k:v for k,v in before.items() if k!='environment_sha256'}!=
            {k:v for k,v in after.items() if k!='environment_sha256'}):return False
    for root,sealed in ((producer_root,before),(target_root,after)):
        if root is None:return False
        environment=execution_environment(api,Path(root),profile,os.environ)
        observed=_id(api,{k:environment.get(k) for k in environment_keys(profile)})
        if observed!=sealed.get('environment_sha256'):return False
    return True


def compare_contracts(api,root,old,current,row,*,producer_root=None,source_startup=None,source_files=None):
    if current.get('declaration',{}).get('applicability'):
        from skill_regression_applicability import compare
        return compare(api,root,old,current,row,_contracts_compatible,
            producer_root=producer_root,source_startup=source_startup,source_files=source_files)
    compatible=_contracts_compatible(api,root,old,current,row,producer_root=producer_root)
    return {'compatible':compatible,'reasons':[] if compatible else ['effective-inputs-changed'],
        'projections':[],'authorizes':[]}


def contracts_compatible(api,root,old,current,row,*,producer_root=None,source_startup=None,source_files=None):
    return compare_contracts(api,root,old,current,row,producer_root=producer_root,
        source_startup=source_startup,source_files=source_files)['compatible']


def _contracts_compatible(api,root,old,current,row,*,producer_root=None):
    if old==current:return True
    left={k:v for k,v in old.items() if k not in {'files','cases','target_files','collector_semantics','collector_semantics_version'}}
    right={k:v for k,v in current.items() if k not in {'files','cases','target_files','collector_semantics','collector_semantics_version'}}
    # ADR-0041: source prose stays authenticated in the original receipt, but
    # changing an explanation does not change an executable dependency/profile.
    for view in (left,right):
        for key in ('declaration','profile'):
            if isinstance(view.get(key),dict):
                view[key]={k:v for k,v in view[key].items() if k!='reason'}
    if left.get('environment')!=right.get('environment') and controlled_root_environment_equal(
            api,producer_root,root,old,current):
        left['environment']=right['environment']
    if left!=right or set(old['cases'])!=set(current['cases']):return False
    if any(not case_inputs_equal(old['cases'][k],v) for k,v in current['cases'].items()):return False
    # Full original producer contracts stay sealed. Only the proven target
    # closure plus explicit collector rules govern current applicability.
    collector='scripts/skill_case_collector.py'
    same_bytes=(old['files'].get(collector) is not None and old['files'][collector]==current['files'].get(collector))
    same_rules=(old.get('collector_semantics_version')==current.get('collector_semantics_version')=='module.v1'
        and bool(old.get('collector_semantics')) and old['collector_semantics']==current.get('collector_semantics'))
    if not (same_bytes or same_rules):return False
    # Historical comparisons use only sealed inputs. Older contracts fall back
    # conservatively to their full sealed inventory, never today's import tree.
    targets=current.get('target_files',current['files'])
    if not isinstance(targets,dict) or any(current['files'].get(k)!=v for k,v in targets.items()):return False
    required=set(targets)|(set(row.get('dependency_contract',{}).get('collector_rules',[]))-{collector})
    return all(old['files'].get(k)==current['files'].get(k) and k in current['files'] for k in required)


def legacy_successes(api,root,selector):
    return legacy_successes_many(api,root,[selector])[selector]


def legacy_successes_many(api,root,selectors):
    """Discover a selector batch against each authenticated origin once."""
    from skill_baseline_continuation import latest_origin_session,_context_read
    selectors=sorted(set(selectors));results={s:[] for s in selectors};seen={s:set() for s in selectors}
    folder=root/'logs/frozen-regression-origins'
    if not selectors or not folder.exists():return results
    for file in sorted(folder.glob('*.json')):
        origin=api.read_json(file)
        initial=api.read_json(api.path(root,origin['session']))
        matched=[s for s in selectors if any(s==u['target'] or s.startswith(u['target']+'::')
            for u in initial['units'].values())]
        if not matched:continue
        location,session,_=latest_origin_session(api,root,origin)
        if session.get('schema')!=SESSION:continue
        common=None;collector=None
        for selector in matched:
            for key in representatives(session):
                unit=session['units'][key]
                if not (selector==unit['target'] or selector.startswith(unit['target']+'::')):continue
                for index in reversed(range(len(unit['attempts']))):
                    record=unit['attempts'][index]
                    if record.get('outcome')!='passed':continue
                    identity=record['binding']['physical_execution_id']
                    if identity in seen[selector]:continue
                    seen[selector].add(identity)
                    if common is None:
                        common={'schema':LEGACY_SUCCESS_REFERENCE,'path':location,
                            'sha256':api.digest(api._cleanup_io_path(api.path(root,location),force=True).read_bytes())}
                        snapshot=_context_read(api,root,session['context'])
                        for source in ('scripts/skill_case_collector.py','.agents/skills/quick-dev-tdd-adapter/tools/pytest_case_collector.py'):
                            if (root/source).is_file():
                                raw=api.path(root,source).read_bytes()
                                if snapshot['inputs'].get(source,{}).get('sha256')==api.digest(raw):
                                    collector={'path':source,'text':raw.decode('utf-8')};break
                    reference={**common,'unit':key,'attempt':index,'selector':selector}
                    if collector is not None:reference['collector_source']=dict(collector)
                    results[selector].append(reference)
    return results


def verify_legacy_success(api,root,reference):
    from skill_baseline_continuation import _read,_context_read,attempt,_state
    if (set(reference)-{'collector_source'}!={'schema','path','sha256','unit','attempt','selector'}
        or reference.get('schema')!=LEGACY_SUCCESS_REFERENCE):api.fail('legacy-success-reference-shape')
    _read(api,root,{'path':reference['path'],'sha256':reference['sha256']})
    session=read_session(api,root,reference['path'])
    if session.get('schema')!=SESSION:api.fail('legacy-success-session-version')
    if session['candidate_sha256']!=_id(api,session['candidate']):api.fail('legacy-success-candidate')
    snapshot=_context_read(api,root,session['context'])
    if _id(api,snapshot)!=session['context_sha256']:api.fail('legacy-success-context')
    if snapshot.get('candidate_sha256')!=session['candidate_sha256']:api.fail('legacy-success-context-candidate')
    collector=reference.get('collector_source')
    if collector is not None:
        if (set(collector)!={'path','text'} or collector['path'] not in {
                'scripts/skill_case_collector.py','.agents/skills/quick-dev-tdd-adapter/tools/pytest_case_collector.py'}
            or snapshot['inputs'].get(collector['path'],{}).get('sha256')!=api.digest(collector['text'].encode('utf-8'))):
            api.fail('legacy-success-collector-source')
    physical=validate_groups(api,session,snapshot)
    key=reference['unit']
    if key not in physical:api.fail('legacy-success-physical-unit')
    unit=session['units'][key]
    if not (reference['selector']==unit['target'] or reference['selector'].startswith(unit['target']+'::')):
        api.fail('legacy-success-selector')
    from skill_baseline_continuation import MAX_ATTEMPTS
    history=unit['attempts']
    if (not isinstance(history,list) or not 1<=len(history)<=MAX_ATTEMPTS
        or any(record.get('outcome') not in {'passed','failed'} for record in history)
        or unit['state']!=_state(history)):api.fail('legacy-success-original-history-shape')
    index=reference['attempt']
    if type(index) is not int or not 0<=index<len(history):api.fail('legacy-success-attempt-index')
    cases=target_cases(session['candidate']['skills'][unit['skill']],unit['target'])
    authenticated=[];nonces=set();previous=None
    for number,record in enumerate(history):
        if record['binding']!=binding(api,session,snapshot,key,number) or record['nonce'] in nonces:
            api.fail('legacy-success-binding')
        nonces.add(record['nonce'])
        directory=api.path(root,record['source']['path']).parent
        actual=attempt(api,root,unit['target'],directory,record['binding'],expected_cases=cases)
        if actual!=record:api.fail('legacy-success-original-changed')
        start=_read(api,root,actual['artifacts']['budget-start.json'])
        end=_read(api,root,actual['artifacts']['budget-end.json'])
        prior=start['prior']
        if (set(end)!={'spent','failures'} or not 0<=prior['failures']<2
            or end['failures']!=prior['failures']+int(actual['outcome']=='failed')
            or not 0<=prior['spent']<=end['spent']<=1800
            or start['active_attempt']['nonce']!=actual['nonce']
            or (previous and (prior['spent']<previous['spent'] or prior['failures']<previous['failures']))):
            api.fail('legacy-success-budget-proof')
        previous=end;authenticated.append(actual)
    actual=authenticated[index]
    if actual['outcome']!='passed':api.fail('legacy-success-original-changed')
    if any(record['outcome']=='failed' for record in history):
        from skill_baseline_continuation import historical_resolution
        if not historical_resolution(api,root,reference['path'],unit['target']):
            api.fail('legacy-success-original-resolution-unavailable')
    # Native binding, nonce, argv and artifacts remain verbatim, including the
    # historical producer root. No old root is opened and no owner is invented.
    return dict(actual,schema=LEGACY_SUCCESS_ORIGINAL,legacy_session=session,
        legacy_snapshot=snapshot,legacy_reference=reference,legacy_cases=cases)


def _legacy_applicability(api,root,original,current,row,*,live=True):
    import os,platform,sys,stat,importlib.metadata
    reasons=[];snapshot=original['legacy_snapshot'];old_inputs=snapshot['inputs']
    if not current['complete']:return list(current['reasons'])
    files=current.get('target_files')
    if not isinstance(files,dict):return ['legacy-target-input-metadata-missing']
    for name,sha in files.items():
        if old_inputs.get(name,{}).get('sha256')!=sha:reasons.append('legacy-input-changed:'+name)
    for name in row.get('dependency_contract',{}).get('collector_rules',[]):
        if name=='scripts/skill_case_collector.py':continue
        if name not in current['files'] or old_inputs.get(name,{}).get('sha256')!=current['files'][name]:
            reasons.append('legacy-collector-rule-changed:'+name)
    for key,value in current['cases'].items():
        if key not in original['legacy_cases'] or not case_inputs_equal(original['legacy_cases'][key],value):
            reasons.append('legacy-case-changed:'+key)
    for value in current['namespaces'].values():
        declaration=value['declaration'];recursive=True;kind='all'
        if isinstance(declaration,dict):
            base=declaration['path'];recursive=declaration['recursive'];kind=declaration['kind']
        else:base=declaration
        base=Path(base).as_posix();prefix='' if base=='.' else base+'/'
        entries=[]
        for name,metadata in old_inputs.items():
            if not name.startswith(prefix) or name==base:continue
            relative=name[len(prefix):]
            if not recursive and '/' in relative:continue
            if set(Path(relative).parts)&api.SKIP_PARTS or Path(relative).suffix in {'.pyc','.pyo'}:continue
            directory=stat.S_ISDIR(metadata['mode'])
            if kind=='python' and not directory and Path(relative).suffix.casefold() not in {'.py','.pyd','.dll'}:continue
            entries.append([relative,'dir' if directory else 'file'])
        if sorted(entries)!=value['entries']:reasons.append('legacy-namespace-changed:'+base)
    collector=original['legacy_reference'].get('collector_source')
    version=current.get('collector_semantics_version','class.v1' if not live else 'module.v1')
    semantics=_collector_semantics(collector['text'],version) if collector else None
    if not semantics or semantics!=current.get('collector_semantics'):reasons.append('legacy-collector-incompatible')
    environment=current['environment']
    if environment['python']!=snapshot['python'] or environment['platform']!=snapshot['platform']:
        reasons.append('legacy-interpreter-profile-changed')
    if environment['executable_sha256'] not in snapshot['python_binaries'].values():
        reasons.append('legacy-interpreter-bytes-changed')
    if (environment['flags']['optimize']!=snapshot['flags']['optimize']
        or environment['flags']['utf8']!=snapshot['flags']['utf8_mode']):reasons.append('legacy-interpreter-flags-changed')
    # Legacy snapshots retain installed bytes but not selected environment values.
    # A source-audited empty relevant-key set can be checked; unknown/keyed or
    # controlled recipes cannot borrow facts the old producer never observed.
    if row['environment_profile'].get('environment_keys')!=[] or row['environment_profile'].get('execution_mode'):
        reasons.append('legacy-environment-metadata-insufficient')
    reasons.extend(_legacy_startup_environment(api,root,original,current))
    for name,package in environment['distributions'].items():
        matches=[v for v in snapshot['distributions'].values() if v['name'].casefold()==name.casefold()
            and v['version']==package['version'] and v['selected_version']==package['version']]
        if len(matches)!=1:
            reasons.append('legacy-distribution-changed:'+name);continue
        location=matches[0]['location']
        for relative,sha in package['files'].items():
            file=os.path.normpath(str(Path(location)/relative))
            if snapshot['installed_files'].get(file)!=sha:
                reasons.append('legacy-distribution-input-changed:'+name);break
    return sorted(set(reasons))


def _legacy_startup_environment(api,root,original,current):
    from skill_baseline_continuation import _read
    # Use only hash-bound native runtime observations. Current absence cannot
    # establish what an inherited legacy producer actually started with.
    report=_read(api,root,original['artifacts']['case-report.json'])
    runtime=report.get('runtime',{})
    values=runtime.get('startup_environment') if runtime.get('schema')=='toolchain.pytest-runtime-observation.v1' else None
    keys=set(current['profile'].get('environment_keys',[]))|{
        'PYTEST_DISABLE_PLUGIN_AUTOLOAD','PYTEST_ADDOPTS','PYTEST_PLUGINS',
        'PYTHONPATH','PYTHONHOME','PYTHONHASHSEED','PYTHONCASEOK','PATH'}
    if not isinstance(values,dict) or not keys<=set(values):
        return ['legacy-environment-metadata-insufficient']
    # run_unit prepends exactly these producer-bound launch directories. Compare
    # the parent stage sealed in input_contract, without live path/env reads.
    import os,itertools
    normalized=dict(values);tails={}
    for key,prefix in [('PATH',str(Path(original['binding']['executable']).parent)),
        ('PYTHONPATH',str(Path(original['binding']['producer_root'])/'scripts'))]:
        value=values[key];launch=prefix+os.pathsep
        if not isinstance(value,str) or not value.startswith(launch):
            return ['legacy-startup-environment-changed']
        tail=value[len(launch):]
        tails[key]=[tail] if tail else [None,'']
    # Missing and empty parent values produce the same deterministic child tail.
    for path,pythonpath in itertools.product(tails['PATH'],tails['PYTHONPATH']):
        normalized.update(PATH=path,PYTHONPATH=pythonpath)
        if _id(api,{key:normalized[key] for key in sorted(keys)})==current['environment']['environment_sha256']:
            return []
    return ['legacy-startup-environment-changed']


def legacy_claim(api,root,plan_,obligation,reference,*,live):
    original=verify_legacy_success(api,root,reference)
    group=next(g for g in plan_['physical_groups'].values() if obligation['obligation_id'] in g['members'])
    current=input_contract(api,root,group['row']) if live else obligation['input_contract']
    if inputs_unavailable(api,current):
        return unavailable_claim(api,{**obligation,'input_contract':current},reference=reference,attempt=original)
    reasons=_legacy_applicability(api,root,original,current,group['row'],live=live)
    if obligation['execution_context']:reasons.append('unsupported-execution-context')
    report=api.read_json(api.path(root,original['artifacts']['case-report.json']['path']))
    exit_=api.read_json(api.path(root,original['artifacts']['exit.json']['path']))
    projected=project(api,report,exit_,obligation['selector'],current.get('cases',{}))
    if projected['evidence_state']!='passed':reasons+=projected['reasons'] or [projected['evidence_state']]
    return {'schema':'toolchain.skill-regression-claim.v3','coverage_request_id':plan_['coverage_request_id'],
        'obligation_id':obligation['obligation_id'],'origin':'reused','original_kind':'native-v2',
        'attempt':reference,'attempt_id':original['binding']['physical_execution_id'],
        'input_contract_sha256':_id(api,current),'nodes':projected['nodes'],'phase_count':len(projected['phases']),
        'evidence_state':'incomplete' if reasons else 'passed','cause':'unknown' if reasons else 'skill',
        'affected_obligations':[obligation['obligation_id']],'reasons':sorted(set(reasons)),
        'references':[reference,original['source']],'next_action':'diagnose-legacy-applicability' if reasons else 'none','authorizes':[]}

COLLECTOR_OBSERVATION_AST='e1bfbb2b4bdf3c95cf5fc1bbbba45c3b76be387b59676bf418d86471dbc2dd88'


def _collector_semantics(text,version='module.v1'):
    import ast,copy
    tree=ast.parse(text);klass=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Collector')
    result={};methods={}
    approved={'pytest_configure':'self._runtime(config)',
        'pytest_sessionfinish':'self._runtime(session.config)'}
    approved={name:ast.dump(ast.parse(call).body[0],include_attributes=False) for name,call in approved.items()}
    functions=[node for node in klass.body if isinstance(node,ast.FunctionDef)]
    runtime=[node for node in functions if node.name=='_runtime']
    calls=[(method.name,node) for method in functions for node in ast.walk(method)
        if isinstance(node,ast.Expr) and isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Attribute)
        and isinstance(node.value.func.value,ast.Name) and node.value.func.value.id=='self' and node.value.func.attr=='_runtime']
    initialization=ast.dump(ast.parse('self.runtime = {}').body[0],include_attributes=False)
    initializers=[node for method in functions if method.name=='__init__' for node in method.body
        if ast.dump(node,include_attributes=False)==initialization]
    has_observation=bool(runtime or calls or initializers)
    if has_observation and (len(runtime)!=1 or len(calls)!=2 or len(initializers)!=1
        or any(name not in approved or node not in next(method.body for method in functions if method.name==name)
            or ast.dump(node,include_attributes=False)!=approved[name] for name,node in calls)):
        return None
    for original in klass.body:
        if not isinstance(original,ast.FunctionDef):continue
        if original.name=='_runtime':
            if hashlib.sha256(ast.dump(original,include_attributes=False).encode()).hexdigest()!=COLLECTOR_OBSERVATION_AST:
                return None
            continue
        method=copy.deepcopy(original)
        approved={'pytest_configure':'self._runtime(config)',
            'pytest_sessionfinish':'self._runtime(session.config)'}.get(method.name)
        observation=ast.dump(ast.parse(approved).body[0],include_attributes=False) if approved else None
        retained=[];removed=False
        for node in method.body:
            if not removed and observation and ast.dump(node,include_attributes=False)==observation:
                removed=True
            else:retained.append(node)
        method.body=retained
        if method.name=='__init__' and has_observation:
            method.body=[n for n in method.body if not (isinstance(n,ast.Assign) and len(n.targets)==1
                and isinstance(n.targets[0],ast.Attribute) and isinstance(n.targets[0].value,ast.Name)
                and n.targets[0].value.id=='self' and n.targets[0].attr=='runtime' and isinstance(n.value,ast.Dict)
                and not n.value.keys)]
        methods[method.name]=method
        result[method.name]=ast.dump(method,include_attributes=False)
    if version=='class.v1':
        return hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()
    if version!='module.v1':return None
    # One byte-bound historical adapter migration, not arbitrary module slicing.
    # The old native context authenticates this complete source before use.
    pinned_owned=hashlib.sha256(text.encode('utf-8')).hexdigest()=='1913901d41037c5183448bc523fd067abb15d1868b84f2d418aad0103c091c48'
    body=[]
    for node in tree.body:
        if isinstance(node,ast.Expr) and isinstance(node.value,ast.Constant) and isinstance(node.value.value,str):continue
        if isinstance(node,ast.ClassDef) and node.name=='Collector':
            node=copy.deepcopy(node)
            node.body=[methods[m.name] if isinstance(m,ast.FunctionDef) else m for m in node.body
                if not (isinstance(m,ast.FunctionDef) and m.name=='_runtime')]
            body.append(node)
        elif not pinned_owned:
            body.append(node)
        elif (isinstance(node,ast.ImportFrom) and node.module=='__future__') or isinstance(node,ast.Try):
            body.append(node)
        elif isinstance(node,ast.Import) and len(node.names)==1 and node.names[0].name in {'re','pytest'}:
            body.append(node)
    tree.body=body
    return hashlib.sha256(ast.dump(tree,include_attributes=False).encode()).hexdigest()
