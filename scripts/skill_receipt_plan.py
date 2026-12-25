"""ADR-0041/0062. Resolve exact catalog consumers and freeze their tested inputs."""
import json
import importlib.metadata
import os
from pathlib import Path
from functools import lru_cache
import struct
import shutil
import subprocess
import sys

import skill_baseline_evidence as evidence


def identity(api, value):
    return api.digest(api.wire(value))


def source(api, root, names, policy):
    return identity(api, {name: api.fingerprint(root, name, policy)['sha256'] for name in sorted(names)})


def check_subject(journal, candidate):
    captured={name:skill['fingerprint']['sha256'] for name,skill in candidate['skills'].items()}
    if set(captured)!=set(journal.manifest['names']) or identity(journal.api,captured)!=journal.version:
        journal.api.fail('receipt-captured-subject-mismatch')


def provenance(api, root):
    revision = subprocess.check_output(
        ['git', '--no-optional-locks', 'rev-parse', '--verify', 'HEAD^{commit}'], cwd=root, text=True).strip()
    from skill_admission_release import READER_FILES
    executor = {p: api.digest((root / 'scripts' / p).read_bytes()) for p in READER_FILES}
    return {'git_revision': revision, 'executor_sha256': identity(api, executor),
            'python': sys.executable, 'root': str(root)}


def _without_notes(record):
    # Only the enclosing typed policy record owns these annotations. Its nested
    # values include file, package and case maps with arbitrary user names.
    return {k:v for k,v in record.items() if k not in {'reason','rationale','description'}}


def _pinned_contract(contract):
    """Freeze the declared commit/path/SHA-256 even if that exact blob is temporarily absent."""
    launch=contract.get('environment',{}).get('launch_requirements',{})
    refs=[]
    restorable=set()
    for spec in launch.get('git_refs',[]):
        if 'commit' in spec and 'sha256' in spec and (spec.get('blob') is None or
                'sha256:'+spec['blob']['sha256']==spec['sha256']):
            restorable.add('launch-git-blob-unavailable:'+spec['commit']+':'+spec['path'])
            spec={k:v for k,v in spec.items() if k!='blob'}
        refs.append(spec)
    if not restorable:
        return contract
    reasons=[r for r in contract['reasons'] if r not in restorable]
    return {**contract,'reasons':reasons,'complete':not reasons,'environment':{**contract['environment'],
            'launch_requirements':{**launch,'git_refs':refs}}}


def physical_id(api,row,contract,signature,consumer):
    declaration=contract['declaration']
    isolation=row.get('isolation',{})
    context=consumer.get('execution_context',{})
    key={'selector':row['selector'],'inputs':signature,'context':context,
         'isolation':_without_notes(isolation),'resources':row['resource_keys'],
         'constraints':_without_notes(row['grouping_constraints']),'required_by':row['required_by']}
    share=(_pinned_contract(contract)['complete'] and isolation.get('state_completeness')=='complete'
           and declaration.get('dynamic_inputs')==[] and declaration.get('services')==[]
           and not row['resource_keys'] and consumer['relationship']!='unrelated' and not context)
    if not share:
        key['instance']=consumer['obligation_id']
    return identity(api,key)


def resources(row,consumer):
    """A typed consumer-specific lock contract changes real dispatch isolation."""
    context=consumer.get('execution_context',{})
    if not context:
        return sorted(set(row['resource_keys'])),True
    keys=context.get('resource_keys') if isinstance(context,dict) and set(context)=={'resource_keys'} else None
    if not isinstance(keys,list) or not all(isinstance(k,str) and k.strip() for k in keys):
        return row['resource_keys'],False
    return sorted(set(row['resource_keys'])|set(keys)),True


def input_identity(api, contract):
    contract=_pinned_contract(contract)
    contract={**contract,**{k:_without_notes(contract[k]) for k in ('declaration','profile')}}
    if evidence.inputs_unavailable(api, contract):
        return identity(api, contract)
    environment = dict(contract['environment'])
    environment.pop('executable')
    # This projection must also work on an immutable previous attempt after
    # moving the repository or changing the caller's ambient environment.
    environment['environment_sha256'] = environment.pop('portable_environment_sha256')
    launches = environment.get('launch_requirements')
    if launches:
        environment['launch_requirements'] = {**launches, 'executables': [
            {k: v for k, v in tool.items() if k != 'path'} for tool in launches['executables']]}
    # Input files, case bodies, declared fixture data, import namespaces,
    # package contents and the execution recipe are already authoritative.
    # Keep reviewer notes and checkout-specific applicability diagnostics out.
    content = {k: v for k, v in contract.items() if k not in {'applicability_observations', 'environment'}}
    return identity(api, {**content, 'environment': environment})


