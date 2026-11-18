"""Accepted ADR-0041: bounded semantic views over authenticated original facts.

Catalog declarations describe reviewed read boundaries. This module never
rewrites a receipt, supplies a missing historical value, or settles a resource.
"""
from copy import deepcopy
from pathlib import Path
import ast

SCHEMA='toolchain.regression-bounded-applicability.v1'
UNUSED_STARTUP={'PATH','PYTHONPATH','PYTHONHOME','PYTHONUTF8','PYTHONIOENCODING'}


def distribution_closure(names):
    """Active runtime requirements of the actually selected pytest/plugins."""
    import importlib.metadata
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    result={canonicalize_name(name) for name in names};pending=sorted(result)
    while pending:
        name=pending.pop()
        try:distribution=importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:continue
        for text in distribution.requires or ():
            requirement=Requirement(text)
            if requirement.marker and not requirement.marker.evaluate({'extra':''}):continue
            dependency=canonicalize_name(requirement.name)
            if dependency not in result:result.add(dependency);pending.append(dependency)
    return result


def scope(contract):
    value=contract.get('declaration',{}).get('applicability')
    if value is None:return None
    fields={'schema','historical','text_io','ambient_environment','local_imports',
            'file_operations','reason'}
    if (not isinstance(value,dict) or set(value)!=fields or value['schema']!=SCHEMA
            or value['historical'] not in {'complete','sealed-source-closure'}
            or value['text_io']!='explicit-or-generated-ascii'
            or value['ambient_environment']!='unused' or value['local_imports']!='sealed-files'
            or not isinstance(value['reason'],str) or not value['reason'].strip()
            or not isinstance(value['file_operations'],list)):
        raise ValueError('regression-bounded-applicability-declaration')
    declaration=contract.get('declaration',{})
    if declaration.get('services')!=[] or declaration.get('dynamic_inputs')!=[]:
        raise ValueError('regression-bounded-applicability-dynamic-inputs')
    operations=value['file_operations']
    if (any(not isinstance(x,dict) or set(x)!={'path','operation'} or x['operation']!='is_file'
            or x['path'] not in declaration.get('data',[]) for x in operations)
            or len({x['path'] for x in operations})!=len(operations)):
        raise ValueError('regression-bounded-applicability-operation')
    return value


def observations(api,root,contract,profile):
    import os
    import skill_baseline_evidence as evidence
    reviewed=scope(contract)
    if reviewed is None:return None
    environment=evidence.native_environment(api,root,profile,os.environ)
    return {'startup':{key:environment.get(key) for key in evidence.STARTUP_ENVIRONMENT},
        'file_operations':{x['path']:{'operation':'is_file',
            'value':api.path(root,x['path'],exists=False).is_file()} for x in reviewed['file_operations']}}


def recorded_startup(api,root,attempt):
    """The native collector can observe startup even without a profile binding."""
    value=attempt['binding'].get('startup_environment')
    if isinstance(value,dict):return value
    reference=attempt.get('artifacts',{}).get('case-report.json')
    if not reference:return None
    file=api.path(root,reference['path']);raw=file.read_bytes()
    if api.digest(raw)!=reference['sha256']:raise ValueError('regression-startup-artifact-changed')
    import json
    runtime=json.loads(raw).get('runtime',{})
    if (runtime.get('schema')=='toolchain.pytest-runtime-observation.v1'
            and runtime.get('source_backed') is True
            and runtime.get('executable')==attempt['binding']['executable']
            and isinstance(runtime.get('startup_environment'),dict)):
        return runtime['startup_environment']
    return None


def imported_names(api,root,contract):
    """Only for reviewed sealed-local imports, not arbitrary dynamic loaders."""
    names={'conftest'}
    for distribution in contract.get('environment',{}).get('distributions',{}).values():
        for relative in distribution.get('files',{}):
            if relative.endswith('.py'):
                names.add(relative.replace('\\','/').split('/')[0].split('.')[0])
    for relative in contract.get('target_files',{}):
        path=Path(relative)
        if path.suffix!='.py':continue
        names.add(path.stem)
        source=api.path(root,relative).read_text(encoding='utf-8-sig')
        for node in ast.walk(ast.parse(source)):
            if isinstance(node,ast.Import):
                for alias in node.names:names.update(alias.name.split('.'))
            elif isinstance(node,ast.ImportFrom) and node.module:
                names.update(node.module.split('.'));names.update(alias.name for alias in node.names)
    return names