def seal_environment(api,root,contract):
    if evidence.inputs_unavailable(api,contract):
        return contract
    profile=contract['profile']
    effective=evidence.execution_environment(api,root,profile,os.environ)
    values={k:effective.get(k) for k in evidence.environment_keys(profile)}
    if identity(api,values)!=contract['environment']['environment_sha256']:
        api.fail('receipt-environment-changed-during-projection')
    for key in ('PATH','PYTHONPATH'):
        if values.get(key):
            parts=[]
            for item in values[key].split(os.pathsep):
                path=Path(item)
                if path.is_absolute() and path.is_relative_to(root):
                    item='$REPO/'+path.relative_to(root).as_posix()
                parts.append(item)
            values[key]=parts
    contract['environment']['portable_environment_sha256']=identity(api,values)
    return contract


class Projection:
    """One plan calculation. Never shares an evidence or legacy-state cache."""
    def __init__(self, api, root):
        self.api, self.root = api, root
        self.policy = api.policy(root)
        self.names = sorted(api.registered_skills(root, self.policy))
        rows = evidence.catalog_rows(api, root, self.names, policy_=self.policy)
        self.rows = {row['selector']: row for row in rows}
        self.instances = {c['obligation_id']: row['selector'] for row in rows for c in row['consumers']}
        self._namespaces = {}
        self._distributions = {}
        self._snapshots = {}
        self._contracts = {}

    def snapshot(self,names):
        key=tuple(sorted(names))
        if key not in self._snapshots:
            self._snapshots[key]=self.api.candidate(self.root,list(key))
        return self._snapshots[key]

    def parallel(self,row):
        isolation=row.get('isolation',{})
        return (isolation.get('state_completeness')=='complete' and isolation.get('parallel_safe') is True
                and row['selector'] in self.policy.get('regression_execution',{}).get('parallel_targets',[]))

    def incidental(self,consumer):
        if consumer['role']!='incidental':
            return None
        ref=consumer.get('unrelated_evidence')
        if not ref or self.api.digest(self.api.path(self.root,ref['source'].split('::',1)[0]).read_bytes())!=ref['source_sha256']:
            self.api.fail('regression-incidental-evidence-changed')
        return ref

    def contract(self, row):
        def namespace(api, root, spec, missing):
            key = (api.wire(spec), tuple(sorted(missing)))
            if key not in self._namespaces:
                namespace = evidence.resolution_namespace(api, root, spec, missing)
                # Receipt creation owns this directory. Preview and the first
                # manifest must see the same root namespace as native execution.
                if (namespace is not None and isinstance(spec,dict) and spec['path']=='.' and not spec['recursive']
                        and not any(Path(name)==Path('logs') for name,_ in namespace['entries'])):
                    output = api.path(root, 'logs', exists=False)
                    if output.exists() and not output.is_dir():
                        api.fail('receipt-logs-path-not-directory')
                    entries = namespace['entries']
                    entries.append(['logs', 'dir'])
                    entries.sort(key=lambda entry: Path(entry[0]))
                self._namespaces[key] = namespace
            return self._namespaces[key]

        def distributions(api, names, controlled, applicability):
            key = tuple(sorted(set(names))), controlled, applicability
            if key not in self._distributions:
                self._distributions[key] = evidence.current_distributions(api, *key)
            return self._distributions[key]

        selector=row['selector']
        if selector in self._contracts:
            return self._contracts[selector]
        contract=evidence.input_contract(self.api, self.root, row, include_runner=False,
                                      policy_reader=lambda _: self.policy, namespace_reader=namespace,
                                      distribution_reader=distributions)
        collector=self.root/'scripts/skill_case_collector.py'
        if contract.get('collector_semantics_version') and not contract.get('collector_semantics') and collector.is_file():
            contract['unrecognized_collector_sha256']=self.api.digest(collector.read_bytes())
        contract=seal_environment(self.api,self.root,contract)
        self._contracts[selector]=contract
        return contract

    def manifest(self, names, targets, instances, all_members=False):
        if not names or not set(names) <= set(self.names):
            self.api.fail('receipt-unknown-consumer')
        if all_members and (targets or instances) or not (all_members or targets or instances):
            self.api.fail('receipt-exact-scope-required')
        if set(targets) - self.rows.keys() or set(instances) - self.instances.keys():
            self.api.fail('receipt-unknown-scope')
        selected = set(self.rows) if all_members else set(targets) | {self.instances[i] for i in instances}
        members, groups = {}, {}
        for selector in sorted(selected):
            row = self.rows[selector]
            consumers = [c for c in row['consumers'] if c['consumer'] in names and (
                all_members or selector in targets or c['obligation_id'] in instances)]
            if not consumers:
                if all_members:
                    continue
                self.api.fail('receipt-scope-consumer-mismatch')
            try:
                contract=self.contract(row)
            except subprocess.SubprocessError as error:
                contract={'schema':evidence.INPUT_UNAVAILABLE,'selector':selector,'complete':False,
                          'declaration':row.get('dependency_contract',{}),'profile':row.get('environment_profile',{}),
                          'reasons':['launch-probe-failed'],'unavailable':[{'kind':'subprocess','cause':'environment',
                          'selector':selector,'detail':str(error)}]}
            signature = input_identity(self.api, contract)
            missing = contract.get('unavailable', [])
            frozen_contract=_pinned_contract(contract)
            broad=(not missing and not frozen_contract['complete']
                   and not any(reason.startswith('launch-') for reason in frozen_contract['reasons']))
            for consumer in consumers:
                oid = consumer['obligation_id']
                required = consumer['relationship'] != 'unrelated'
                gid = physical_id(self.api,row,contract,signature,consumer)
                keys,supported=resources(row,consumer)
                groups.setdefault(gid, {'selector': selector, 'members': [], 'signature': signature,
                    'resource_keys': keys, 'parallel': self.parallel(row),
                    **({'broad_candidate':identity(self.api,self.snapshot(names))} if broad else {}),
                    'unavailable': missing, 'unsupported_context': not supported})['members'].append(oid)
                members[oid] = {'consumer': consumer['consumer'], 'selector': selector, 'group': gid,
                                'required': required, 'role': consumer['role']}
                incidental=self.incidental(consumer)
                if incidental:
                    members[oid]['unrelated_evidence']=incidental
        if not members or set(instances) - members.keys():
            self.api.fail('receipt-empty-or-mismatched-scope')
        for group in groups.values():
            group['members'].sort()
        subject = source(self.api, self.root, names, self.policy)
        scope = {'names': sorted(names), 'all_members': all_members and set(names)==set(self.names),
                 'members': members, 'groups': groups}
        return {**scope, 'source_version': subject, 'input_fingerprint': identity(self.api, scope)}

    def membership_matches(self,oid,member):
        if self.instances.get(oid)!=member['selector']:
            return False
        consumer=next(c for c in self.rows[member['selector']]['consumers'] if c['obligation_id']==oid)
        return (member['consumer']==consumer['consumer'] and member['role']==consumer['role']
                and member['required']==(consumer['relationship']!='unrelated')
                and member.get('unrelated_evidence')==self.incidental(consumer))

    def current_group(self, manifest, gid, *, allow_missing=False, enrolled=None):
        saved = manifest['groups'][gid]
        member_ids = saved['members']
        # Repeat exactly the projection used at creation, including the current
        # consumer mapping and executable semantics. Only this group is read.
        row = self.rows.get(saved['selector'])
        if row is None or any(self.instances.get(oid) != saved['selector'] for oid in member_ids):
            self.api.fail('receipt-catalog-membership-changed')
        contract = self.contract(row)
        if evidence.inputs_unavailable(self.api, contract) and not allow_missing:
            self.api.fail('receipt-member-input-unavailable:' + json.dumps(contract['unavailable']))
        blockers=[r for r in contract['reasons'] if r.startswith('launch-')]
        if blockers and not allow_missing:
            self.api.fail('receipt-member-launch-unavailable:'+json.dumps(blockers))
        if input_identity(self.api, contract) != saved['signature']:
            self.api.fail('receipt-member-input-changed:' + saved['selector'])
        if saved.get('broad_candidate'):
            snapshot=enrolled if enrolled is not None else self.snapshot(manifest['names'])
            if identity(self.api,snapshot)!=saved['broad_candidate']:
                self.api.fail('receipt-current-broad-candidate-changed:'+saved['selector'])
        if saved['unsupported_context']:
            self.api.fail('receipt-unsupported-consumer-execution-context')
        for consumer in row['consumers']:
            oid=consumer['obligation_id']
            if oid not in member_ids:
                continue
            member=manifest['members'][oid]
            required=consumer['relationship']!='unrelated'
            if (physical_id(self.api,row,contract,saved['signature'],consumer)!=gid or not self.membership_matches(oid,member)
                    or member['required']!=required or member['role']!=consumer['role']):
                self.api.fail('receipt-member-contract-changed')
        return {'group_id': gid, 'selector': saved['selector'], 'members': list(member_ids),
                'row': row, 'input_contract': contract,
                'execution_contexts': {oid: next(c.get('execution_context', {}) for c in row['consumers']
                                           if c['obligation_id'] == oid) for oid in member_ids}}


def watch_description(api,contract):
    # This is a hot-path invalidation hint only. Admission always opens and
    # verifies actual bytes. Unbounded dynamic/Git inputs get a fresh contract.
    declaration=contract['declaration']
    if (not contract['complete'] or declaration.get('services') or
            any(not isinstance(name,str) or name not in contract['files'] for name in declaration.get('dynamic_inputs',[]))):
        return None
    launch=contract['environment'].get('launch_requirements',{})
    git_inputs=launch.get('git_refs',[])
    if any('ledger_registry' in spec or not (spec.get('blob') or spec.get('actual_tree')) for spec in git_inputs):
        return None
    names=set(contract['files'])|{api.POLICY}
    names.add('scripts/skill_case_collector.py')
    directory=Path(contract['selector'].split('::',1)[0]).parent
    for folder in (directory,*directory.parents):
        for name in ('conftest.py','pytest.ini','.pytest.ini','pytest.toml','.pytest.toml','pyproject.toml','tox.ini','setup.cfg'):
            names.add((folder/name).as_posix())
    for namespace in contract['namespaces'].values():
        spec=namespace['declaration']
        prefix=Path(spec['path'] if isinstance(spec,dict) else spec)
        names.add(prefix.as_posix())
        if not isinstance(spec,dict) or spec['recursive']:
            names.update((prefix/name).as_posix() for name,kind in namespace['entries'] if kind=='dir')
    return {'files':sorted(names),'distributions':sorted(contract['environment']['distributions']),
            'profile':contract['profile'],'git_inputs':git_inputs,
            'tools':[tool['name'] for tool in launch.get('executables',[])]}