def compare(api,root,old,current,row,strict,*,producer_root=None,source_startup=None,source_files=None):
    """Return an explainable comparison; original inputs remain untouched."""
    def reject(reason):return {'compatible':False,'reasons':[reason],'projections':changes,'authorizes':[]}
    changes=[]
    reviewed=scope(current)
    if reviewed is None:return reject('bounded-applicability-not-declared')
    if not current.get('complete'):return reject('current-input-contract-incomplete')
    if not old.get('complete') and reviewed['historical']!='sealed-source-closure':
        return reject('historical-input-contract-incomplete')
    missing_runtime=set(current.get('environment',{}).get('distributions',{}))-set(old.get('environment',{}).get('distributions',{}))
    if missing_runtime:return reject('historical-runtime-dependency-identity-missing:'+','.join(sorted(missing_runtime)))
    before=deepcopy(old);after=deepcopy(current)
    for view in (before,after):
        view.pop('applicability_observations',None)
        view['declaration'].pop('applicability',None)
    if not old.get('complete'):
        allowed={'unknown-dependencies','unknown-environment','missing-dependency-categories','unknown-resolution-namespace'}
        if (set(old.get('reasons',[]))-allowed or old.get('declaration',{}).get('services') not in (None,[])
                or old.get('declaration',{}).get('dynamic_inputs') not in (None,[])):
            return reject('historical-unclosed-executable-input')
        # A new reviewed closure can use only bytes already sealed by the native
        # input inventory or its authenticated original candidate, never today.
        files=dict(old.get('files',{}));supplemental=[]
        for path,digest in current.get('target_files',{}).items():
            recorded=files.get(path)
            if recorded is None:
                recorded=(source_files or {}).get(path)
                if recorded is None:return reject('historical-file-identity-missing:'+path)
                files[path]=recorded;supplemental.append(path)
            if recorded!=digest:return reject('required-input-content-changed:'+path)
        for category in ('implementation','fixtures','configuration','data','dynamic_inputs'):
            if set(old.get('declaration',{}).get(category,[]))-set(current['declaration'].get(category,[])):
                return reject('historical-dependency-dropped:'+category)
        old_profile={k:v for k,v in old.get('profile',{}).items() if k not in {'reason','status'}}
        new_profile={k:v for k,v in current.get('profile',{}).items() if k not in {'reason','status'}}
        if old_profile!=new_profile:return reject('execution-profile-changed')
        before.update(complete=True,reasons=[],contract_revision=after['contract_revision'],
            declaration=deepcopy(after['declaration']),profile=deepcopy(after['profile']),
            namespaces=deepcopy(after['namespaces']),files=files)
        changes.append({'kind':'sealed-source-closure','original_complete':False,
            'candidate_supplemental_files':supplemental,'negative_namespace':'reviewed-explicit-local-imports'})
    operations=current.get('applicability_observations',{}).get('file_operations',{})
    for operation in reviewed['file_operations']:
        path=operation['path'];now=operations.get(path)
        previous=old.get('applicability_observations',{}).get('file_operations',{}).get(path)
        if previous is None and path in old.get('files',{}):
            previous={'operation':'is_file','value':True}
        if previous is None:return reject('historical-file-operation-missing:'+path)
        if now!=previous:return reject('observed-file-operation-changed:'+path)
        # Remove only content equality from the comparison view. No new digest
        # is attributed to the old producer; its existence fact remains explicit.
        before.get('target_files',{}).pop(path,None);after.get('target_files',{}).pop(path,None)
        changes.append({'kind':'file-operation','path':path,'observation':previous})
    imported=None
    for key,namespace in after.get('namespaces',{}).items():
        previous=before.get('namespaces',{}).get(key)
        if previous==namespace:continue
        if previous is None:return reject('historical-resolution-namespace-missing')
        declaration=namespace.get('declaration',{})
        if (declaration!=previous.get('declaration') or not isinstance(declaration,dict)
                or declaration.get('kind')!='python' or declaration.get('recursive') is not False):
            return reject('resolution-namespace-changed')
        delta={tuple(x) for x in namespace['entries']}^{tuple(x) for x in previous['entries']}
        if imported is None:imported=imported_names(api,root,current)
        if any(entry[0].split('.')[0].casefold() in {name.casefold() for name in imported} for entry in delta):
            return reject('resolution-namespace-changed:'+declaration['path'])
        # Exact selectors never collect arbitrary neighboring tests. Only the
        # reviewed local-import boundary allows this name-based projection;
        # selected source and installed plugin module names remain relevant.
        before['namespaces'][key]={**previous,'entries':[x for x in previous['entries'] if tuple(x) not in delta]}
        after['namespaces'][key]={**namespace,'entries':[x for x in namespace['entries'] if tuple(x) not in delta]}
        changes.append({'kind':'unused-resolution-entries','path':declaration['path'],'entries':sorted(delta)})
    if before.get('environment')!=after.get('environment'):
        a=deepcopy(before.get('environment',{}));b=deepcopy(after.get('environment',{}))
        for view in (a,b):
            view.pop('environment_sha256',None)
            if view.get('flags',{}).get('utf8') not in (0,1):return reject('utf8-runtime-observation-missing')
            view['flags'].pop('utf8')
        if a!=b:return reject('runtime-or-distribution-changed')
        startup=current.get('applicability_observations',{}).get('startup')
        import skill_baseline_evidence as evidence
        critical=set(evidence.STARTUP_ENVIRONMENT)-UNUSED_STARTUP
        if (not isinstance(source_startup,dict) or not isinstance(startup,dict)
                or not critical<=set(source_startup) or not critical<=set(startup)):
            return reject('historical-startup-observation-missing')
        if any(source_startup[k]!=startup[k] for k in critical):return reject('pytest-startup-environment-changed')
        declared=set(current.get('profile',{}).get('environment_keys',[]))
        if declared-set(evidence.STARTUP_ENVIRONMENT):return reject('declared-environment-observation-missing')
        before['environment']=deepcopy(after['environment'])
        changes.append({'kind':'reviewed-encoding-and-ambient-context','ignored_startup_keys':sorted(UNUSED_STARTUP),
            'critical_startup_equal':sorted(critical),'runtime_and_distribution_bytes_equal':True})
    if not strict(api,root,before,after,row,producer_root=producer_root):return reject('effective-inputs-changed')
    return {'compatible':True,'reasons':[],'projections':changes,'authorizes':[]}