@lru_cache(maxsize=1)
def _ntfs_reader():
    import ctypes
    from ctypes import wintypes as w
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    create=kernel.CreateFileW
    create.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE]
    create.restype=w.HANDLE
    control=kernel.DeviceIoControl
    control.argtypes=[w.HANDLE,w.DWORD,w.LPVOID,w.DWORD,w.LPVOID,w.DWORD,ctypes.POINTER(w.DWORD),w.LPVOID]
    kernel.CloseHandle.argtypes=[w.HANDLE]
    def observe(file):
        handle=create(str(file),0x80000000,5,None,3,0x00200000,None)
        if handle in (None,w.HANDLE(-1).value):
            raise OSError('receipt-watch-file-unavailable')
        try:
            output=ctypes.create_string_buffer(4096)
            length=w.DWORD()
            versions=struct.pack('<HH',2,2)
            if (not control(handle,0x900eb,versions,len(versions),output,len(output),ctypes.byref(length),None)
                    or length.value<60 or struct.unpack_from('<H',output,4)[0]!=2):
                raise OSError('receipt-watch-usn-unavailable')
            reference,_,usn=struct.unpack_from('<QQq',output,8)
            if not reference or usn<=0:
                raise OSError('receipt-watch-no-usable-usn')
            return reference,usn
        finally:
            kernel.CloseHandle(handle)
    return observe


def file_stamp(file):
    info=file.lstat()
    base=(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_mode,getattr(info,'st_file_attributes',0))
    if os.name!='nt':
        return (*base,info.st_ctime_ns)
    if info.st_file_attributes & 0x400:
        raise OSError('receipt-watch-reparse-point')
    return (*base,*_ntfs_reader()(file))


class InputWatch:
    def __init__(self,api,root):
        self.api,self.root=api,root
        self.stats={}
        self.packages={}

    def git_stamp(self,specs,env,git):
        # Batch-resolve the actual named refs, commits and blobs each time.
        # A local object's bytes are watched through its loose file or its
        # pack/index. Alternate stores, replace refs and custom object lookup
        # require the authoritative byte reader on every selected resume.
        if not specs:
            return []
        if not git or any(env.get(k) for k in ('GIT_OBJECT_DIRECTORY','GIT_ALTERNATE_OBJECT_DIRECTORIES',
                'GIT_DIR','GIT_COMMON_DIR','GIT_NAMESPACE','GIT_REPLACE_REF_BASE','GIT_CONFIG_COUNT')):
            return None
        base=self.root/'.git'
        objects=base/'objects'
        if (not objects.is_dir() or (base/'commondir').exists() or (objects/'info/alternates').exists()
                or (objects/'info/http-alternates').exists() or (base/'info/grafts').exists()):
            return None
        env={**env,'GIT_NO_LAZY_FETCH':'1','GIT_OPTIONAL_LOCKS':'0'}
        from skill_regression_modes import _git
        try:
            replacements=_git(git,self.root,env,'for-each-ref','--count=1','--format=%(refname)','refs/replace')
            if replacements.returncode or replacements.stdout.strip():
                return None
            expressions=set()
            for spec in specs:
                ref=spec.get('commit') or spec['ref']
                expressions.update((ref+'^{commit}',ref+':'+spec['path']))
            request=('\n'.join(sorted(expressions))+'\n').encode()
            check=_git(git,self.root,env,'cat-file','--batch-check=%(objectname) %(objecttype) %(objectsize)',
                       input_data=request,binary=True,stdout_limit=len(request)+100*len(expressions))
            lines=check.stdout.splitlines()
            if check.returncode or len(lines)!=len(expressions) or any(
                    len(line.split())!=3 or line.split()[1] not in (b'commit',b'tree',b'blob') for line in lines):
                return None
            ids=sorted({line.split()[0].decode('ascii') for line in lines})
            packs=sorted((file.name,self.stat(file)) for file in (objects/'pack').glob('*') if file.is_file())
            return [self.stat(Path(git)),self.api.digest(check.stdout),packs,
                    [self.stat(objects/oid[:2]/oid[2:]) for oid in ids]]
        except (OSError,subprocess.SubprocessError,UnicodeError):
            return None

    def stat(self,file):
        if file not in self.stats:
            try:
                if file.is_dir():
                    # NTFS does not increment a directory's USN for each child
                    # name change. Capture names/types including reparse points.
                    with os.scandir(file) as children:
                        self.stats[file]=sorted((e.name,e.is_dir(follow_symlinks=False),
                            getattr(e.stat(follow_symlinks=False),'st_file_attributes',0)&0x400) for e in children)
                else:
                    self.stats[file]=file_stamp(file)
            except FileNotFoundError:
                self.stats[file]=('absent',)
        return self.stats[file]

    def signature(self,description):
        if description is None:
            return None
        try:
            return self._signature(description)
        except (OSError,ImportError,subprocess.SubprocessError):
            return None

    def _signature(self,description):
        profile=description['profile']
        environment=evidence.execution_environment(self.api,self.root,profile,os.environ)
        native=evidence.native_environment(self.api,self.root,profile,os.environ)
        tools={}
        for name in description.get('tools',[]):
            resolved=shutil.which(name,path=native.get('PATH'))
            if not resolved:
                return None
            tools[name]=[str(Path(resolved).resolve()),self.stat(Path(resolved))]
        git=self.git_stamp(description.get('git_inputs',[]),native,shutil.which('git',path=native.get('PATH')))
        if git is None:
            return None
        packages={}
        for name in description['distributions']:
            if name not in self.packages:
                package=importlib.metadata.distribution(name)
                self.packages[name]=identity(self.api,[(str(f),self.stat(Path(package.locate_file(f))))
                    for f in package.files or () if not str(f).endswith(('.pyc','.pyo'))])
            packages[name]=self.packages[name]
        return identity(self.api,{'files':[self.stat(self.root/name) for name in description['files']],
            'packages':packages,'executable':self.stat(Path(sys.executable)),
            'environment':{k:environment.get(k) for k in evidence.environment_keys(profile)},'tools':tools,'git':git})
