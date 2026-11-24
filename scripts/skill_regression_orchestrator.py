"""ADR-0041: deterministic regression modes and live evidence applicability.

This component plans and verifies. The baseline owner alone starts native units.
No checkout mutation, admission publication or model call occurs here.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
from contextlib import ExitStack, contextmanager
import re
import stat
import subprocess
import sys
from time import perf_counter
from typing import NamedTuple
from skill_baseline_evidence import candidate_identity_cache, PROSPECTIVE_INPUT

POLICY='toolchain.regression-orchestration.v1'
PLAN='toolchain.regression-orchestration-plan.v1'
RESULT='toolchain.regression-orchestration-result.v1'
REVIEW='toolchain.regression-orchestration-review.v1'
from skill_regression_modes import (git_state,validate_execution_policy,current_cycle,output_path,
    execution_diagnostics,review,finish_run)

ADMISSION_SUPPLEMENT_OPTION='JIMUYUN_REGRESSION_ADMISSION_SUPPLEMENT'
COMPOSITION_START_OPTION='JIMUYUN_REGRESSION_COMPOSITION_START'

# ADR-0041: a maintainer-authorized allowance for precisely one VDD attempt.
_VDD_SUPPLEMENT_APPROVAL={
    'request':'Sentinel_b41182a8d2548191819571b80ce985be',
    'approval':'Sentinel_8132bcd33e508191b67cebab8bb0e3ac',
    'parent_cycle':'fourth-fresh-shared-20261119-01',
    'parent_git':'449ae88f50e4af76f69a26893f118172d5c430f2',
    'parent_obligation':'obligation-288b92e7e4333d559124cd0e5a8fff529641dc5a107c4c688e7762aff342bc58',
    'parent_bank':'cycle-7ee8d841f2cf18edd570d38d132fb7449f4d14c95ffd1b2d70b4bc69bdf6700e',
    'parent_attempt_sha256':'7e0f702fb9e3f2a6602e9585a52e46834afab78666bf1140dda733c11e1c4547',
    'sibling_obligation':'obligation-854e19941e78645a0a0a934fb4340f348d9f04a5147312417c3ca2a6f80bf61c',
    'sibling_bank':'cycle-84201e6d4f0b9f00e6bf82f235478c52bbed249fc6f79aa4f1aa1eb40ee5c0f3',
    'sibling_attempt_sha256':'e43d00c65879cf5991db9c153b242358bce9f66a6905d07515e0083dbcd98dda',
    'maximum_additional_seconds':1200,
    'prior_spent_milliseconds':989562,
    'retention_sha256':'d73b39d62fc25d71c853491fcd9bf3f59225450e487dc4e3a7957169bb409882',
}

DECISIONS=('reusable','needs-review','needs-current-validation','insufficient-information','not-reusable')


def decision(obligation,action,*,candidate=None,history=(),audit=None,source_count=0,reference_checks=()):
    """Applicability, original provenance and adoption constraints are distinct."""
    contract=obligation['input_contract'];reasons=list(action['reasons']);audit=audit or {}
    if audit and (set(audit)!={'status','reason'} or audit['status'] not in DECISIONS[1:4]
            or not isinstance(audit['reason'],str) or not audit['reason'].strip()):
        raise ValueError('regression-reuse-review-declaration')
    resource_issues=[x for x in history if x['status']=='blocked']
    if action['action']=='reuse':status='reusable'
    elif candidate is not None:status='needs-review'
    elif contract.get('schema')=='toolchain.regression-input-unavailable.v1':status='insufficient-information'
    elif obligation.get('execution_context'):status='not-reusable'
    elif audit:status=audit['status'];reasons.append(audit['reason'])
    elif not contract.get('complete'):status='needs-review'
    elif not source_count:status='insufficient-information';reasons.append('no-registered-original-evidence')
    elif any('missing' in x or 'unavailable' in x for x in reasons):status='insufficient-information'
    elif any('changed' in x for x in reasons):status='needs-current-validation'
    else:status='not-reusable'
    if status=='reusable':
        reasons=['authenticated-original-inputs-and-coverage-compatible','required-original-resource-checks-satisfied']
    elif candidate is not None and resource_issues:
        reasons=[reason for item in resource_issues for reason in item['reasons']]
    if not reasons and status!='reusable':reasons.append('current-applicability-not-established')
    return {'status':status,'reasons':sorted(set(reasons)),
        'inputs':{'status':'complete' if contract.get('complete') else 'incomplete',
            'reasons':contract.get('reasons',[]),'sealed_file_count':len(contract.get('files',{})),
            'case_count':len(contract.get('cases',{}))},
        'evidence':{'status':'compatible-authenticated-original' if candidate else 'not-established',
            'selected_original':candidate.get('attempt') if candidate else None,
            'comparison':candidate.get('applicability') if candidate else None,
            'registered_reference_count':source_count,'reference_checks':list(reference_checks)},
        'history':{'status':'blocked' if resource_issues else 'settled-discovery-owner-retained' if
            any(x['status']=='settled-discovery-owner-retained' for x in history) else 'independent-owners-retained' if
            any(x['status']=='independent-owner-retained' for x in history) else 'clear' if history else 'not-evaluated',
            'sources':list(history)},
        'adoption_permitted':action['action']=='reuse','authorizes':[]}


def registered_cycles(api,root):
    # The existing cycle manifests are the registry; never scan arbitrary runs.
    folder=api.path(root,'logs/skill-regression-cycles',exists=False)
    return [current_cycle(api,root,p.parent.name) for p in sorted(folder.glob('*/manifest.json'))] if folder.exists() else []


def verify_related_frozen_bank(api,root,row):
    """Authenticate a settled bank without declaring its whole session terminal."""
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _read,_bank_path,_scope_overlaps,validate_session
    _read(api,root,row['session'])
    session=evidence.read_session(api,root,row['session']['path'])
    if session.get('schema')!=evidence.SESSION:
        validate_session(api,root,row['session']['path'],historical=True,check_budgets=True)
        return []
    events=session.get('events')
    if (not isinstance(events,list) or any(not isinstance(event,list) or len(event)!=2
            or not isinstance(event[0],str) or type(event[1]) is not int for event in events)):
        api.fail('regression-related-original-event-shape')
    proofs=[];records={};unexecuted=[]
    for key in evidence.representatives(session):
        unit=session['units'][key]
        if not _scope_overlaps(unit['target'],row['selector']):continue
        bank=evidence.budget_keys(api,session['candidate'],[unit['target']],api.platform_key())[unit['target']]
        if bank!=row['bank_key']:continue
        if not unit['attempts']:
            if unit.get('state')!='pending' or any(event[0]==key for event in events):
                api.fail('regression-related-original-unit-unsettled')
            unexecuted.append(key);continue
        reference={**row['session'],'schema':evidence.LEGACY_SUCCESS_REFERENCE,
            'unit':key,'attempt':len(unit['attempts'])-1,'selector':unit['target']}
        original=evidence.verify_legacy_success(api,root,reference)
        end=original['artifacts']['budget-end.json']
        records.update({(key,index):record for index,record in enumerate(unit['attempts'])})
        proofs.append({'bank_key':bank,'session':row['session'],'session_status':session.get('status'),
            'original':reference,'budget_end':end,'status':'authenticated-settled-related-unit'})
    if not proofs:api.fail('regression-related-original-unit-proof-unavailable')
    # A legacy selector bank may retain multiple non-equivalent consumer
    # executions. Fold their authenticated receipts in the original event order.
    folded=session['base_budgets'].get(row['bank_key'])
    if (not isinstance(folded,dict) or set(folded)!={'spent','failures'} or folded['failures']!=0
            or type(folded['spent']) not in (int,float) or not 0<=folded['spent']<1800):
        api.fail('regression-related-original-base-budget-changed')
    seen=set();keys={key for key,_ in records};final_end=None
    for event in events:
        if event[0] not in keys:continue
        identity=tuple(event)
        if identity not in records or identity in seen:api.fail('regression-related-original-event-coverage')
        record=records[identity]
        begin=_read(api,root,record['artifacts']['budget-start.json'])
        final_end=record['artifacts']['budget-end.json'];end=_read(api,root,final_end)
        if begin['prior']!=folded:api.fail('regression-related-original-budget-chain-changed')
        seen.add(identity);folded=end
    if seen!=set(records):api.fail('regression-related-original-event-coverage')
    if api.read_json(_bank_path(api,root,row['bank_key']))!=folded:
        api.fail('regression-related-original-budget-changed-or-unsettled')
    for proof in proofs:
        proof['reconciled_bank_end']=final_end
        proof['unexecuted_related_units']=unexecuted
    return proofs


class _CatalogViewChanged(RuntimeError):
    """The preflight must retry with ordinary live catalog validation."""


class _CatalogView(NamedTuple):
    raw: bytes
    policy: dict
    selectors: dict
    components: tuple


class _PreflightCatalogs:
    """One validated policy per root, with optional current facts for the sealed parent.

    The parent reader verifies shared source bytes, namespaces and package contents
    again before returning. Other readers use the existing policy-only path.
    """

    def __init__(self, api, *, current_scopes=None):
        self.api = api
        self.views = {}
        self.current_scopes = current_scopes
        self.proven_files = {}
        self.namespaces = {}
        self.python_distributions = {}

    def _get(self, root):
        import skill_baseline_evidence as evidence

        api = self.api
        location = api._cleanup_io_path(api.path(root, api.POLICY), force=True)
        view = self.views.get(root)
        with location.open('rb') as stream:
            size = len(view.raw) if view is not None else api.JSON_RECORD_BYTES
            raw = stream.read(size + 1)
        if view is None:
            if len(raw) > api.JSON_RECORD_BYTES:
                api.fail('oversized-record')
            checked = set()
            policy = api._validate_policy(root, json.loads(raw.decode('utf-8')), checked_paths=checked)
            rows = evidence.catalog_rows(api, root, list(policy['skills']), policy_=policy)
            selectors = {row['target_id']: row['selector'] for row in rows}
            # A policy path check depends on existence and containment, not on
            # test-file contents. Check all components, including directories.
            components = set()
            for relative in checked:
                path = root / relative
                while path != root and path not in components:
                    components.add(path)
                    path = path.parent
            physical = tuple(api._cleanup_io_path(path, force=True) for path in components)
            view = self.views[root] = _CatalogView(raw, policy, selectors, physical)
        elif raw != view.raw:
            raise _CatalogViewChanged()
        try:
            for path in view.components:
                metadata = os.lstat(path)
                if (stat.S_ISLNK(metadata.st_mode) or
                        getattr(metadata, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                    raise _CatalogViewChanged()
        except OSError as error:
            raise _CatalogViewChanged() from error
        return view

    def policy(self, root):
        return self._get(root).policy

    def selectors(self, root):
        return self._get(root).selectors

    def namespace(self, api, root, specification, missing):
        import skill_baseline_evidence as evidence
        relative = specification.get('path') if isinstance(specification, dict) else specification
        if not isinstance(relative,str) or relative in missing:
            return evidence.resolution_namespace(api,root,specification,missing)
        key = (root, api.wire(specification))
        if key not in self.namespaces:
            self.namespaces[key] = evidence.resolution_namespace(api,root,specification,missing)
        return self.namespaces[key]

    def distributions(self, api, requested, controlled, applicability):
        import skill_baseline_evidence as evidence
        key = tuple(sorted(set(requested))), controlled, applicability
        if key not in self.python_distributions:
            self.python_distributions[key] = evidence.current_distributions(api,*key)
        return self.python_distributions[key]

    def check_artifact(self, source, ref):
        key = (source, ref['path'])
        if self.proven_files.get(key) != ref['sha256']:
            _verify_retained_file(self.api, source, ref)
            self.record_artifact(source, ref)

    def record_artifact(self, source, ref):
        if self.proven_files.setdefault((source, ref['path']), ref['sha256']) != ref['sha256']:
            raise _CatalogViewChanged()

    def verify(self):
        import skill_baseline_evidence as evidence
        for key,value in self.python_distributions.items():
            if evidence.current_distributions(self.api,*key) != value:
                raise _CatalogViewChanged()
        for (root,_), value in self.namespaces.items():
            if evidence.resolution_namespace(self.api,root,value['declaration'],()) != value:
                raise _CatalogViewChanged()
        for (source,path), digest in self.proven_files.items():
            _verify_retained_file(self.api,source,{'path':path,'sha256':digest})
        for root in self.views:
            self._get(root)


def _compact33_disposition(api, root, obligation, scope):
    """Read the exact original owner's three released acquisitions; it grants no coverage."""
    from skill_baseline_continuation import _read, _reference
    writer = Path("C:/Windows/Temp/s2compact-settlement").resolve()
    if git_state(api, writer, require_clean=True)["head"] != "064260599b0e202225a58f1f801774817e07dc61":
        api.fail("regression-compact33-settlement-writer-changed")
    process = subprocess.run([sys.executable,"-X","utf8","-B",
            str(writer/"scripts/skill_regression_compact33_settlement.py"),"read"],
            cwd=writer, capture_output=True, timeout=90, check=False)
    if process.returncode:
        api.fail("regression-compact33-settlement-unverified")
    packet = json.loads(process.stdout)
    release = _read(api,root,packet["release"])
    settled = _read(api,root,packet["settlement"])
    if (release["settlement"] != packet["settlement"] or release["attempt_id"] != settled["attempt_id"]
            or release["original_acquisitions"] != settled["lease_references"]
            or settled["lease_references"].get(scope.stem) != _reference(api,root,scope)
            or obligation["obligation_id"] not in settled["obligations"]
            or settled["selector"] != obligation["selector"] or release["result_state"] != "unknown"
            or release["old_budget_remaining"] != 0 or settled["authorizes"] != []):
        api.fail("regression-compact33-settlement-binding")
    return settled


def guard_reuse_history(api,root,obligation,*,executing_cycle=False,independent_owner=False,
                        verify_retained_scope=False,verify_quarantined_scope=False,compact33=False,unused004=False,settled_compact=False,
                        settled_supplement_parent=None, settled_distinct_supplement_sibling=None, owner_catalogs=None,
                        published_original=False):
    """All related original owners remain authoritative across source cycles."""
    from skill_baseline_continuation import _related_v3_banks,known_banks,_scope_lease_key
    from skill_baseline_scheduler import LEASES
    selector=obligation['selector'];tid=obligation['target_id'];retained=[];scoped=[];closed_scope=False
    quarantine=None
    stopped=None
    unused=None
    closed=None
    scope=api.path(root,'logs/workflow-unit-budgets/skill-baseline/.leases/'+_scope_lease_key(api,selector)+'.json',exists=False)
    if scope.exists() and api.read_json(scope) not in LEASES.get():
        if published_original:
            from skill_regression_s2_stopped_scope import released_publication_scope
            stopped = released_publication_scope(api, root, obligation, scope)
        if compact33:
            stopped=_compact33_disposition(api,root,obligation,scope)
        if unused004:
            from skill_regression_s2_stopped_scope import disposition
            unused=disposition(api,root,obligation,scope)
        if settled_compact:
            from skill_regression_s2_stopped_scope import settled_scope
            closed=settled_scope(api,root,obligation,scope)
        if not stopped and not unused and not closed and verify_quarantined_scope:
            from skill_baseline_recovery import quarantined_discovery_scope
            quarantine=quarantined_discovery_scope(api,root,selector,tid,scope)
        if stopped:
            retained.append({'path':stopped['prior_bank']['path'],'reason':'verified-interrupted-original-owner-settlement'})
        elif closed:
            retained.append(closed)
            closed_scope=True
        elif unused:
            retained.append({'path':unused['scope']['path'],'reason':'stopped-owner-unstarted-scope-verified'})
        elif quarantine:
            retained.append(quarantine)
        elif not independent_owner:api.fail('regression-related-scope-owner-held')
        else:retained.append({'path':scope.relative_to(root).as_posix(),'reason':'independent-unselected-owner-lease-retained'})
    scopes=owner_catalogs.current_scopes if owner_catalogs is not None else None
    cycles=[None,*(scopes.registered(root, registered_cycles) if scopes is not None else registered_cycles(api,root))]
    import skill_baseline_evidence as evidence
    if owner_catalogs is None:
        known_selectors={r['target_id']:r['selector']
            for r in evidence.catalog_rows(api,root,list(api.registered_skills(root)))}
    else:
        known_selectors=owner_catalogs.selectors(root)
    for cycle in cycles:
        # This exact retained cycle's overlapping lineage and all of its related
        # banks have already been checked by the live quarantine verifier.
        if quarantine and cycle==quarantine['cycle']:continue
        query_options = {'current_scopes':scopes} if scopes is not None else {}
        rows=_related_v3_banks(api,root,selector,tid,cycle=cycle,include_target=True,allow_owned=True,known_selectors=known_selectors,**query_options)
        for row in rows:
            if row.get('applicable_failure') and (executing_cycle is False or cycle!=executing_cycle):
                # A scoped supplement can identify a sealed parent and a
                # settled, independently owned sibling. Other failures block.
                parent = {'root': str(root), 'cycle': cycle, 'target_id': row['target_id'],
                          'bank_key': row['bank_key'], 'lineage': row['lineage']}
                from skill_regression_s2_frozen_dispatch import _STOPPED_SLOT
                if parent not in (settled_supplement_parent, settled_distinct_supplement_sibling, _STOPPED_SLOT.get()):
                    api.fail('regression-related-history-failure-needs-original-owner')
            from skill_baseline_continuation import _bank_path
            bank=_bank_path(api,root,row['bank_key'])
            if (stopped and cycle==stopped['cycle'] and not row.get('applicable_failure')
                    and row['lineage']==stopped['lineage'] and row['target_id']==tid
                    and row['bank_key'] in stopped['lease_references']
                    and bank.relative_to(root).as_posix()==stopped['prior_bank']['path']
                    and api.digest(bank.read_bytes())==stopped['prior_bank']['sha256']):
                continue
            if (unused and cycle==unused['cycle'] and row['lineage']==unused['lineage'] and row['target_id']==tid
                    and row.get('owner_held') and not row.get('applicable_failure')
                    and row['bank_key'] in ('lineage-'+tid,unused['bank_key'])
                    and not _bank_path(api,root,unused['bank_key']).exists()):
                continue
            if bank.exists() and 'active_attempt' in api.read_json(bank):api.fail('regression-related-history-unsettled')
            if (closed and cycle==closed['cycle'] and tid==row['target_id']
                    and row['lineage']==closed['lineage'] and row['bank_key']==closed['bank_key']
                    and not row.get('applicable_failure') and api.read_json(bank)==closed['end']):
                continue
            if row.get('owner_held'):
                if independent_owner:
                    retained.append({'bank_key':row['bank_key'],'reason':'independent-unselected-owner-lease-retained'})
                elif verify_retained_scope and cycle and bank.exists() and not row.get('applicable_failure'):
                    from skill_baseline_recovery import settled_discovery_lineage
                    lease=bank.parent/'.leases'/('lineage-'+cycle['id']+'-'+row['target_id']+'.json')
                    retained.append(settled_discovery_lineage(api,root,selector,cycle,row,lease))
                    closed_scope=True
                else:api.fail('regression-related-history-owner-held')
    bank_options = {'known_selectors': known_selectors} if owner_catalogs is not None else {}
    for row in known_banks(api,root,selector,tid,**bank_options):
        if row.get('read_only_failure') or row.get('applicable_failure') or (row.get('owner_held') and not independent_owner):
            api.fail('regression-related-original-failure-or-owner')
        if row.get('owner_held') and independent_owner:
            retained.append({'bank_key':row['bank_key'],'reason':'independent-unselected-owner-lease-retained'})
        # Frozen owner links predate v3 status flags. Read their actual bank and
        # lease instead of treating missing convenience fields as settlement.
        from skill_baseline_continuation import _bank_path
        bank=_bank_path(api,root,row['bank_key'])
        if not bank.exists():api.fail('regression-related-original-bank-unavailable')
        value=api.read_json(bank)
        lease=bank.parent/'.leases'/(row['bank_key']+'.json')
        if lease.exists() and api.read_json(lease) not in LEASES.get():
            if not independent_owner:api.fail('regression-related-original-owner-held')
            retained.append({'path':lease.relative_to(root).as_posix(),'reason':'independent-unselected-owner-lease-retained'})
        if 'active_attempt' in value:api.fail('regression-related-original-unsettled')
        if value.get('failures') and not row.get('resolved_by_original_owner'):
            api.fail('regression-related-original-failure-needs-original-owner')
        if row.get('session'):
            if independent_owner or closed_scope:scoped.extend(verify_related_frozen_bank(api,root,row))
            else:
                from skill_baseline_continuation import validate_session
                validate_session(api,root,row['session']['path'],historical=True,check_budgets=True)
    return {'retained_independent_owners':retained,'settled_related_frozen_units':scoped}


def guard_related_root(api,target_root,producer,obligation,*,selected_source=None,executing_cycle=False,
                       admission_supplement=None,owner_catalogs=None,published_independent=False):
    """A discovery root does not own another isolated proof's process lease.

    A revalidated quarantine may only isolate one cleanup-only lineage from a
    distinct discovery root when the destination already has applicable proof.
    """
    contract=obligation['input_contract'];declaration=contract.get('declaration',{})
    isolation=obligation.get('isolation',{})
    reviewed=bool(declaration.get('applicability'))
    disjoint=False
    if selected_source is not None:
        discovery=Path(producer).resolve()
        disjoint=all(not discovery.is_relative_to(owner) and not owner.is_relative_to(discovery)
            for owner in (Path(target_root).resolve(),Path(selected_source).resolve()))
        reviewed=reviewed or (disjoint and isolation.get('historical_owner_scope')=='independent-workspace')
    self_contained=(selected_source is not None and Path(producer) not in {Path(target_root),Path(selected_source)}
        and contract.get('complete')
        and declaration.get('services')==[] and declaration.get('dynamic_inputs')==[]
        and not obligation.get('resource_keys') and not obligation.get('execution_context')
        and isolation.get('state_completeness')=='complete')
    independent=self_contained and reviewed
    scope_check=self_contained and disjoint and not independent
    guards={'independent_owner':True} if independent else {'verify_retained_scope':True} if scope_check else {}
    if (Path(target_root).resolve()==Path('C:/Windows/Temp/jmy-c446-catalog-once-01').resolve()
            and Path(producer).resolve()==Path('C:/Windows/Temp/jmy-s2-compact33-01').resolve()
            and obligation['selector']=='scripts/tests/test_i07_native_bridge_review_loop3.py'
            and obligation['target_id']=='target-53081d01ad60f2f66e6cd55731f7e0ae3925459c80e6c44784d088309f4aa00d'):
        guards['compact33'] = True
    from skill_regression_s2_stopped_scope import (DESTINATION, OWNER, OID, COMPACT, UNSTARTED, SETTLED,
        VALIDATOR_OID, CONTINUATION, CONTINUATION_ROOT)
    if (published_independent and Path(target_root).resolve() == DESTINATION and Path(producer).resolve() == OWNER
            and selected_source == FRESH_VDD_PRODUCER.resolve() and obligation['obligation_id'] == FRESH_VDD_OID):
        guards['published_original'] = True
    if (Path(target_root).resolve()==DESTINATION and Path(producer).resolve()==OWNER
            and obligation['obligation_id'] in {OID,VALIDATOR_OID}):
        guards['unused004']=True
    if (Path(target_root).resolve()==DESTINATION and Path(producer).resolve()==COMPACT
            and UNSTARTED.get(obligation['selector'])==obligation['obligation_id']):
        guards['unused004']=True
    closed_root = CONTINUATION_ROOT if obligation['selector']==CONTINUATION else COMPACT
    if (Path(target_root).resolve()==DESTINATION and Path(producer).resolve()==closed_root
            and obligation['obligation_id'] in SETTLED.get(obligation['selector'], ())):
        guards['settled_compact']=True
    if owner_catalogs is not None:
        guards['owner_catalogs'] = owner_catalogs
    if self_contained and disjoint and Path(selected_source).resolve()==Path(target_root).resolve():
        guards['verify_quarantined_scope']=True
    if admission_supplement is None:
        from skill_baseline_scheduler import ADMISSION_SUPPLEMENT
        admission_supplement=ADMISSION_SUPPLEMENT.get()
    if admission_supplement:
        parent=admission_supplement['parent']
        if parent['root']==str(producer) and parent['identity']['obligation_id']==obligation['obligation_id']:
            guards['settled_supplement_parent']=_supplement_owner_scope(parent)
            sibling=admission_supplement.get('settled_distinct_sibling')
            if sibling is not None:
                guards['settled_distinct_supplement_sibling']=_supplement_owner_scope(sibling)
    return guard_reuse_history(api,producer,obligation,executing_cycle=executing_cycle,**guards)


def _source_references(api,root,locations,cycle,target_ids,*,target_selectors=None):
    from skill_baseline_continuation import regression_status,_lineage,_lineage_path
    import skill_baseline_evidence as evidence
    references={};sources=[];problems={}
    def add(tid,reference):
        if tid in target_ids and isinstance(reference,dict):
            references.setdefault(tid,{})[api.digest(api.wire(reference))]=reference
    for location in sorted(set(locations or [])):
        source=regression_status(api,root,location)
        if source.get('state')!='terminal' or source.get('terminal_reason') in {'unknown','blocked'}:
            api.fail('regression-evidence-source-not-terminal')
        sources.append({'path':api.path(root,location).relative_to(root).as_posix(),'run_id':source['run_id']})
        for oid,item in source.get('claims',{}).items():
            add(source.get('plan',{}).get('obligations',{}).get(oid,{}).get('target_id'),item.get('attempt'))
    # Exact registered target indexes discover old runs and all known cycles.
    for context in [None,*registered_cycles(api,root)]:
        for tid in sorted(target_ids):
            try:
                lineage=_lineage(api,root,tid,context)
                for item in reversed(lineage['attempts']):add(tid,item['reference'])
                if lineage['attempts']:sources.append({'path':_lineage_path(api,root,tid,context).relative_to(root).as_posix(),
                    'target_id':tid,'kind':'registered-target-lineage'})
            except (ValueError,OSError,KeyError,TypeError) as error:problems[tid]=str(error)
    # The requesting catalog identifies the target. A historical producer may
    # now register a narrower catalog without erasing its original histories.
    known=(target_selectors if target_selectors is not None else
        {row['target_id']:row['selector'] for row in evidence.catalog_rows(api,root,list(api.registered_skills(root)))})
    selected={tid:known[tid] for tid in sorted(target_ids) if tid in known}
    for tid in set(target_ids)-set(selected):problems[tid]='historical-target-metadata-missing'
    try:
        legacy=evidence.legacy_successes_many(api,root,list(selected.values()))
    except (ValueError,OSError,KeyError,TypeError):
        # Preserve per-target error attribution if one original is damaged.
        for tid,selector in selected.items():
            try:
                for reference in evidence.legacy_successes(api,root,selector):add(tid,reference)
            except (ValueError,OSError,KeyError,TypeError) as error:problems[tid]=str(error)
    else:
        for tid,selector in selected.items():
            for reference in legacy[selector]:add(tid,reference)
    return {tid:[rows[key] for key in sorted(rows)] for tid,rows in references.items()},sources,problems


def _evidence_root_path(api,root,location):
    source=Path(location)
    if not source.is_absolute():source=Path(root)/source
    for entry in (source,*source.parents):
        physical=api._cleanup_io_path(entry,force=True)
        if physical.is_symlink() or getattr(physical,'is_junction',lambda:False)():
            api.fail('regression-evidence-root-reparse')
    return source.resolve()


class _HitDiscoveryView:
    """ADR-0041: clean discovery checkout facts for one receipt publication only."""

    def __init__(self):
        self.clean = {}

    def read(self, api, source):
        if source not in self.clean:
            state = git_state(api, source)
            if not state['clean']:
                return state
            self.clean[source] = state
        return self.clean[source]

    def current(self, api, root):
        return all(_evidence_root_path(api, root, str(source)) == source
                   and git_state(api, source) == state for source, state in self.clean.items())


def readonly_evidence_roots(api,root,locations,*,discovery_view=None):
    """Explicit original repositories; source dirt never grants target authority."""
    roots={}
    for location in locations or ():
        source=_evidence_root_path(api,root,location)
        state=git_state(api,source) if discovery_view is None else discovery_view.read(api,source)
        if source!=root:roots[str(source)]=(source,state)
    return [roots[name] for name in sorted(roots)]


EXTERNAL_REFERENCE='toolchain.regression-external-attempt-reference.v1'


def original_reference(api,root,reference,*,checked_roots=None):
    """Resolve provenance, never relocate or rewrite an original native proof."""
    if reference.get('schema')!=EXTERNAL_REFERENCE:return Path(root),reference
    if (set(reference)!={'schema','source_root','reference'}
            or not isinstance(reference['source_root'],str)
            or not Path(reference['source_root']).is_absolute()
            or not isinstance(reference['reference'],dict)
            or reference['reference'].get('schema')==EXTERNAL_REFERENCE):
        api.fail('regression-external-reference-shape')
    source=reference['source_root']
    if checked_roots is not None and source in checked_roots:
        producer=_evidence_root_path(api,root,source)
        if producer!=checked_roots[source]:api.fail('regression-external-reference-root')
    else:
        sources=readonly_evidence_roots(api,Path(root),[source])
        producer=sources[0][0] if sources else Path(root).resolve()
    if str(producer)!=source:api.fail('regression-external-reference-root')
    return producer,reference['reference']


def external_claim(api,root,coverage,obligation,reference,*,live,checked_original=None):
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import verify_lineage_claim
    if coverage.get('execution_policy',{}).get('mode')!='reuse':
        api.fail('regression-external-reference-reuse-only')
    producer,original=(checked_original if checked_original is not None else original_reference(api,root,reference))
    current=obligation['input_contract']
    if live:
        group=next(g for g in coverage['physical_groups'].values() if obligation['obligation_id'] in g['members'])
        current=evidence.input_contract(api,root,group['row'])
    if not current['complete']:api.fail('regression-external-reference-incomplete-inputs')
    guard_reuse_history(api,root,obligation)
    guard_reuse_history(api,producer,obligation)
    item=evidence.claim(api,producer,coverage,{**obligation,'input_contract':current},original,live=False,target_root=root)
    verify_lineage_claim(api,producer,obligation,item)
    return {**item,'attempt':reference,'references':[reference],'historical_evidence_root':str(producer)}


def applicable(api,root,coverage,obligation,references,*,source_root=None):
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import verify_lineage_claim
    producer=Path(source_root or root)
    external=producer!=root
    # A frozen-current observation in another root cannot establish unknown
    # target dependencies. Complete sealed contracts are compared verbatim.
    if external and not obligation['input_contract']['complete']:
        return None,list(obligation['input_contract']['reasons'] or ['historical-input-contract-incomplete'])
    rejected=[]
    for reference in references:
        try:
            selected=({'schema':EXTERNAL_REFERENCE,'source_root':str(producer),'reference':reference}
                if external else reference)
            # Planning authenticates the original projection and lineage once.
            # The plan's existing all-root pass checks live history for every
            # obligation afterward, including sources not selected. Live run
            # and review keep the external-claim checks unchanged.
            item=evidence.claim(api,producer,coverage,obligation,reference,live=not external,target_root=root)
            if item['evidence_state']!='passed':
                rejected.extend(item['reasons']);continue
            verify_lineage_claim(api,producer,obligation,item)
            if external:item={**item,'attempt':selected,'references':[selected],'historical_evidence_root':str(producer)}
            return item,sorted(set(rejected))
        except (ValueError,OSError,KeyError,TypeError) as error:rejected.append(str(error))
    return None,sorted(set(rejected))


def _current_receipt_location(api, producer, reference, head, sightings):
    """Screen existing run sidecars without opening every native attempt."""
    if set(reference) != {'path', 'sha256'} or not isinstance(reference['path'], str):
        return None
    relative = Path(reference['path']).parent.parent
    key = producer, relative
    if key not in sightings:
        sightings[key] = None
        try:
            run = (relative/'run.json').as_posix()
            result = api.read_json(api.path(producer, (relative.parent/'orchestration-result.json').as_posix()))
            if (isinstance(result, dict) and isinstance(result.get('git'), dict)
                    and result.get('schema') == RESULT and result.get('run') == run
                    and result.get('native_state') == 'terminal'
                    and result.get('native_terminal_reason') not in {'unknown', 'blocked'}
                    and result['git'].get('root') == str(producer)
                    and result['git'].get('clean') is True and result['git'].get('head') == head):
                origin = api.read_json(api.path(producer, (relative/'run-origin.json').as_posix()))
                if isinstance(origin, dict):
                    sightings[key] = run, origin, head
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return sightings[key]


def _current_native_receipt(api, producer, reference, location, oid, runs):
    """Prove that an applicable claim came from this genuine current run."""
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _read, regression_status

    run, origin, head = location
    key = producer, run
    if key not in runs:
        state = regression_status(api, producer, run)
        result = _verify_supplement_run_result(api, producer, api.path(producer, run), state)
        coverage = state['plan']
        coverage_id = api.digest(api.wire({k: v for k, v in coverage.items() if k != 'coverage_request_id'}))
        if (origin.get('schema') != 'toolchain.skill-regression-run-origin.v1'
                or state['state'] != 'terminal' or state['run_id'] != origin['run_id']
                or state['candidate_ref']['candidate_sha256'] != origin['candidate_sha256']
                or coverage['coverage_request_id'] != coverage_id or origin['coverage_request_id'] != coverage_id
                or result['git']['head'] != head):
            api.fail('regression-current-priority-run-binding')
        runs[key] = state
    state = runs[key]
    item = state['claims'].get(oid, {})
    if (item.get('origin') != 'fresh' or item.get('evidence_state') != 'passed'
            or item.get('attempt') != reference):
        return False
    native = evidence.verify_attempt(api, producer, reference)
    binding = native['binding']
    if (native['schema'] != evidence.ATTEMPT or binding['producer_root'] != str(producer)
            or native['origin_candidate'] != state['candidate_ref']
            or binding['run_id'] != origin['run_id']
            or binding['coverage_request_id'] != origin['coverage_request_id']):
        return False
    actual = evidence.claim(api, producer, state['plan'], state['plan']['obligations'][oid],
                            reference, current_run=origin, live=False)
    exit_ = _read(api, producer, native['artifacts']['exit.json'])
    return (actual == item and exit_.get('exit_code') == 0 and exit_.get('cleanup') == 'confirmed'
            and exit_.get('reader_complete') is True and exit_.get('timeout') is None)


def _covers_prior_receipt(current, prior):
    # An authenticated passing projection has exactly these three passed
    # phases for each selected node, including every parameter instance.
    nodes = set(current['nodes'])
    if not nodes or current['phase_count'] != 3 * len(nodes):
        return False
    if prior is None:
        return True
    earlier = set(prior['nodes'])
    return bool(earlier) and prior['phase_count'] == 3 * len(earlier) and earlier <= nodes


def _prospective_entry(operation):
    from functools import wraps
    @wraps(operation)
    def invoke(api, root, names, selectors=None, *args, prospective_parent=None, **options):
        if prospective_parent is None:
            return operation(api, root, names, selectors, *args, **options)
        import skill_baseline_evidence as evidence
        from skill_baseline_continuation import _reference
        if (names != ['quick-dev'] or selectors != [evidence.BUDGET_REPLAY_SELECTOR] or options.get('mode') != 'reuse'
                or options.get('workers') != 1 or options.get('batch') is not False
                or not options.get('cycle') or any(options.get(k) for k in (
                    'resume_from','resume_obligations','admission_gaps_only','new_cycle','retry_review'))):
            api.fail('regression-prospective-scope-mismatch')
        root = Path(root).resolve()
        if operation.__name__ == 'run':
            # The isolated reader may inspect another checkout, but it cannot
            # assume that checkout's OS-authenticated native runner identity.
            api._test_runner_preflight(root)
        reference = _reference(api, root, api.path(root, prospective_parent))
        state = read_receipt_successor(api, root, reference['path'])
        checkout = git_state(api, root, require_clean=True)
        record = _successor_record(api, root, reference['path'])
        parent, _ = _sealed_composition_parent(api, root, record['parent'], checkout)
        if evidence.read_candidate(api,root,state['candidate_ref']) != api.candidate(root,state['plan']['consumers']):
            api.fail('regression-composition-candidate-drift')
        if options['cycle'] != parent['verification_cycle']['id']:
            api.fail('regression-prospective-cycle-mismatch')
        binding = evidence.budget_replay_binding(api, reference, record['parent'], state, checkout['head'])
        group = next(g for g in state['plan']['physical_groups'].values() if evidence.BUDGET_REPLAY_OBLIGATION in g['members'])
        row = evidence.budget_replay_row(api, group['row'], binding)
        collected = sorted(_collect_impact_nodes(api, root, evidence.BUDGET_REPLAY_SELECTOR, row['environment_profile']))
        covered = {n for c in state['claims'].values() for n in c['nodes']}
        if group['members'] != [evidence.BUDGET_REPLAY_OBLIGATION] or collected != evidence.BUDGET_REPLAY_NODES or covered.intersection(collected):
            api.fail('regression-prospective-node-scope')
        token = PROSPECTIVE_INPUT.set(binding)
        try:
            return operation(api, root, names, selectors, *args, **options)
        finally:
            PROSPECTIVE_INPUT.reset(token)
    return invoke


@candidate_identity_cache()
@_prospective_entry
def _retained_plan_references(api, paths, checkout, roots):
    """Use prior plans as expectations only. Native applicability and owners are checked live."""
    required = {}
    for path in paths:
        with Path(path).open('rb') as stream:
            raw = stream.read(64*1024*1024+1)
        if len(raw) > 64*1024*1024:
            api.fail('regression-orchestration-plan-oversized')
        prior = json.loads(raw)
        if prior.get('git',{}).get('head')!=checkout['head']:
            api.fail('regression-composition-retained-candidate-mismatch')
        if (prior.get('schema') != PLAN or prior.get('mode') != 'reuse' or prior.get('git') != checkout
                or prior.get('plan_id') != api.digest(api.wire({k:v for k,v in prior.items() if k!='plan_id'}))
                or any(Path(row['root']).resolve() not in roots for row in prior.get('evidence_roots', []))):
            api.fail('regression-composition-retained-plan-binding')
        for oid, claim in prior['reusable_claims'].items():
            reference = claim['attempt']
            if prior['actions'][oid]['action'] != 'reuse' or required.setdefault(oid,reference) != reference:
                api.fail('regression-composition-retained-plan-conflict:'+oid)
    return required


def plan(api,root,names,selectors=None,*,mode='reuse',workers=3,batch=True,source_runs=(),cycle=None,evidence_roots=(),first_scope=None):
    import skill_baseline_evidence as evidence
    checkout=git_state(api,root,require_clean=True)
    root=Path(root).resolve();names=sorted(names)
    if mode!='reuse':api.fail('regression-reuse-mode-required')
    preview=os.environ.pop(COMPOSITION_START_OPTION,None)
    if preview is not None:
        request=json.loads(preview)
        if first_scope is not None or set(request)!={'obligations','retained_plans'}:
            api.fail('regression-composition-start-options')
        first_scope=request
    expected={}
    dispatch_selectors=selectors
    if first_scope is not None:
        if (workers!=1 or batch or cycle or source_runs or not first_scope['retained_plans']
                or not selectors or len(selectors)!=1):
            api.fail('regression-composition-start-options')
        expected=_retained_plan_references(api,first_scope['retained_plans'],checkout,{Path(p).resolve() for p in evidence_roots})
        selectors=None  # The native coverage contract contains the entire registered catalogue.
    external=readonly_evidence_roots(api,root,evidence_roots)
    selected_cycle=current_cycle(api,root,cycle) if cycle else None
    policy={'schema':POLICY,'mode':mode,'consumer_order':names}
    coverage=evidence.plan(api,root,names,selectors,workers=workers,batch=batch,execution_policy=policy,verification_cycle=selected_cycle,
        reuse_evidence_roots=[producer for producer,_ in external])
    evaluated=coverage['obligations']
    if first_scope is not None:
        wanted=first_scope['obligations']
        if not expected.keys()<=evaluated.keys() or not set(wanted)<=evaluated.keys():
            api.fail('regression-composition-retained-plan-scope')
        groups=_composition_selection(api,coverage,wanted,expected.keys())
        if len(groups)!=1:
            api.fail('regression-composition-start-selection-not-dispatchable')
        # Discover other catalogue duties that could overlap this selection too.
        target=coverage['physical_groups'][groups[0]]['selector']
        if dispatch_selectors!=[target]:
            api.fail('regression-composition-start-target-mismatch')
        evaluated={oid:o for oid,o in evaluated.items() if oid in expected or _selector_overlaps(o['selector'],target)}
    target_ids={o['target_id'] for o in evaluated.values()}
    references={};sources=[];problems={}
    contexts=[(root,None),*external]
    for producer,state in contexts:
        selected_ids=(target_ids if producer==root else
            {o['target_id'] for o in evaluated.values() if o['input_contract']['complete']})
        if not selected_ids:continue
        found,registered,errors=_source_references(api,producer,
            source_runs if producer==root else (),selected_cycle if producer==root else None,selected_ids,
            target_selectors={o['target_id']:o['selector'] for o in coverage['obligations'].values()})
        for tid,rows in found.items():
            references.setdefault(tid,[]).extend((producer,ref) for ref in rows)
        sources.extend(({**row,'evidence_root':str(producer)} if producer!=root else row) for row in registered)
        for tid,error in errors.items():
            problems.setdefault(tid,[]).append((str(producer)+': ' if producer!=root else '')+error)
    actions={};accepted={};decisions={}
    sightings={};verified_runs={};candidate_sha=None
    rows={group['selector']:group['row'] for group in coverage['physical_groups'].values()}
    for oid,obligation in sorted(coverage['obligations'].items()):
        if oid not in evaluated:
            actions[oid]={'action':'deferred','reasons':['outside-scoped-start'],'authorizes':[]}
            decisions[oid]=decision(obligation,actions[oid])
            continue
        item=None;compatible_candidate=None;reasons=[];checks=[];blocked_source_histories={}
        historical=[];current=[]
        for producer,reference in references.get(obligation['target_id'],[]):
            location=_current_receipt_location(api,producer,reference,checkout['head'],sightings)
            if location is not None:
                if candidate_sha is None:
                    candidate_sha=api.digest(api.wire(api.candidate(root,names)))
                if location[1].get('candidate_sha256')==candidate_sha:
                    current.append((producer,reference,location))
                    continue
            historical.append((producer,reference))

        def consider(producer,reference):
            nonlocal compatible_candidate
            if producer in blocked_source_histories:
                checks.append({'evidence_root':str(producer),'reference':reference,
                    'status':'not-evaluated-source-history-blocked','reasons':[],
                    'source_history':blocked_source_histories[producer]})
                return None
            candidate,rejected=applicable(api,root,coverage,obligation,[reference],source_root=producer)
            checks.append({'evidence_root':str(producer),'reference':reference,
                'status':'compatible-authenticated-original' if candidate is not None else 'not-applicable',
                'reasons':rejected})
            reasons.extend(rejected)
            if candidate is not None:
                compatible_candidate=candidate
                try:
                    # A compatible but held source must not shadow a later
                    # authenticated source with settled original ownership.
                    guard_reuse_history(api,producer,obligation,
                        executing_cycle=(selected_cycle or False) if producer==root else False)
                except (ValueError,OSError,KeyError,TypeError) as error:
                    checks[-1]['source_history']={'status':'blocked','reasons':[str(error)]}
                    blocked_source_histories[producer]=checks[-1]['source_history']
                    return None
                checks[-1]['source_history']={'status':'clear','reasons':[]}
            return candidate

        for producer,reference in historical:
            item=consider(producer,reference)
            if item is not None:
                break
        ordinary_fallback=None
        for producer,reference,location in current:
            candidate=consider(producer,reference)
            if candidate is None:
                continue
            try:
                exact=_current_native_receipt(api,producer,reference,location,oid,verified_runs)
            except (OSError,ValueError,KeyError,TypeError):
                exact=False
            if not exact:
                # Preserve ordinary applicability, including existing valid
                # equivalent-consumer evidence, without awarding priority.
                checks[-1]['current_priority']='original-run-proof-mismatch'
                ordinary_fallback=ordinary_fallback or candidate
                continue
            if not _covers_prior_receipt(candidate,item):
                checks[-1]['current_priority']='insufficient-node-or-phase-coverage'
                continue
            checks[-1]['current_priority']='selected'
            item=candidate
            break
        item=item or ordinary_fallback
        if evidence_roots and item is None and not obligation['input_contract']['complete']:
            # This read-only plan cannot authorize execution or reuse. Do not
            # authenticate foreign histories for a claim that cannot be used.
            actions[oid]={'action':'unavailable' if evidence.inputs_unavailable(api,obligation['input_contract'])
                else 'blocked' if obligation['execution_context'] else 'execute',
                'reasons':sorted(set(obligation['input_contract']['reasons'])|
                    {'historical-proof-not-evaluated-incomplete-inputs'}),'authorizes':[]}
            decisions[oid]=decision(obligation,actions[oid],
                audit=rows[obligation['selector']].get('reuse_review'))
            continue
        compatible_candidate=item or compatible_candidate;history=[]
        action='reuse' if item else 'execute'
        if evidence.inputs_unavailable(api,obligation['input_contract']):action='unavailable';item=None
        if obligation['execution_context']:action='blocked';item=None
        if obligation['target_id'] in problems:
            action='blocked';item=None;reasons.extend(problems[obligation['target_id']])
        # Every selected original registry remains authoritative for related
        # failures, reservations and owners, including sources not selected.
        for producer,state in contexts:
            selected_for_evidence=(compatible_candidate is not None and str(producer)==
                compatible_candidate.get('historical_evidence_root',str(root)))
            try:
                guarded=guard_related_root(api,root,producer,obligation,
                    selected_source=(compatible_candidate.get('historical_evidence_root',str(root)) if compatible_candidate else None),
                    executing_cycle=(selected_cycle or False) if producer==root else False)
                retained=guarded['retained_independent_owners'] if guarded else []
                owner_state='settled-discovery-owner-retained' if any(
                    row['reason']=='stopped-closed-discovery-scope-retained' for row in retained) else (
                    'independent-owner-retained' if retained else 'clear')
                history.append({'evidence_root':str(producer),'selected_for_evidence':selected_for_evidence,
                    'status':owner_state,'reasons':[],'retained_independent_owners':retained,
                    'settled_related_frozen_units':guarded.get('settled_related_frozen_units',[]) if guarded else []})
            except (ValueError,OSError,KeyError,TypeError) as error:
                action='blocked';item=None;reasons.append((str(producer)+': ' if producer!=root else '')+str(error))
                history.append({'evidence_root':str(producer),'selected_for_evidence':selected_for_evidence,
                    'status':'blocked','reasons':[str(error)]})
        if evidence_roots and not obligation['input_contract']['complete']:
            reasons.extend(obligation['input_contract']['reasons'] or ['historical-input-contract-incomplete'])
        if item is not None:accepted[oid]=item
        actions[oid]={'action':action,'reasons':sorted(set(reasons)),'authorizes':[]}
        decisions[oid]=decision(obligation,actions[oid],candidate=compatible_candidate,history=history,
            audit=rows[obligation['selector']].get('reuse_review'),
            source_count=len(references.get(obligation['target_id'],[])),reference_checks=checks)
    for oid,reference in expected.items():
        if accepted.get(oid,{}).get('attempt')!=reference:
            api.fail('regression-composition-retained-proof-changed:'+oid)
    # Greedy maximum same-round sharing, followed by stable generic IDs.
    remaining=set(names);produced=set();order=[]
    while remaining:
        scores={}
        for name in remaining:
            score=0
            for gid,g in coverage['physical_groups'].items():
                needed={coverage['obligations'][oid]['consumer'] for oid in g['members']
                    if actions[oid]['action']=='execute'}
                if gid not in produced and name in needed:score+=max(0,len(needed)-1)
            scores[name]=score
        selected=min(remaining,key=lambda name:(-scores[name],name));order.append(selected);remaining.remove(selected)
        produced.update(gid for gid,g in coverage['physical_groups'].items()
            if any(coverage['obligations'][oid]['consumer']==selected for oid in g['members']))
    if policy['consumer_order']!=order:
        policy={**policy,'consumer_order':order}
        coverage=evidence.plan(api,root,names,selectors,workers=workers,batch=batch,execution_policy=policy,verification_cycle=selected_cycle,
            reuse_evidence_roots=[producer for producer,_ in external])
    final_checkout=git_state(api,root)
    if candidate_sha is not None and final_checkout!=checkout:
        api.fail('regression-current-priority-checkout-changed')
    result={'schema':PLAN,'mode':mode,'git':final_checkout,'coverage':coverage,'verification_cycle':selected_cycle,
        'sources':sources,'actions':actions,'decisions':decisions,'reusable_claims':accepted,
        'stages':[{'consumer':name,'batch_ids':[b['batch_id'] for b in coverage['batches']
            if b['consumer_stage']==name]} for name in order],
        'decision_mode':'deterministic','review_mode':'llm',
        'status':'blocked' if any(x['action']=='blocked' for x in actions.values()) else coverage['status'],'authorizes':[]}
    if evidence_roots:
        summary={name:{'total':0,'reusable':0,'not_reusable':0,'pending':0} for name in names}
        for oid,obligation in coverage['obligations'].items():
            action=actions[oid]['action'];counts=summary[obligation['consumer']];counts['total']+=1
            category=('reusable' if action=='reuse' else 'pending' if
                action in {'blocked','unavailable','deferred'} or not obligation['input_contract']['complete'] else 'not_reusable')
            counts[category]+=1
        result.update(read_only=True,evidence_roots=[state for _,state in external],reuse_summary=summary)
    result['decision_summary']={name:{status:sum(o['consumer']==name and decisions[oid]['status']==status
        for oid,o in coverage['obligations'].items()) for status in DECISIONS} for name in names}
    result['applicability_summary']={name:{'total':sum(o['consumer']==name for o in coverage['obligations'].values()),
        'compatible_original':sum(o['consumer']==name and decisions[oid]['evidence']['status']=='compatible-authenticated-original'
            for oid,o in coverage['obligations'].items()),
        'adoptable':sum(o['consumer']==name and decisions[oid]['adoption_permitted']
            for oid,o in coverage['obligations'].items())} for name in names}
    if first_scope is not None:
        result['first_dispatch_obligations']=sorted(first_scope['obligations'])
    result['plan_id']=api.digest(api.wire(result))
    return result


COMPOSITION_GENERATIONS='logs/skill-regression-continuations'


def _composition_attempts(api,root,state,location,*,read_attempt=None):
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _bank_path,_owned_terminal_facts,_read
    directory=api.path(root,location).parent
    facts=_owned_terminal_facts(api,root,directory)
    requests={p.parent.name for p in directory.glob('*/request.json')}
    if (facts['state']!='cleanup-confirmed' or {k:state['process_owner'].get(k) for k in facts}!=facts
            or facts['processes_started']!=facts['raw_requests'] or len(requests)!=len(state['attempts'])):
        api.fail('regression-composition-parent-cleanup-unverified')
    selected=set()
    for ref in state['attempts']:
        path=api.path(root,ref['path'])
        if path.parent.parent!=directory or path.name!='attempt.json' or path.parent.name not in requests:
            api.fail('regression-composition-attempt-inventory')
        requests.remove(path.parent.name)
        native=(read_attempt or evidence.verify_attempt)(api,root,ref)
        binding=native['binding']
        if (binding['run_id']!=state['run_id']
                or binding['coverage_request_id']!=state['plan']['coverage_request_id']
                or binding['candidate_sha256']!=state['candidate_ref']['candidate_sha256']
                or binding.get('verification_cycle')!=state['verification_cycle']):
            api.fail('regression-composition-attempt-identity')
        selected.update(native['groups'])
        for key in set(native['budget_keys'].values()):
            if set(api.read_json(_bank_path(api,root,key)))!={'spent','failures'}:
                api.fail('regression-composition-attempt-unsettled')
        exit_=_read(api,root,native['artifacts']['exit.json'])
        if exit_.get('cleanup')!='confirmed' or exit_.get('reader_complete') is not True:
            api.fail('regression-composition-parent-cleanup-unverified')
    return selected


def _composition_directory(api,root,run,number):
    from skill_baseline_continuation import MAX_ATTEMPTS
    identifier=run['run_id']
    maximum=MAX_ATTEMPTS*len(run['plan']['obligations'])
    if not re.fullmatch(r'[a-f0-9]{48}',identifier) or type(number) is not int or not 1<=number<=maximum:
        api.fail('regression-composition-generation-identity')
    return api.path(root,f'{COMPOSITION_GENERATIONS}/{identifier}/{number:03}',exists=False)


def verify_composition_generation(api,root,location,state,*,read_attempt=None):
    from skill_baseline_continuation import _read,_reference,_run_read
    expected=None
    current=0
    while True:
        info=state.get('composition_continuation')
        if not location.startswith(COMPOSITION_GENERATIONS+'/'):
            if expected not in (None,0) or info is not None or any(c.get('origin')=='fresh' and
                c.get('attempt',{}).get('path','').startswith(COMPOSITION_GENERATIONS+'/')
                for c in state['claims'].values()):
                api.fail('regression-composition-provenance-required')
            return current
        if not isinstance(info,dict):api.fail('regression-composition-provenance-required')
        mark=_read(api,root,info)
        number=mark['generation']
        if expected is None:current=number
        elif number!=expected:api.fail('regression-composition-parent-generation')
        target=_composition_directory(api,root,state,number)
        native=target/'native'
        if (info['path']!=(target/'continuation.json').relative_to(root).as_posix()
                or api.path(root,location)!=native/'run.json'
                or mark['schema']!='toolchain.regression-composition-continuation.v1'
                or mark['run']!=location or mark['run_id']!=state['run_id']
                or mark['coverage_request_id']!=state['plan']['coverage_request_id']
                or mark['candidate_ref']!=state['candidate_ref'] or mark['cycle']!=state['verification_cycle']
                or mark['authorizes']!=[]):
            api.fail('regression-composition-generation-binding')
        prior=_run_read(api,root,reference=mark['parent'])
        parent_location=mark['parent']['path']
        prior_dir=api.path(root,parent_location).parent
        if ((number==1 and parent_location.startswith(COMPOSITION_GENERATIONS+'/'))
                or (number>1 and prior_dir!=target.parent/f'{number-1:03}'/'native')
                or prior['state']!='terminal' or prior['terminal_reason'] not in {'partial','pause'}
                or any(prior[k]!=state[k] for k in ('run_id','plan','candidate_ref','predecessor','verification_cycle'))
                or (prior_dir/'run-origin.json').read_bytes()!=(native/'run-origin.json').read_bytes()
                or mark['parent_result']!=_reference(api,root,prior_dir.parent/'orchestration-result.json')
                or mark['origin_sha256']!=api.digest((native/'run-origin.json').read_bytes())):
            api.fail('regression-composition-parent-binding')
        groups=state['plan']['physical_groups']
        selected=set(mark['groups'])
        if not selected or not selected<=groups.keys() or len(selected)!=len(mark['groups']):
            api.fail('regression-composition-continuation-scope')
        scope={oid for gid in selected for oid in groups[gid]['members']}
        if (any(state['claims'].get(k)!=v for k,v in prior['claims'].items() if k not in scope)
                or any(k not in scope and k not in prior['claims'] for k in state['claims'])
                or any(prior['claims'].get(k,{}).get('evidence_state')=='passed' for k in scope)
                or not _composition_attempts(api,root,state,location,read_attempt=read_attempt)<=selected):
            api.fail('regression-composition-continuation-delta')
        expected=number-1
        location,state=parent_location,prior


def _selector_overlaps(left, right):
    from skill_baseline_continuation import _scope_overlaps
    return _scope_overlaps(left,right) or left.startswith(right+'[') or right.startswith(left+'[')


def _gap_scope(selector):
    module,sep,node=selector.partition('::')
    return os.path.normcase(module).replace(chr(92),'/')+sep+node


_REVIEWED_FIXTURE_IMPORTS = {
    # ADR-0041: the 19 scheduler nodes only launch generated fixture suites.
    "scripts/tests/test_skill_baseline_scheduler.py": [
        "4c019d7e81c99b7df2aa32542717a401b85e21c18fcce97b68e1a99684aebd4c",
        ["scripts/tests/test_skill_baseline.py", "scripts/toolchain/knowledge_query/tests/test_planning_query.py"]
    ],
    "scripts/tests/test_skill_baseline_continuation.py": [
        "ab658e022104bd27bd2b4e5812f0e25f287d27a7172d10c3f8fd3fd0cd51cf7e",
        [
            "scripts/tests/test_skill_baseline.py",
            "scripts/toolchain/knowledge_query/tests/test_planning_query.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_validate_skill_contract.py": [
        "b11fb4305fbc1e4e52c6732026aa5ca67244834fb1dceddab4dbd8193608aa07",
        []
    ],
    ".agents/skills/quick-dev-tdd-adapter/tools/tests/test_light_consumer_admission.py": [
        "b100889955259f51d3bc5546c2df15c1e5d16485d15398a50d35f62431203a84",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_light_admission.py",
            ".agents/skills/vdd-execution-plan/scripts/tests/test_light_delivery_boundaries.py",
            ".agents/skills/vdd-execution-plan/scripts/tests/test_light_dependency_revision.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_baseline_result_output.py": [
        "43f098df979f3f3d61baa8a464501ef9e2581c8e692205ef612627538a46c45e",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_candidate_contract_repair.py",
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_selective_cache_repair.py",
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_test_path_input_repair.py"
        ]
    ],
    "scripts/tests/test_i07_native_bridge_review_loop1.py": [
        "aa22c3d75de31dafc7f688141b2c664fdd938e561882970912ca52cbd63c09b2",
        [
            "scripts/toolchain/knowledge_query/tests/test_planning_query.py"
        ]
    ],
    "scripts/tests/test_i07_native_bridge_review_loop2.py": [
        "3c9c6822b719ee4ece0732c777d0dfa3eff3895057720615be6f7e8e4c0d1731",
        [
            "scripts/toolchain/knowledge_query/tests/test_planning_query.py"
        ]
    ],
    "scripts/tests/test_i07_native_bridge_review_loop4.py": [
        "8119db4ead191f29906c6fc920ef105005dad9424319e7cb76c858165bc6fc92",
        [
            "scripts/tests/test_i07_native_bridge_review_loop3.py",
            "scripts/tests/test_skill_baseline.py",
            "scripts/tests/test_skill_baseline_continuation.py",
            "scripts/toolchain/knowledge_query/tests/test_planning_query.py"
        ]
    ],
    "scripts/tests/test_skill_baseline.py::test_actual_public_entries_reject_before_native_import_or_launch": [
        "63f34ed5cf8b5d9ac1eddc9db77fb4f2eddbece8545459914dca0f8cc18fdc8f",
        [
            "scripts/toolchain/knowledge_query/tests/test_planning_query.py"
        ]
    ],
    "scripts/tests/test_skill_baseline.py::test_arbitrary_environment_channel_cannot_bypass_entry": [
        "63bb2f6cb16e95318b53995b8aa8f57fadb3f633415f3d7cda0022d401ac690f",
        [
            "scripts/toolchain/knowledge_query/tests/test_planning_query.py"
        ]
    ],
    "scripts/tests/test_skill_identity.py": [
        "e459b66c0131c9e76e0568f04ba045a7cab53a64d073ee9ee9a37db15c988193",
        [
            "scripts/toolchain/knowledge_query/tests/test_planning_query.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_ch456_compiler_closure.py": [
        "7ee2e4a2e755f03293db890c5c8508b1a4def10bf75a227a507209fc58a9f97c",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_selective_cache_repair.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_light_admission.py": [
        "efdee205ecad2b76b24563fd6314a75a469e98efbc95c4dd504b25fe7ef9dfb0",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_light_delivery_boundaries.py",
            ".agents/skills/vdd-execution-plan/scripts/tests/test_light_dependency_revision.py",
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_selective_cache_repair.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_phase_source_scope.py": [
        "a74160fada8b8312c880b691ad3a238b1e8bda358577c2e414acd5447bc87d0c",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_ch456_v3_execution_contract.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_planned_test_declaration_handoff.py": [
        "7b130efdda9ecd5de2ad25c13ba94c345748d6d363cd4e5cb4efc2332b31ce67",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_selective_cache_repair.py",
            "scripts/quick_dev/tests/test_ch456_critical_mutation_thresholds.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_public_source_cache_resume.py": [
        "336ab8487a7d6b6073b0613f3b8def58a732b9d099021c05e34ee0fe9e78ad41",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_selective_cache_repair.py",
            "scripts/quick_dev/tests/test_ch456_critical_mutation_thresholds.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_public_v3_pause.py": [
        "34c4dcf9cffb4fd652951813711b5cce62b24cbc1d425a809def37cd8140f0a3",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_selective_cache_repair.py",
            "scripts/quick_dev/tests/test_ch456_critical_mutation_thresholds.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_static_primary_handoff.py": [
        "d37cd85d0e69e2a94e7bb45754830707cdcfbafb2caf1ba251bad64f8b341fad",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_selective_cache_repair.py",
            "scripts/quick_dev/tests/test_ch456_critical_mutation_thresholds.py"
        ]
    ],
    ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_candidate_contract_repair.py": [
        "c327a4bda95dcdc588cd0bc6c380e583d8712ee4d416efc91f3628c6b5dfb94b",
        [
            ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_selective_cache_repair.py"
        ]
    ]
}


def _reviewed_path_input_helpers(api, root, group):
    """ADR-0041: distinguish one frozen data helper from executable nested tests."""
    reviewed = _REVIEWED_FIXTURE_IMPORTS.get(group["selector"])
    if reviewed:
        expected, helpers = reviewed
        contract = group["input_contract"]
        if not contract["complete"] or api.digest(api.wire(contract)) != expected:
            return set()
        if any(api.digest(api.path(root,p).read_bytes())!=sha for p,sha in contract["target_files"].items()):
            return set()
        if group["selector"] == '.agents/skills/vdd-execution-plan/scripts/tests/test_validate_skill_contract.py':
            # The pinned test imports only its validator. That validator opens
            # the other files as package data and never loads their Python code.
            return set(contract["target_files"])-{group["selector"]}
        return set(helpers)
    selector = ".agents/skills/vdd-execution-plan/scripts/tests/test_v3_test_path_input_repair.py"
    if group["selector"] == "scripts/tests/test_i07_native_bridge_review_loop3.py":
        # The planning-query module is imported locally by unrelated fixture
        # helpers. Loop 3 runs only generated targets in its private fixture roots.
        contract = group["input_contract"]
        if api.digest(api.wire(contract)) != "9ae641b937b79e7321d9706eee1fcbf3d41651408e51f6f4df385cbed70ca05e":
            return set()
        if any(api.digest(api.path(root,p).read_bytes()) != sha for p,sha in contract["target_files"].items()):
            return set()
        return {"scripts/toolchain/knowledge_query/tests/test_planning_query.py"}
    if group["selector"] != selector:
        return set()
    contract = group["input_contract"]
    # This exact native contract includes the eight collected cases, their full
    # input closure, the controlled interpreter, pytest configuration and recipe.
    # In this revision the target and _public_cli_fixture's module import only
    # contract() from the protected suite. It returns a literal data structure.
    # The only child runs compile_plan.py in a private fixture excluding tests,
    # and exits on the source-index error before semantic worker invocation.
    if api.digest(api.wire(contract)) != "134607ed631b329bbe0093f5950d2254c68f45bff3dc878a9436bcf51f5284ff":
        return set()
    files = contract["target_files"]
    try:
        for path, expected in files.items():
            if api.digest(api.path(root, path).read_bytes()) != expected:
                return set()
    except (ValueError, OSError):
        return set()
    return {selector.rsplit("/", 1)[0] + "/test_v3_selective_cache_repair.py"}


def _admission_gap_selection(api,root,names,run,retained,*,preview=False):
    """ADR-0041: select only disjoint native groups from verified coverage."""
    import skill_baseline_evidence as evidence
    from skill_regression_modes import inspect

    plan_=run['plan']
    obligations=plan_['obligations']
    approved={}
    approved_selectors={}
    for oid,item in retained.items():
        selected_scope=obligations[oid]['selector']
        approved_selectors.setdefault(_gap_scope(selected_scope).split('::',1)[0],set()).add(selected_scope)
        for node in item.get('nodes') or [selected_scope]:
            approved.setdefault(_gap_scope(node).split('::',1)[0],set()).add(node)
    registered={_gap_scope(o['selector']).split('::',1)[0] for o in obligations.values() if o['required']}
    groups=plan_['physical_groups']
    dispatch_order=list(dict.fromkeys(gid for batch in plan_['batches'] for gid in batch['groups']))
    selected={}
    blocked={}
    def hold(gid,reason,overlap=()):
        group=groups[gid]
        blocked[gid]={'selector':group['selector'],'obligations':sorted(set(group['members'])-retained.keys()),
                      'reason':reason,'overlap':sorted(overlap)}

    for gid in [*dispatch_order,*sorted(groups.keys()-set(dispatch_order))]:
        group=groups[gid]
        members=set(group['members'])
        pending={oid for oid in members-retained.keys() if obligations[oid]['required']}
        if not pending:continue
        selector=group['selector']
        scope=_gap_scope(selector)
        module=scope.split('::',1)[0]
        matches={node for node in approved.get(module,()) if _selector_overlaps(scope,_gap_scope(node))}
        if matches or members&retained.keys():
            hold(gid,'regression-admission-gap-approved-instances-overlap',matches)
            continue
        prior_scopes={previous for previous in approved_selectors.get(module,())
                      if _selector_overlaps(scope,_gap_scope(previous))}
        if prior_scopes:
            hold(gid,'regression-admission-gap-retained-selection-overlap',prior_scopes)
            continue
        if pending!=members or any(obligations[oid]['execution_context'] for oid in members):
            hold(gid,'regression-admission-gap-unsupported-native-scope')
            continue
        contract=group['input_contract']
        if evidence.inputs_unavailable(api,contract):
            hold(gid,'regression-admission-gap-input-unavailable')
            continue
        # The collector proves the selected nodes. A complete existing contract
        # also bounds nested test inputs; an opaque group cannot prove it would
        # avoid executing accepted cases indirectly.
        closure={_gap_scope(path) for path in (contract.get('target_files') or {})}
        if not contract['complete'] or module not in closure:
            hold(gid,'regression-admission-gap-execution-scope-unproven')
            continue
        nested=(closure&registered)-{module}
        if any(approved.get(path) for path in nested):
            nested -= _reviewed_path_input_helpers(api, root, group)
        nested_approved={node for path in nested for node in approved.get(path,())}
        if nested_approved:
            hold(gid,'regression-admission-gap-possible-nested-approved-instances',nested_approved)
            continue
        if gid not in dispatch_order:
            hold(gid,'regression-admission-gap-no-native-batch')
            continue
        selected[gid]=(selector,nested)

    # Report launch blockers by native group before composing the next subset.
    # The ordinary owner rechecks the remaining live groups before dispatch.
    if selected and not preview:
        launch=inspect(api,root,names,sorted({selector for selector,_ in selected.values()}))
        for gid,(selector,_) in tuple(selected.items()):
            issues=[issue for issue in launch['issues'] if issue['selector'] in (None,selector)]
            if not issues:continue
            hold(gid,'regression-admission-gap-launch-preflight')
            blocked[gid]['issues']=issues
            del selected[gid]

    scheduled=[]
    for gid,(selector,nested) in (() if preview else selected.items()):
        scope=_gap_scope(selector)
        module=scope.split('::',1)[0]
        conflicts={other for other,other_nested in scheduled if
                   _selector_overlaps(scope,_gap_scope(other)) or module in other_nested
                   or _gap_scope(other).split('::',1)[0] in nested or nested&other_nested}
        if conflicts:
            hold(gid,'regression-admission-gap-overlaps-pending-native-group',conflicts)
        else:
            scheduled.append((selector,nested))
    chosen=[gid for gid in selected if gid not in blocked]
    wanted=[oid for gid in chosen for oid in groups[gid]['members']]
    return wanted,{'schema':'toolchain.regression-admission-gaps.v1','run_id':run['run_id'],
        'coverage_request_id':plan_['coverage_request_id'],'retained_obligations':len(retained),
        'selected_groups':chosen,'blocked_groups':blocked,'authorizes':[]}


def _admission_gap_preview(api,root,checkout,names,run,retained):
    """ADR-0041: affirmatively blocked scheduling only, without recognizing evidence."""
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _scope_lease_key
    from skill_baseline_scheduler import LEASE, LEASES

    plan_=run['plan']
    if plan_.get('admission_supplement'):
        return None
    _,report=_admission_gap_selection(api,root,names,run,retained,preview=True)
    groups=plan_['physical_groups']
    stable_reasons={
        'regression-admission-gap-approved-instances-overlap',
        'regression-admission-gap-retained-selection-overlap',
        'regression-admission-gap-possible-nested-approved-instances',
        'regression-admission-gap-unsupported-native-scope',
        'regression-admission-gap-no-native-batch',
    }
    for gid,blocked in report['blocked_groups'].items():
        reason=blocked['reason']
        if reason in stable_reasons:continue
        if reason!='regression-admission-gap-execution-scope-unproven':return None
        row=groups[gid]['row']
        if (row.get('dependency_contract',{}).get('status')=='complete'
                and row.get('environment_profile',{}).get('status')=='complete'):
            return None

    def scope_owner(producer,selector):
        budget_key=_scope_lease_key(api,selector)
        path=api.path(producer,'logs/workflow-unit-budgets/skill-baseline/.leases/'+budget_key+'.json',
                      exists=False)
        if not path.exists():return None
        lease=api.read_json(path)
        if (not isinstance(lease,dict) or lease.get('schema')!=LEASE or lease in LEASES.get()
                or lease.get('owner_root')!=str(producer) or lease.get('budget_key')!=budget_key
                or type(lease.get('pid')) is not int or lease['pid']<=0
                or not isinstance(lease.get('acquisition_id'),str) or not lease['acquisition_id']):
            raise ValueError('Uncertain scheduling lease')
        if not isinstance(lease.get('output'),str) or not lease['output']:raise ValueError('Missing lease output')
        output=api.path(producer,lease['output'])
        if not output.is_relative_to(producer/'logs'):raise ValueError('Invalid lease output')
        origin=api.read_json(api.path(producer,(output/'run-origin.json').relative_to(producer).as_posix()))
        if (not isinstance(origin,dict) or origin.get('schema')!='toolchain.skill-regression-run-origin.v1'
                or not isinstance(origin.get('run_id'),str) or not origin['run_id']):
            raise ValueError('Uncertain lease owner')
        return lease,origin,path

    held={}
    try:
        pending=report['selected_groups']
        if pending:
            roots=[root,*(path for path,_ in readonly_evidence_roots(api,root,plan_.get('reuse_evidence_roots',[])))]
            for gid in pending:
                selector=groups[gid]['selector']
                for producer in roots:
                    snapshot=scope_owner(producer,selector)
                    if snapshot is not None:
                        held[gid]=(producer,snapshot)
                        break
                if gid not in held:return None
            for gid in pending:
                group=groups[gid]
                if evidence.input_contract(api,root,group['row'])!=group['input_contract']:return None
        if not (held or report['blocked_groups']) or git_state(api,root,require_clean=True)!=checkout:
            return None
        for gid,(producer,snapshot) in held.items():
            group=groups[gid]
            selector=group['selector']
            if _evidence_root_path(api,root,str(producer))!=producer or scope_owner(producer,selector)!=snapshot:
                return None
            lease,origin,path=snapshot
            report['blocked_groups'][gid]={'selector':selector,'obligations':sorted(group['members']),
                'reason':'regression-related-scope-owner-held','overlap':[],
                'owner':{'root':str(producer),'lease':path.relative_to(producer).as_posix(),
                         'run_id':origin['run_id'],'pid':lease['pid']}}
    except (OSError,ValueError,TypeError,KeyError):
        return None
    report.update(selected_groups=[],saved_pass_obligations=len(retained),retained_obligations=0,
                  retained_validation_performed=False,newly_accepted_obligations=0,scheduling_preview=True)
    return report


def _admission_gap_resource_block(api,job,claims):
    """A recorded resource collision before native dispatch has no test receipt."""
    return (bool(claims) and not api._cleanup_io_path(job['directory']/'request.json',force=True).exists()
        and all(item.get('origin')=='none' and item.get('evidence_state')=='incomplete'
                and item.get('reasons')==['resource-lease-held'] and item.get('resource_keys')
                and not item.get('attempt') for item in claims))


def _composition_selection(api,plan_,wanted,retained,*,fresh_retained=(),cycle=None):
    from skill_baseline_continuation import _cycle_bank_key
    selected=set(wanted)
    obligations=plan_['obligations']
    physical_groups=plan_['physical_groups']
    groups={gid:g for gid,g in physical_groups.items() if selected.intersection(g['members'])}
    targets=[g['selector'] for g in groups.values()]
    def conflicts_with_retained(group,oid):
        target=group['selector']
        other=obligations[oid]
        if not _selector_overlaps(target,other['selector']):
            return False
        # Only one exact pending group may follow a verified pass in this run.
        # Proper module/node or parameter overlaps retain the original barrier.
        if (target!=other['selector'] or len(groups)!=1 or len(group['members'])!=1
                or oid not in fresh_retained or not other['required'] or other['execution_context']
                or plan_['consumers']!=['quick-dev','vdd']
                or not cycle or cycle.get('budget_unit')!='obligation-group.v1'):
            return True
        current=obligations[group['members'][0]]
        sibling=next((g for g in physical_groups.values() if oid in g['members']),None)
        return (sibling is None or sibling['members']!=[oid] or sibling['group_id']==group['group_id']
                or sibling['selector']!=target or current['target_id']!=other['target_id']
                or {current['consumer'],other['consumer']}!={'quick-dev','vdd'}
                or _cycle_bank_key(api,cycle,target,sibling)==_cycle_bank_key(api,cycle,target,group))
    if (not selected or len(selected)!=len(wanted) or selected!={oid for g in groups.values() for oid in g['members']}
            or selected&retained or any(not obligations[k]['required'] or obligations[k]['execution_context'] for k in selected)
            or any(_selector_overlaps(a,b) for i,a in enumerate(targets) for b in targets[i+1:])
            or any(conflicts_with_retained(group,k) for group in groups.values() for k in retained)):
        api.fail('regression-composition-continuation-scope')
    return sorted(groups)


RETENTION_LEDGER='toolchain.regression-retained-preflight.v1'


def _retention_binding(api,root,state,origin):
    return {'root':str(root),'run_id':state['run_id'],
            'coverage_request_id':state['plan']['coverage_request_id'],
            'candidate':state['candidate_ref'],'origin_sha256':api.digest(api.wire(origin))}


def retention_ledger(api,root,state,origin,diagnostics,source_facts):
    """Index the owner's authenticated native receipts in the existing result."""
    verified={api.digest(api.wire(row['attempt'])) for row in diagnostics
              if row.get('authentication')=='verified' and row.get('exit_code')==0
              and row.get('cleanup')=='confirmed'}
    entries={}
    for oid,claim in state['claims'].items():
        reference=claim.get('attempt')
        if not reference or claim['evidence_state']!='passed':continue
        original=reference.get('reference',reference)
        if set(original)!={'path','sha256'} or api.digest(api.wire(reference)) not in verified:continue
        entries[oid]={'claim_sha256':api.digest(api.wire(claim)),'reference':reference}
    return {'schema':RETENTION_LEDGER,'binding':_retention_binding(api,root,state,origin),
            'source_facts':source_facts,'entries':entries}


def _retained_preflight_inputs(api,root,run,origin,result):
    import skill_baseline_evidence as evidence
    ledger=result.get('retention_ledger',{})
    entries={}
    if (isinstance(ledger,dict) and ledger.get('schema')==RETENTION_LEDGER
            and ledger.get('binding')==_retention_binding(api,root,run,origin)
            and isinstance(ledger.get('entries'),dict)):
        entries=ledger['entries']
    authenticated={api.digest(api.wire(diag['attempt'])) for diag in result.get('execution_diagnostics',[])
                   if diag.get('authentication')=='verified' and diag.get('exit_code')==0
                   and diag.get('cleanup')=='confirmed'}
    entries={oid:entry for oid,entry in entries.items() if oid in run['claims']
             and run['claims'][oid].get('evidence_state')=='passed' and entry=={'claim_sha256':api.digest(api.wire(run['claims'][oid])),'reference':run['claims'][oid].get('attempt')}
             and api.digest(api.wire(run['claims'][oid].get('attempt'))) in authenticated}
    source_facts=ledger.get('source_facts',{}) if entries else {}
    if not isinstance(source_facts,dict):source_facts={}
    originals=set()
    for entry in entries.values():
        ref=entry['reference']
        source=ref.get('source_root',str(root))
        native=ref.get('reference',ref)
        if set(native)=={'path','sha256'}:
            originals.add((source,native['path'],native['sha256']))
    def read_parent_attempt(api,producer,ref,*,files=None):
        if (str(producer),ref.get('path'),ref.get('sha256')) in originals and set(ref)=={'path','sha256'}:
            value=_retained_native(api,producer,ref,files=files)
            if value is not None:return value
        return evidence.verify_attempt(api,producer,ref)
    return entries,source_facts,read_parent_attempt


def _verify_retained_file(api,source,ref):
    path=api.path(source,ref['path'])
    if not path.is_relative_to(source/'logs'):
        api.fail('regression-retained-original-outside-logs')
    with api._cleanup_io_path(path,force=True).open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=ref['sha256']:
            api.fail('regression-retained-original-changed:'+ref['path'])


def _retained_native(api,source,original,*,files=None,read_original=None):
    import skill_baseline_evidence as evidence
    # The terminal owner already authenticated this exact native attempt. Recheck
    # the bytes that its verifier consumed before reusing its immutable verdict.
    # Bridge, stability and supplemental formats can depend on additional files.
    from skill_baseline_continuation import _read
    native=(read_original or _read)(api,source,original)
    if not evidence.retainable_native(native):
        return None
    receipt_files=[*native['artifacts'].values(),native['origin_candidate']]
    cycle=native['binding'].get('verification_cycle')
    if cycle:receipt_files.append(cycle['manifest'])
    for ref in receipt_files:
        if files is None:
            _verify_retained_file(api,source,ref)
        else:
            files.check_artifact(source,ref)
    if files is not None:
        # _read just authenticated the exact bytes of this attempt itself.
        files.record_artifact(source,original)
    return native


def _retained_claim_current(api,root,plan_,obligation,item,source,original,*,owner_catalogs=None,transaction=None):
    """Recheck changeable inputs and ownership of an already accepted claim."""
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import verify_lineage_claim
    if set(original)!={'path','sha256'}:return False
    files = owner_catalogs if owner_catalogs is not None and owner_catalogs.current_scopes is not None else None
    native=(transaction.native(original) if transaction is not None else _retained_native(api,source,original,files=files))
    if native is None:return False
    group=next(g for g in plan_['physical_groups'].values() if obligation['obligation_id'] in g['members'])
    input_readers = {'namespace_reader':files.namespace,'distribution_reader':files.distributions} if files is not None else {}
    current=(transaction.contract(group['row']) if transaction is not None else
             evidence.input_contract(api,root,group['row'],policy_reader=owner_catalogs.policy if owner_catalogs else None,
                                    **input_readers))
    if api.digest(api.wire(current))!=item['input_contract_sha256']:return False
    if source!=root:
        if not current['complete']:return False
        guard_reuse_history(api,source,obligation,owner_catalogs=owner_catalogs)
        # The strict comparator can normalize the producer's effective startup
        # environment. Recheck that live input when the saved verdict used it.
        if (current['profile'].get('execution_mode')==evidence.CONTROLLED_PYTEST
                and not current['declaration'].get('applicability')):
            old_group=next((g for g in native['groups'].values()
                            if g['row']['target_id']==obligation['target_id']),None)
            if old_group is None:return False
            old=old_group['input_contract']
            if (old.get('environment')!=current['environment'] and
                    not evidence.controlled_root_environment_equal(api,source,root,old,current)):
                return False
    guard_reuse_history(api,root,obligation,owner_catalogs=owner_catalogs)
    verify_lineage_claim(api,source,obligation,{**item,'attempt':original},verified_attempt=(original,native))
    return True


def validate_composition_retained(api,root,plan_,claims,origin,*,coalesce_external_checks=False,
                                  ledger_entries=None,source_facts=None,scoped_parent_reader=None,discovery_view=None,transaction=None):
    options = dict(coalesce_external_checks=coalesce_external_checks,
                   ledger_entries=ledger_entries, source_facts=source_facts)
    started = perf_counter()
    if coalesce_external_checks and ledger_entries is not None:
        from skill_regression_current_scopes import AuthorityViewChanged, CurrentScopes
        from contextlib import nullcontext
        from functools import partial
        import skill_baseline_evidence as evidence
        scopes = CurrentScopes(api) if scoped_parent_reader is not None else None
        catalogs = _PreflightCatalogs(api, current_scopes=scopes)
        try:
            current_reader = (evidence.retained_attempt_reader(partial(scoped_parent_reader,files=catalogs))
                              if scoped_parent_reader is not None else nullcontext())
            with current_reader:
                result = _validate_retained(api,root,plan_,claims,origin,owner_catalogs=catalogs,
                                            discovery_view=discovery_view,transaction=transaction,**options)
            if scopes is not None:
                scopes.verify(registered_cycles)
            catalogs.verify()
            result['seconds'] = round(perf_counter()-started, 4)
            return result
        except (_CatalogViewChanged, AuthorityViewChanged):
            pass
    result = _validate_retained(api,root,plan_,claims,origin,owner_catalogs=None,**options)
    result['seconds'] = round(perf_counter()-started, 4)
    return result


def _validate_retained(api,root,plan_,claims,origin,*,coalesce_external_checks,
                       ledger_entries,source_facts,owner_catalogs,discovery_view=None,transaction=None):
    verified=[]; reused=[]
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import verify_lineage_claim
    from skill_baseline_scheduler import ADMISSION_SUPPLEMENT
    roots=readonly_evidence_roots(api,root,plan_.get('reuse_evidence_roots',[]),discovery_view=discovery_view)
    supplement=plan_.get('admission_supplement')
    coalesce=(coalesce_external_checks and plan_.get('execution_policy',{}).get('mode')=='reuse'
              and not supplement and ADMISSION_SUPPLEMENT.get() is None)
    if not coalesce:
        owner_catalogs = None
    states=dict(roots)
    checked={str(producer):producer for producer in states} if coalesce else {}
    used=set()
    for oid,item in sorted(claims.items()):
        obligation=plan_['obligations'][oid]
        reference=item['attempt']
        external=coalesce and reference.get('schema')==EXTERNAL_REFERENCE
        original=(original_reference(api,root,reference,checked_roots=checked) if external
                  else original_reference(api,root,reference))
        source=original[0]
        entry=(ledger_entries or {}).get(oid)
        cached=(coalesce and entry=={'claim_sha256':api.digest(api.wire(item)),'reference':reference}
                and (not external or str(source) in (source_facts or {})
                     and source_facts[str(source)]==states.get(source)))
        if external and source in states:used.add(source)
        for producer,_ in roots:
            # The selected external owner runs the same strict history check
            # inside external_claim. Unselected owners still check independently.
            if external and producer==source:continue
            guard_related_root(api,root,producer,obligation,selected_source=source,
                admission_supplement=supplement,owner_catalogs=owner_catalogs)
        if cached and _retained_claim_current(api,root,plan_,obligation,item,*original,owner_catalogs=owner_catalogs,
                                              transaction=transaction if source==root else None):
            reused.append(oid)
            continue
        verified.append(oid)
        if external:
            actual=external_claim(api,root,plan_,obligation,reference,live=True,checked_original=original)
        else:
            actual=evidence.claim(api,root,plan_,obligation,reference,current_run=origin,live=True)
        if actual!=item:api.fail('regression-composition-retained-proof-drift:'+oid)
        # external_claim already authenticates the same live original lineage.
        if not external:verify_lineage_claim(api,root,obligation,item)
    for source in sorted(used):
        path=_evidence_root_path(api,root,str(source))
        final_state=git_state(api,source)
        if path!=source or final_state!=states[source]:
            with evidence.retained_candidate_views(enabled=False):
                if ledger_entries is None:
                    return validate_composition_retained(api,root,plan_,claims,origin)
                affected={oid:item for oid,item in claims.items() if item['attempt'].get('source_root')==str(source)}
                # A discovery owner's change can affect live ownership of any
                # retained selector, even when another source supplied its proof.
                for oid,item in claims.items():
                    if oid not in affected:
                        selected_source,_=original_reference(api,root,item['attempt'])
                        guard_related_root(api,root,source,plan_['obligations'][oid],
                            selected_source=selected_source,admission_supplement=supplement,owner_catalogs=owner_catalogs)
                validate_composition_retained(api,root,plan_,affected,origin)
                verified.extend(oid for oid in affected if oid not in verified)
                reused=[oid for oid in reused if oid not in affected]
                states[source]=final_state
    return {'revalidated':verified,'reused':reused,
            'source_facts':{str(source):facts for source,facts in states.items()}}


def _composition_start(api,root,names,proposed,request):
    import skill_baseline_evidence as evidence
    coverage=proposed['coverage']
    expected={row['selector'] for row in evidence.catalog_rows(api,root,sorted(names))}
    if (not isinstance(request,dict) or set(request)!={'plan_id','obligations'}
            or request['plan_id']!=proposed['plan_id']
            or sorted(request['obligations'])!=proposed.get('first_dispatch_obligations',sorted(request['obligations']))
            or set(coverage['requested_selectors'])!=expected):
        api.fail('regression-composition-start-plan-binding')
    retained=proposed['reusable_claims']
    groups=_composition_selection(api,coverage,request['obligations'],retained.keys())
    if (len(groups)!=1 or not set(groups)<={gid for entry in coverage['batches'] for gid in entry['groups']}
            or any(proposed['actions'][oid]['action']!='execute' for oid in request['obligations'])):
        api.fail('regression-composition-start-selection-not-dispatchable')
    return {'coverage_request_id':coverage['coverage_request_id'],'plan_id':proposed['plan_id'],
        'groups':groups,'retained':retained}


def _composition_parent(api,root,checkout,names,location,wanted,*,admission_gaps_only=False):
    started=perf_counter()
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _reference,_run_read
    from skill_regression_modes import current_cycle
    file=api.path(root,location)
    run=_run_read(api,root,location)
    plan_=run['plan']
    origin_path=file.parent/'run-origin.json'
    origin=api.read_json(origin_path)
    origin_bytes=origin_path.read_bytes()
    result_path=file.parent.parent/'orchestration-result.json'
    result=api.read_json(result_path)
    with api._cleanup_io_path(result_path.parent/'orchestration-plan.json',force=True).open('rb') as stream:
        raw=stream.read(64*1024*1024+1)
    if len(raw)>64*1024*1024:api.fail('regression-orchestration-plan-oversized')
    proposed=json.loads(raw)
    if (run['state']!='terminal' or run['terminal_reason'] not in {'partial','pause'}
            or result['schema']!=RESULT or result['status']!='partial'
            or result['run']!=location or result['git']!=checkout
            or result['native_state']!='terminal' or result['native_terminal_reason']!=run['terminal_reason']
            or proposed['schema']!=PLAN or proposed['mode']!='reuse'
            or proposed['coverage']!=plan_ or result['plan_id']!=proposed['plan_id']
            or api.digest(api.wire({k:v for k,v in proposed.items() if k!='plan_id'}))!=proposed['plan_id']
            or plan_['execution_policy']['mode']!='reuse' or plan_['workers']!=1
            or sorted(names)!=plan_['consumers'] or plan_['unknown_selectors']
            or origin['run_id']!=run['run_id'] or origin['verification_cycle']!=run['verification_cycle']
            or origin['candidate_sha256']!=run['candidate_ref']['candidate_sha256']
            or origin['coverage_request_id']!=plan_['coverage_request_id']
            or api.digest(api.wire({k:v for k,v in plan_.items() if k!='coverage_request_id'}))!=plan_['coverage_request_id']
            or current_cycle(api,root,run['verification_cycle']['id'])!=run['verification_cycle']
            or api.current(root)!=run['predecessor']):
        api.fail('regression-composition-parent-binding')
    entries={}
    source_facts={}
    read_parent_attempt=None
    if not admission_gaps_only:
        entries,source_facts,read_parent_attempt=_retained_preflight_inputs(api,root,run,origin,result)
    number=verify_composition_generation(api,root,location,run,read_attempt=read_parent_attempt)+1
    destination=_composition_directory(api,root,run,number)
    if destination.exists():api.fail('regression-composition-generation-already-claimed')
    _composition_attempts(api,root,run,location,read_attempt=read_parent_attempt)
    if evidence.read_candidate(api,root,run['candidate_ref'])!=api.candidate(root,names):
        api.fail('regression-composition-candidate-drift')
    retained={oid:c for oid,c in run['claims'].items() if c['evidence_state']=='passed'}
    fresh_retained={oid for oid,c in retained.items() if c['origin']=='fresh'
        and c['coverage_request_id']==origin['coverage_request_id']}
    gap_report=None
    if admission_gaps_only:
        expected={row['selector'] for row in evidence.catalog_rows(api,root,sorted(names))}
        if set(plan_['requested_selectors'])!=expected:
            api.fail('regression-admission-gaps-requires-complete-coverage-request')
        if any(retained.get(oid)!=claim for oid,claim in proposed['reusable_claims'].items()):
            api.fail('regression-admission-gaps-retained-plan-coverage-drift')
        preview_start=perf_counter()
        preview=_admission_gap_preview(api,root,checkout,names,run,retained)
        retained_start=perf_counter()
        preview_seconds=round(retained_start-preview_start,4)
        if preview is not None:
            preview['preflight_timings']={
                'parent_and_candidate_binding_seconds':round(preview_start-started,4),
                'scheduling_preview_seconds':preview_seconds,
                'retained_source_validation_seconds':0,
            }
            return proposed,destination,{'admission_gaps':preview}
        with evidence.retained_candidate_views():
            validate_composition_retained(api,root,plan_,retained,origin,coalesce_external_checks=True)
        selection_start=perf_counter()
        wanted,gap_report=_admission_gap_selection(api,root,names,run,retained)
        gap_report['preflight_timings']={
            'parent_and_candidate_binding_seconds':round(preview_start-started,4),
            'scheduling_preview_seconds':preview_seconds,
            'retained_source_validation_seconds':round(selection_start-retained_start,4),
            'selection_and_targeted_launch_check_seconds':round(perf_counter()-selection_start,4),
        }
        if not wanted:return proposed,destination,{'admission_gaps':gap_report}
    groups=_composition_selection(api,plan_,wanted,retained.keys(),fresh_retained=fresh_retained,
        cycle=run['verification_cycle'])
    if 'first_dispatch_obligations' in proposed and any(proposed['actions'][oid]['action']=='deferred' for oid in wanted):
        targets={plan_['obligations'][oid]['selector'] for oid in wanted}
        related=sorted({o['selector'] for o in plan_['obligations'].values()
                        if any(_selector_overlaps(o['selector'],target) for target in targets)})
        live=plan(api,root,names,related,workers=1,batch=False,
                  evidence_roots=plan_.get('reuse_evidence_roots',[]))
        if any(live['actions'][oid]['action']!='execute' for oid in wanted):
            api.fail('regression-composition-start-selection-not-dispatchable')
        _composition_selection(api,plan_,wanted,set(retained)|set(live['reusable_claims']),
                               fresh_retained=fresh_retained,cycle=run['verification_cycle'])
    retained_preflight=None
    if not admission_gaps_only:
        with evidence.retained_candidate_views(), evidence.retained_attempt_reader(read_parent_attempt):
            retained_preflight=validate_composition_retained(api,root,plan_,retained,origin,
                coalesce_external_checks=True,ledger_entries=entries,source_facts=source_facts)
    marker={'schema':'toolchain.regression-composition-continuation.v1','generation':number,
        'parent':_reference(api,root,file),'parent_result':_reference(api,root,result_path),
        'run':(destination/'native/run.json').relative_to(root).as_posix(),'run_id':run['run_id'],
        'coverage_request_id':plan_['coverage_request_id'],'candidate_ref':run['candidate_ref'],
        'cycle':run['verification_cycle'],'origin_sha256':api.digest(origin_bytes),
        'groups':sorted(groups),'authorizes':[]}
    return proposed,destination,{'marker':marker,'run':run,'origin':origin,'origin_bytes':origin_bytes,
                                **({'retained_preflight':retained_preflight} if retained_preflight is not None else {}),
                                **({'admission_gaps':gap_report} if gap_report is not None else {})}


@candidate_identity_cache()
@_prospective_entry
def run(api,root,names,selectors,out_name,*,mode='reuse',workers=3,batch=True,source_runs=(),new_cycle=None,cycle=None,
        retry_review=None,evidence_roots=(),stop_on_invalid_receipt=False,resume_from=None,resume_obligations=(),
        admission_gaps_only=False):
    started=perf_counter()
    from skill_baseline_continuation import regression_control,regression_run,regression_status
    from skill_baseline_scheduler import ADMISSION_SUPPLEMENT, REUSE_RECEIPT_CHECK
    request=os.environ.pop(ADMISSION_SUPPLEMENT_OPTION,None)
    start_request=os.environ.pop(COMPOSITION_START_OPTION,None)
    start_request=json.loads(start_request) if start_request is not None else None
    first_scope=None
    if start_request is not None and 'retained_plans' in start_request:
        first_scope={'retained_plans':start_request.pop('retained_plans'),'obligations':start_request['obligations']}
    seed=None
    if start_request is not None:
        if (mode!='reuse' or workers!=1 or batch or not new_cycle
                or any((cycle,retry_review,resume_from,request))):
            api.fail('regression-composition-start-options')
        stop_on_invalid_receipt=True
    if request is not None:
        if mode!='reuse' or workers!=1 or batch or not new_cycle or cycle or retry_review:
            api.fail('regression-admission-supplement-requires-serial-fresh-cycle')
        stop_on_invalid_receipt=True
    if admission_gaps_only and (not resume_from or resume_obligations):
        api.fail('regression-admission-gaps-requires-composition-parent')
    if resume_from:
        if (mode!='reuse' or workers!=1 or batch or
                any((selectors,out_name,source_runs,new_cycle,cycle,retry_review,evidence_roots,request))):
            api.fail('regression-composition-continuation-options')
        stop_on_invalid_receipt=True
    if stop_on_invalid_receipt and (mode!='reuse' or workers!=1):
        api.fail('regression-receipt-stop-requires-serial-reuse-run')
    root=Path(root).resolve()
    checkout=git_state(api,root,require_clean=True)
    continuation=None
    supplemental=None
    gap_report=None
    if resume_from:
        proposed,out,continuation=_composition_parent(api,root,checkout,names,resume_from,resume_obligations,
            admission_gaps_only=admission_gaps_only)
        gap_report=continuation.get('admission_gaps')
        if gap_report is not None and not gap_report['selected_groups']:
            return {**gap_report,'status':'partial','outcomes':{}}
        selectors=proposed['coverage']['requested_selectors']
    else:
        if not selectors or bool(new_cycle)==bool(cycle):api.fail('regression-orchestration-explicit-targets-and-cycle-required')
        if retry_review and (mode!='reuse' or not cycle):api.fail('regression-retry-review-requires-current-reuse-cycle')
        supplemental=_prepare_admission_supplement(api,root,names,evidence_roots,checkout,json.loads(request)) if request is not None else None
        token=ADMISSION_SUPPLEMENT.set(supplemental)
        try:
            proposed=plan(api,root,names,selectors,mode=mode,workers=workers,batch=batch,source_runs=source_runs,cycle=cycle,evidence_roots=evidence_roots,
                **({'first_scope':first_scope} if first_scope is not None else {}))
        finally:
            ADMISSION_SUPPLEMENT.reset(token)
        out=output_path(api,root,new_cycle or cycle,mode,out_name)
        if out.is_relative_to(root/COMPOSITION_GENERATIONS):
            api.fail('regression-composition-output-reserved')
    if proposed['coverage']['unknown_selectors']:api.fail('regression-orchestration-unknown-selectors')
    if PROSPECTIVE_INPUT.get() and (proposed['reusable_claims'] or len(proposed['coverage']['physical_groups']) != 1):
        api.fail('regression-prospective-requires-one-fresh-group')
    if start_request is not None:
        seed=_composition_start(api,root,names,proposed,start_request)
        selectors=proposed['coverage']['requested_selectors']
    if retry_review:
        from skill_baseline_continuation import _reference
        proposed['retry_review']=_reference(api,root,api.path(root,retry_review))
        proposed['plan_id']=api.digest(api.wire({k:v for k,v in proposed.items() if k!='plan_id'}))
    if not out.is_relative_to(root/'logs') or out.exists():api.fail('regression-fresh-logs-output-required')
    policy=proposed['coverage']['execution_policy']
    sources=None if continuation else {oid:item['attempt'] for oid,item in proposed['reusable_claims'].items()}
    if supplemental and supplemental['parent']['identity']['obligation_id'] in sources:
        api.fail('regression-admission-supplement-already-covered')
    if supplemental and supplemental.get('budget_approval'):
        _verify_supplement_retention(api,Path(json.loads(request)['retained_plan']),proposed)
    native=out/'native'
    run_location=(native/'run.json').relative_to(root).as_posix()

    def check_receipt(job,members,error):
        saved=regression_status(api,root,run_location)
        binding=job['binding']
        matches=(saved['run_id']==binding['run_id'] and
            saved['plan']['coverage_request_id']==binding['coverage_request_id'] and
            saved['candidate_ref']['candidate_sha256']==binding['candidate_sha256'])
        items={oid:saved['claims'].get(oid,{}) for oid in members}
        if (admission_gaps_only and matches and error is None and
                _admission_gap_resource_block(api,job,items.values())):
            return True
        invalid=[]
        for oid,claim in items.items():
            if (not matches or claim.get('evidence_state')!='passed' or claim.get('origin')!='fresh'
                    or claim.get('attempt_id')!=job['unit'] or not claim.get('attempt')):
                invalid.append(oid)
        if not invalid and error is None:return True
        api.atomic(native/'receipt-dispatch-stop.json',{'run_id':saved['run_id'],
            'coverage_request_id':saved['plan']['coverage_request_id'],'batch_id':job['target'],
            'attempt_id':job['unit'],'invalid_obligations':invalid,
            'error':{'type':type(error).__name__,'message':str(error)} if error is not None else None,
            'authorizes':[]})
        if not (native/'control.json').exists():regression_control(api,root,run_location,'pause')
        return False

    # The owner repeats Git, input, source-claim and lineage checks before IO.
    token=REUSE_RECEIPT_CHECK.set(check_receipt if stop_on_invalid_receipt else None)
    supplement_token=ADMISSION_SUPPLEMENT.set(supplemental)
    native_start=perf_counter()
    try:
        regression_run(api,root,names,selectors,native.relative_to(root).as_posix(),
            workers=workers,batch=batch,new_cycle=new_cycle,existing_cycle=cycle,execution_policy=policy,
            reuse_references=sources,expected_checkout=checkout,retry_review=retry_review,
            reuse_evidence_roots=[state['root'] for state in proposed.get('evidence_roots',[])],
            composition_continuation=continuation,composition_start=seed)
    finally:
        ADMISSION_SUPPLEMENT.reset(supplement_token)
        REUSE_RECEIPT_CHECK.reset(token)
    readback_start=perf_counter()
    retention=continuation.get('retained_preflight') if continuation else None
    result=finish_run(api,root,out,proposed,checkout,**({'retained_preflight':retention} if retention is not None else {}))
    if gap_report is None:return result
    saved=regression_status(api,root,run_location)
    gap_report.setdefault('preflight_timings',{}).update(
        before_native_owner_seconds=round(native_start-started,4),
        native_owner_and_receipts_seconds=round(readback_start-native_start,4),
        coordinator_readback_seconds=round(perf_counter()-readback_start,4))
    wanted=sorted(oid for gid in gap_report['selected_groups']
                  for oid in saved['plan']['physical_groups'][gid]['members'])
    gap_report['outcomes']={oid:{k:v for k,v in saved['claims'].get(oid,
        {'evidence_state':'not-dispatched'}).items() if k in {'evidence_state','attempt','reasons','resource_keys'}}
        for oid in wanted}
    stop=native/'receipt-dispatch-stop.json'
    gap_report['receipt_stop']=api.read_json(stop) if stop.exists() else None
    report=out/'admission-gaps.json'
    api.atomic(report,gap_report)
    return {**result,'admission_gaps_report':report.relative_to(root).as_posix()}


def _collect_impact_nodes(api, root, selector, profile):
    """Collect with the normal native observer, without running test phases."""
    from tempfile import TemporaryDirectory
    import skill_baseline_evidence as evidence
    from skill_regression_modes import _capture

    env = evidence.native_environment(api, root, profile, os.environ)
    env.pop(api.CHANNEL, None)
    with TemporaryDirectory(prefix='sr-collect-') as location:
        scratch = Path(location)
        request = scratch/'request.json'
        request.write_bytes(api.wire({'stage':'baseline-regression'}))
        output = scratch/'cases.json'
        configuration = evidence.pytest_configuration(api,root,[selector])
        if configuration:
            config = root/configuration['path']
        else:
            config = scratch/'pytest.ini'
            config.write_bytes(b'[pytest]\n')
        flags = ['-B','-X','pycache_prefix='+str(scratch/'cache')]
        if profile.get('execution_mode') in {evidence.CONTROLLED_PYTEST,evidence.LEGACY_CONTROLLED_PYTEST}:
            flags.append('-S')
        recorded = _capture([sys.executable,*flags,str(root/'scripts/skill_baseline.py'),'_collect',
            str(request),str(output),selector,'--collect-only','-qq','-p','no:cacheprovider','-c',str(config),
            '--rootdir',str(root),'--confcutdir',str(root)],root,env)
        if recorded.returncode or not output.is_file():api.fail('regression-impact-collection-failed:'+selector)
        report=api.read_json(output)
        nodes=report.get('selected',[])
        if (not report.get('complete') or not nodes or len(nodes)!=len(set(nodes))
                or report.get('events')!=[] or report.get('errors')!=[] or set(nodes)!=set(report.get('collected',{}))):
            api.fail('regression-impact-invalid-collection:'+selector)
        return nodes


def _classify_case_impact(nodes, approved, before, old_failed, changed, *, reasons):
    """Keep exact reusable module proof, or report independent confirmation gaps."""
    if not nodes or len(nodes)!=len(set(nodes)) or len(before)!=len(set(before)):
        raise ValueError('regression-impact-duplicate-or-empty-node-inventory')
    if approved and approved.get('evidence_state')=='passed' and approved['nodes']==nodes:
        return {'status':'reuse','reference':approved['attempt'],'nodes':nodes,
                'minimum_confirmation_nodeids':[],'other_unproven_nodeids':[],'reasons':[]}
    minimum=set(nodes)-set(before) | set(old_failed) | set(changed)
    why=set(reasons)
    if approved:why.add('native-node-order-or-coverage-differs')
    return {'status':'blocked','reference':None,'nodes':nodes,
            'minimum_confirmation_nodeids':[node for node in nodes if node in minimum],
            'other_unproven_nodeids':[node for node in nodes if node not in minimum],
            'reasons':sorted(why)}


IMPACT_SOURCE_LIMIT = 1024 * 1024


def _impact_git(api,root,*args,stdout_limit=None):
    from skill_regression_modes import _capture

    env=dict(os.environ,GIT_OPTIONAL_LOCKS='0',GIT_NO_LAZY_FETCH='1',GIT_NO_REPLACE_OBJECTS='1')
    result=_capture(['git',*args],root,env,binary=True,stdout_limit=stdout_limit)
    if result.returncode:api.fail('regression-impact-git-evidence-unavailable')
    return result.stdout


def _impact_source_blob(api,root,base,source):
    """ADR-0041: bind the binary source read to a bounded, immutable Git blob."""
    listing=_impact_git(api,root,'--literal-pathspecs','ls-tree','--full-tree','-l','-z',base,'--',source)
    metadata,tab,name=listing.partition(b'\t')
    fields=metadata.split()
    if (not tab or name!=source.encode('utf-8')+b'\0' or len(fields)!=4
            or fields[0] not in {b'100644',b'100755'} or fields[1]!=b'blob'
            or not re.fullmatch(rb'(?:[0-9a-f]{40}|[0-9a-f]{64})',fields[2])
            or not fields[3].isdigit()):
        api.fail('regression-impact-source-blob-unavailable')
    object_id=fields[2].decode('ascii')
    size=int(fields[3])
    if size>IMPACT_SOURCE_LIMIT:api.fail('regression-impact-source-blob-too-large')
    payload=_impact_git(api,root,'cat-file','blob',object_id,stdout_limit=size)
    algorithm='sha1' if len(object_id)==40 else 'sha256'
    identity=hashlib.new(algorithm,f'blob {size}\0'.encode('ascii'))
    identity.update(payload)
    if len(payload)!=size or identity.hexdigest()!=object_id:
        api.fail('regression-impact-source-blob-identity-mismatch')
    return payload


def _changed_definitions(api,root,base,source,changed):
    import skill_baseline_evidence as evidence

    if source not in changed:return set()
    old=api.test_inventory_source(_impact_source_blob(api,root,base,source).decode('utf-8'),source)
    with api.path(root,source).open('rb') as stream:
        current=stream.read(IMPACT_SOURCE_LIMIT+1)
    if len(current)>IMPACT_SOURCE_LIMIT:api.fail('regression-impact-current-source-too-large')
    text=current.decode('utf-8').replace('\r\n','\n').replace('\r','\n')
    new=api.test_inventory_source(text,source)
    return {name for name,current in new.items()
            if name not in old or not evidence.case_inputs_equal(old[name],current)}


def case_impact(api,root,plan,location):
    """Observe authentic history without granting a mixed-module certificate."""
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import regression_status
    from skill_baseline_recovery import _root

    checkout=git_state(api,root,require_clean=True)
    if checkout!=plan['git']:api.fail('regression-impact-checkout-changed')
    source, file=_root(api,location)
    if source!=root and str(source) not in {row['root'] for row in plan.get('evidence_roots',[])}:
        api.fail('regression-impact-source-root-not-declared')
    historical=regression_status(api,source,file.relative_to(source).as_posix())
    if historical['state']!='terminal':api.fail('regression-impact-source-run-not-terminal')
    old_plan=historical['plan']
    origin=api.read_json(file.parent/'run-origin.json')
    plan_id=api.digest(api.wire({k:v for k,v in old_plan.items() if k!='coverage_request_id'}))
    if (old_plan.get('coverage_request_id')!=plan_id or origin.get('coverage_request_id')!=plan_id
            or origin.get('run_id')!=historical['run_id']):
        api.fail('regression-impact-original-plan-binding')
    source_result=api.read_json(file.parent.parent/'orchestration-result.json')
    if source_result.get('run')!=file.relative_to(source).as_posix():api.fail('regression-impact-source-run-binding')
    base=source_result['git']['head']
    if (len(base) not in (40,64) or any(c not in '0123456789abcdef' for c in base)
            or _impact_git(api,root,'rev-parse','--verify',base+'^{commit}').decode().strip()!=base):
        api.fail('regression-impact-git-base-unavailable')
    paths=_impact_git(api,root,'diff','--name-only','-z',base,checkout['head']).decode('utf-8')
    changed=set(paths.split('\0'))-{''}
    collected={};definitions={};rows=[]
    for oid, ob in sorted(plan['coverage']['obligations'].items()):
        selector=ob['selector'];contract=ob['input_contract']
        profile=contract['profile'];source_path=selector.split('::',1)[0]
        key=(selector,api.digest(api.wire(profile)))
        if key not in collected:collected[key]=_collect_impact_nodes(api,root,selector,profile)
        if source_path not in definitions:
            definitions[source_path]=_changed_definitions(api,root,base,source_path,changed)
        nodes=collected[key]
        impacted=[node for node in nodes if node.split('[',1)[0] in definitions[source_path]]
        old=None;before=[];failed=[];reference=None
        reasons=set(plan['actions'][oid]['reasons'])
        # An authenticated old observation can identify an explicit failed
        # node. It cannot by itself authorize a passing part of the old batch.
        if oid in historical['claims']:
            reference=historical['claims'][oid].get('attempt')
            if reference:
                original=evidence.verify_attempt(api,source,reference)
                matches=[g for g in original['groups'].values() if g['selector']==selector]
                if len(matches)!=1:api.fail('regression-impact-original-selector-binding')
                group,=matches
                old=original['projections'][group['group_id']]
                before=old['nodes']
                if old['evidence_state']=='failed':
                    failed=[event['node_id'] for event in old['phases'] if event['outcome']=='failed']
                if not group['input_contract']['complete']:reasons.add('historical-input-contract-incomplete')
                if old['evidence_state']=='incomplete':reasons.add('original-batch-outcome-incomplete')
                try:guard_reuse_history(api,source,ob)
                except (OSError,ValueError,KeyError,TypeError) as error:reasons.add(str(error))
        if not contract['complete']:reasons.add('current-input-contract-incomplete')
        approved=plan['reusable_claims'].get(oid)
        if not approved:reasons.add('independent-node-applicability-unproved')
        item=_classify_case_impact(nodes,approved,before,failed,impacted,reasons=reasons)
        rows.append({'consumer':ob['consumer'],'selector':selector,'original_reference':reference,
            'original_state':old['evidence_state'] if old else None,'original_nodes':len(before),
            'removed_nodeids':sorted(set(before)-set(nodes)),**item})
    if git_state(api,root,require_clean=True)!=checkout:api.fail('regression-impact-checkout-changed')
    return {'schema':'toolchain.regression-case-impact-plan.v1','status':
        'ready' if rows and all(row['status']=='reuse' for row in rows) else 'blocked',
        'base':base,'git':checkout,'changed_paths':sorted(changed),'ordinary_plan_id':plan['plan_id'],
        'original_run':str(file),'obligations':rows,'test_cases_executed':0,'authorizes':[]}


def _verify_supplement_run_result(api, root, file, state):
    result_file = api.path(root, (file.parent.parent/'orchestration-result.json').relative_to(root).as_posix())
    result = api.read_json(result_file)
    plan_file = api.path(root, (result_file.parent/'orchestration-plan.json').relative_to(root).as_posix())
    with api._cleanup_io_path(plan_file, force=True).open('rb') as stream:
        raw = stream.read(64*1024*1024 + 1)
    if len(raw) > 64*1024*1024:
        api.fail('regression-orchestration-plan-oversized')
    return _check_supplement_result(api, root, file, state, result, json.loads(raw))


def _check_supplement_result(api, root, file, state, result, proposed):
    plan = state['plan']
    plan_id = api.digest(api.wire({k: v for k, v in proposed.items() if k != 'plan_id'}))
    if (result.get('schema') != RESULT or result.get('run') != file.relative_to(root).as_posix()
            or result.get('native_state') != state['state']
            or result.get('native_terminal_reason') != state['terminal_reason']
            or result['git'].get('root') != str(root) or result['git'].get('clean') is not True
            or proposed.get('schema') != PLAN or proposed.get('plan_id') != plan_id
            or result.get('plan_id') != plan_id or result.get('mode') != proposed.get('mode')
            or proposed.get('git') != result['git'] or proposed.get('coverage') != plan):
        api.fail('regression-supplement-result-binding')
    return result


def _observation_bank(api, root, obligation, cycle, key):
    from skill_baseline_continuation import _bank_path, _cycle_resource_guard, _scope_lease_key
    selector, target = obligation['selector'], obligation['target_id']
    bank = _bank_path(api, root, key)
    leases = bank.parent/'.leases'
    resources = obligation.get('resource_keys', [])
    _cycle_resource_guard(api, root, cycle, selector, resources)
    lease_keys = [key, _scope_lease_key(api, selector), 'lineage-'+cycle['id']+'-'+target]
    lease_keys.extend('resource-'+api.digest(api.wire(resource)) for resource in resources)
    from skill_baseline_scheduler import LEASES
    for lease_key in lease_keys:
        lease=leases/(lease_key+'.json')
        if lease.exists() and api.read_json(lease) not in LEASES.get():
            api.fail('regression-supplement-owner-held')
    settled = api.read_json(bank)
    if set(settled) != {'spent', 'failures'}:
        api.fail('regression-supplement-budget-unsettled')
    return settled


def _supplement_observation(api, root, location, oid, expected, *, shared_group=None, run_reference=None, candidate_reader=None, physical=None):
    """Read one native, owner-indexed observation without closing its lineage."""
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import (_bank_path, _cycle_resource_guard, _lineage, _lineage_path,
        _read, _reference, _scope_lease_key, _verify_lineage_budgets, regression_status, verify_lineage_claim)

    file = api.path(root, location)
    if run_reference is None:
        state = regression_status(api, root, location)
    else:
        from skill_baseline_continuation import _run_read
        if run_reference.get('path') != location:
            api.fail('regression-receipt-source-changed')
        state = physical.run(run_reference) if physical else _run_read(api, root, location, reference=run_reference)
    plan = state['plan']
    if (state['state'] != 'terminal'
            or (expected == 'passed' and state['terminal_reason'] != 'completed')):
        api.fail('regression-supplement-run-not-terminal')
    members = shared_group['members'] if shared_group is not None else [oid]
    if shared_group is not None and (expected != 'passed' or oid not in members
            or plan['physical_groups'] != {shared_group['group_id']: shared_group}
            or set(state['claims']) != set(members) or len(state['attempts']) != 1):
        api.fail('regression-composition-independent-scope')
    if expected == 'passed' and set(plan['obligations']) != set(members):
        api.fail('regression-supplement-current-scope')
    if oid not in plan['obligations']:
        api.fail('regression-supplement-obligation-mismatch')
    obligation = plan['obligations'][oid]
    if (obligation['obligation_id'] != oid or not obligation['required']
            or not re.fullmatch(r'target-[0-9a-f]{64}', obligation['target_id'])):
        api.fail('regression-supplement-obligation-mismatch')
    target = obligation['target_id']
    selector = obligation['selector']
    if expected == 'passed' and not obligation['input_contract']['complete']:
        api.fail('regression-supplement-current-inputs-incomplete')
    cycle = current_cycle(api, root, state['verification_cycle']['id'])
    if state['verification_cycle'] != cycle or cycle.get('budget_unit') != 'obligation-group.v1':
        api.fail('regression-supplement-cycle-binding')
    inputs = physical.inputs(run_reference) if physical else None
    origin = (physical.record(inputs['origin']) if physical else
              api.read_json(api.path(root, (file.parent/'run-origin.json').relative_to(root).as_posix())))
    coverage_id = api.digest(api.wire({k: v for k, v in plan.items() if k != 'coverage_request_id'}))
    if (plan['coverage_request_id'] != coverage_id
            or origin['coverage_request_id'] != coverage_id or origin['run_id'] != state['run_id']
            or origin['verification_cycle'] != cycle
            or origin['candidate_sha256'] != state['candidate_ref']['candidate_sha256']):
        api.fail('regression-supplement-run-binding')
    item = state['claims'].get(oid, {})
    reference = item.get('attempt')
    if (item.get('origin') != 'fresh' or item.get('evidence_state') != expected
            or not isinstance(reference, dict) or set(reference) != {'path', 'sha256'}):
        api.fail('regression-supplement-invalid-native-receipt')
    native = evidence.verify_attempt(api, root, reference)
    binding = native['binding']
    if (native['schema'] != evidence.ATTEMPT or binding['producer_root'] != str(root)
            or binding['verification_cycle'] != cycle or binding['run_id'] != state['run_id']
            or binding['coverage_request_id'] != coverage_id
            or binding['attempt_id'] != item['attempt_id']
            or native['origin_candidate'] != state['candidate_ref']):
        api.fail('regression-supplement-attempt-binding')
    if shared_group is not None and (native['groups'] != plan['physical_groups']
            or state['attempts'] != [reference]):
        api.fail('regression-composition-shared-attempt-mismatch')
    if shared_group is not None:
        report = _read(api, root, native['artifacts']['case-report.json'])
        if native['projections'][shared_group['group_id']]['nodes'] != report['selected']:
            api.fail('regression-composition-shared-node-scope')
    groups = [g for g in native['groups'].values() if oid in g['members']]
    if len(groups) != 1:
        api.fail('regression-supplement-obligation-mismatch')
    group, = groups
    if (group['selector'] != selector or group['row']['target_id'] != target
            or group['members'] != members or not any(c['obligation_id'] == oid
                and c['consumer'] == obligation['consumer'] for c in group['row']['consumers'])):
        api.fail('regression-supplement-obligation-mismatch')
    actual = evidence.claim(api, root, plan, obligation, reference, current_run=origin,
                            live=expected == 'passed')
    exit_ref = native['artifacts']['exit.json']
    native_exit = physical.record(exit_ref) if physical else _read(api, root, exit_ref)
    if (actual != item or native_exit.get('cleanup') != 'confirmed'
            or native_exit.get('reader_complete') is not True or native_exit.get('timeout') is not None
            or native_exit.get('exit_code') != (0 if expected == 'passed' else 1)):
        api.fail('regression-supplement-invalid-native-receipt')
    history = _lineage(api, root, target, cycle)
    if expected == 'passed':
        verify_lineage_claim(api, root, obligation, item)
    else:
        _verify_lineage_budgets(api, root, history, target)
    key = native['budget_keys'][group['group_id']]
    scoped = [row for row in history['attempts'] if key in
              evidence.verify_attempt(api, root, row['reference'])['budget_keys'].values()]
    if not scoped or (scoped[-1]['reference'], scoped[-1]['state']) != (reference, expected):
        api.fail('regression-supplement-later-or-unindexed-receipt')
    settled = _observation_bank(api,root,obligation,cycle,key)
    if physical is not None:
        result = _check_supplement_result(api, root, file, state, physical.record(inputs['result']),
                                          physical.record(inputs['plan']))
    else:
        result = _verify_supplement_run_result(api, root, file, state)
    if expected == 'passed':
        enrolled = evidence.read_candidate(api, root, state['candidate_ref'])
        names = list(enrolled['skills'])
        current_candidate = candidate_reader(names) if candidate_reader else api.candidate(root, names)
        if enrolled != current_candidate:
            api.fail('regression-supplement-current-candidate')
    lineage = _reference(api, root, _lineage_path(api, root, target, cycle))
    if _read(api, root, lineage) != history:
        api.fail('regression-supplement-lineage-changed')
    identity = {field: obligation[field] for field in ('obligation_id', 'target_id', 'selector', 'consumer')}
    identity['actual_owner'] = group['row']['actual_owner']
    return {
        'identity': identity,
        'git': result['git'], 'root': str(root), 'run_id': state['run_id'], 'cycle': cycle,
        'candidate_sha256': origin['candidate_sha256'], 'attempt': reference, 'outcome': expected,
        'input_contract_sha256': item['input_contract_sha256'],
        'lineage': lineage,
        'exit': native_exit, 'budget': {'key': key, **settled},
    }


def _supplement_owner_scope(observation):
    return {'root':observation['root'],'cycle':observation['cycle'],
        'target_id':observation['identity']['target_id'],'bank_key':observation['budget']['key'],
        'lineage':observation['lineage']}


def _approved_supplement(api, owner, parent_run, parent, token):
    grant=_VDD_SUPPLEMENT_APPROVAL
    if (token!=grant['approval'] or parent['cycle']['id']!=grant['parent_cycle']
            or parent['git']['head']!=grant['parent_git'] or parent['identity']['consumer']!='vdd'
            or parent['identity']['obligation_id']!=grant['parent_obligation']
            or parent['budget']['key']!=grant['parent_bank']
            or parent['attempt']['sha256']!=grant['parent_attempt_sha256']
            or round(parent['budget']['spent']*1000)!=grant['prior_spent_milliseconds']):
        api.fail('regression-admission-supplement-budget-approval-mismatch')
    sibling=_supplement_observation(api,owner,parent_run,grant['sibling_obligation'],'failed')
    if (sibling['identity']['consumer']!='quick-dev' or sibling['run_id']!=parent['run_id']
            or sibling['identity']['target_id']!=parent['identity']['target_id']
            or sibling['identity']['selector']!=parent['identity']['selector']
            or sibling['budget']['key']!=grant['sibling_bank']
            or sibling['attempt']['sha256']!=grant['sibling_attempt_sha256']):
        api.fail('regression-admission-supplement-sibling-not-distinct')
    return {'budget_approval':grant,'settled_distinct_sibling':sibling}


def _verify_supplement_retention(api, path, plan):
    raw=path.read_bytes()
    if api.digest(raw)!=_VDD_SUPPLEMENT_APPROVAL['retention_sha256']:
        api.fail('regression-admission-supplement-retention-identity')
    for row in json.loads(raw)['per_obligation']:
        oid=row['obligation']
        obligation=plan['coverage']['obligations'].get(oid,{})
        prior=row['current']
        claim=plan['reusable_claims'].get(oid,{})
        if (obligation.get('selector')!=prior['selector']
                or obligation.get('consumer')!=prior['consumer']
                or claim.get('attempt')!=prior['attempt']):
            api.fail('regression-admission-supplement-retained-proof-changed:'+oid)


def _supplement_allowance(api, owner, supplement):
    parent=supplement['parent']
    if 'budget_approval' not in supplement:
        return 1800-parent['budget']['spent']
    grant=_approved_supplement(api,owner,supplement['parent_run'],parent,
        supplement['budget_approval']['approval'])
    if any(supplement.get(key)!=value for key,value in grant.items()):
        api.fail('regression-admission-supplement-budget-approval-drift')
    return grant['budget_approval']['maximum_additional_seconds']


def _prepare_admission_supplement(api, root, names, roots, checkout, request):
    """Authenticate the settled end of one exact pre-dispatch relationship."""
    standard={'parent_root','parent_run','obligation','candidate'}
    scoped={'budget_approval','retained_plan'}
    if (not isinstance(request,dict) or set(request) not in (standard,standard|scoped)
            or not all(isinstance(value,str) for value in request.values())
            or set(names)!={'quick-dev','vdd'} or checkout['head']!=request['candidate']):
        api.fail('regression-admission-supplement-request')
    parent_root=Path(request['parent_root']).resolve()
    sources={p for p,_ in readonly_evidence_roots(api,root,roots)}
    if parent_root not in sources or parent_root.is_relative_to(root) or root.is_relative_to(parent_root):
        api.fail('regression-admission-supplement-parent-root')
    parent=_supplement_observation(api,parent_root,request['parent_run'],request['obligation'],'failed')
    if parent['budget']['failures']!=1 or not 0<parent['budget']['spent']<1800:
        api.fail('regression-admission-supplement-parent-budget')
    base=parent['git']['head']
    if base==checkout['head'] or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',base):
        api.fail('regression-admission-supplement-parent-candidate')
    _impact_git(api,root,'merge-base','--is-ancestor',base,checkout['head'])
    supplement={'parent_run':request['parent_run'],'parent':parent,'git_head':checkout['head']}
    if 'budget_approval' in request:
        _impact_git(api,root,'merge-base','--is-ancestor','8746e5d4ccd39fc69166fa8e3e7352e7bf2b6e30',checkout['head'])
        supplement.update(_approved_supplement(api,parent_root,request['parent_run'],parent,
            request['budget_approval']))
    return supplement


def _admission_supplement_receipt(api, root, binding, supplement):
    """The old owner records one successor for its exact settled failure."""
    parent=supplement['parent']
    owner=Path(parent['root'])
    relative=('logs/skill-regression-cycles/'+parent['cycle']['id']+'/admission-supplements/'
        +parent['budget']['key']+'.json')
    file=api.path(owner,relative,exists=False)
    proof={'schema':'toolchain.regression-admission-supplement.v1','root':str(root),
        'run_id':binding['run_id'],'candidate_sha256':binding['candidate_sha256'],
        'coverage_request_id':binding['coverage_request_id'],'admission_supplement':supplement,
        'attempt_id':binding['attempt_id'],'authorizes':[]}
    return owner,file,proof


def _admission_parent_lock_keys(api, supplement):
    from skill_baseline_continuation import _scope_lease_key
    parent=supplement['parent']
    keys={parent['budget']['key'],_scope_lease_key(api,parent['identity']['selector']),
          'lineage-'+parent['cycle']['id']+'-'+parent['identity']['target_id']}
    if 'settled_distinct_sibling' in supplement:
        keys.add(supplement['settled_distinct_sibling']['budget']['key'])
    return sorted(keys)


@contextmanager
def lock_admission_supplement(api, root, binding, budget_key):
    """Use the existing source and current owner locks and cumulative cap."""
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _bank_path, regression_status
    from skill_baseline_scheduler import budget_lease
    supplement=binding['admission_supplement']
    parent=supplement['parent']
    identity=parent['identity']
    if (binding['schema']!=evidence.ATTEMPT or binding['producer_root']!=str(root)
            or binding['budget_keys']!=[budget_key] or binding['selectors']!=[identity['selector']]
            or binding['budget_selectors']!={budget_key:[identity['selector']]}
            or git_state(api,root,require_clean=True)['head']!=supplement['git_head']):
        api.fail('regression-admission-supplement-dispatch-binding')
    relative=Path(binding['owned_scratch']['output'])
    if relative.name!=binding['attempt_id']:
        api.fail('regression-admission-supplement-dispatch-binding')
    run=(relative.parent/'run.json').as_posix()
    state=regression_status(api,root,run)
    origin=api.read_json(api.path(root,(relative.parent/'run-origin.json').as_posix()))
    coverage=state['plan']
    candidate=evidence.read_candidate(api,root,state['candidate_ref'])
    if (coverage.get('admission_supplement')!=supplement or coverage['consumers']!=['quick-dev','vdd']
            or state['run_id']!=binding['run_id'] or origin['run_id']!=binding['run_id']
            or coverage['coverage_request_id']!=binding['coverage_request_id']
            or origin['coverage_request_id']!=binding['coverage_request_id']
            or state['candidate_ref']['candidate_sha256']!=binding['candidate_sha256']
            or origin['candidate_sha256']!=binding['candidate_sha256']
            or binding['verification_cycle']!=state['verification_cycle']
            or candidate!=api.candidate(root,list(candidate['skills']))):
        api.fail('regression-admission-supplement-run-binding')
    owner,file,proof=_admission_supplement_receipt(api,root,binding,supplement)
    bank=_bank_path(api,root,budget_key)
    with ExitStack() as locks:
        for key in _admission_parent_lock_keys(api,supplement):
            locks.enter_context(budget_lease(api,owner,key,root/relative,retain_paths=(bank,)))
        observed=_supplement_observation(api,owner,supplement['parent_run'],identity['obligation_id'],'failed')
        if observed!=parent:
            api.fail('regression-admission-supplement-parent-drift')
        guard_related_root(api,root,owner,coverage['obligations'][identity['obligation_id']],
                           admission_supplement=supplement)
        if bank.exists() and api.read_json(bank)!={'spent':0,'failures':0}:
            api.fail('regression-admission-supplement-current-bank-not-fresh')
        remaining=_supplement_allowance(api,owner,supplement)
        if file.exists():
            api.fail('regression-admission-supplement-parent-already-used')
        if remaining<=0 or binding['linked_budget_remaining'][budget_key]<remaining:
            api.fail('regression-admission-supplement-budget-unavailable')
        binding['linked_budget_remaining'][budget_key]=remaining
        # A source-owned single-use association prevents spending the same
        # old remainder again in a different cycle or checkout. It contains
        # references only; total cost remains in the existing native banks.
        api.atomic(file,proof)
        yield


def verify_admission_supplement_claim(api, root, plan, obligation, native, current_run, fresh):
    """Allow this native proof only inside its authentic admission run."""
    from skill_baseline_continuation import _read
    binding=native['binding']
    supplement=binding.get('admission_supplement')
    planned=plan.get('admission_supplement')
    if 'admission_supplement' not in binding:
        if planned and planned['parent']['identity']['obligation_id']==obligation['obligation_id']:
            api.fail('regression-admission-supplement-fresh-receipt-required')
        return
    if (not supplement or not fresh or planned!=supplement or plan.get('consumers')!=['quick-dev','vdd']
            or supplement['parent']['identity']['obligation_id']!=obligation['obligation_id']
            or binding['producer_root']!=str(root)
            or current_run.get('coverage_request_id')!=binding['coverage_request_id']
            or current_run.get('verification_cycle')!=binding['verification_cycle']
            or len(native['groups'])!=1
            or next(iter(native['groups'].values()))['members']!=[obligation['obligation_id']]):
        api.fail('regression-admission-supplement-same-run-only')
    parent=supplement['parent']
    owner,file,proof=_admission_supplement_receipt(api,root,binding,supplement)
    if api.read_json(file)!=proof:
        api.fail('regression-admission-supplement-owner-binding')
    observed=_supplement_observation(api,owner,supplement['parent_run'],obligation['obligation_id'],'failed')
    if observed!=parent:
        api.fail('regression-admission-supplement-parent-drift')
    artifacts=native['artifacts']
    request=_read(api,root,artifacts['request.json'])
    acquired={lease['budget_key'] for lease in request['lease_acquisitions']['leases']
        if lease['owner_root']==str(owner)}
    if not set(_admission_parent_lock_keys(api,supplement))<=acquired:
        api.fail('regression-admission-supplement-parent-lease-proof')
    start=_read(api,root,artifacts['budget-start.json'])
    end=_read(api,root,artifacts['budget-end.json'])
    exit_=_read(api,root,artifacts['exit.json'])
    key,=binding['budget_keys']
    remaining=_supplement_allowance(api,owner,supplement)
    if (start['prior']!={'spent':0,'failures':0}
            or not 0<end['spent']<=remaining
            or binding['linked_budget_remaining']!={key:remaining}
            or not 0<=end['failures']<=1 or exit_.get('cleanup')!='confirmed'
            or exit_.get('reader_complete') is not True):
        api.fail('regression-admission-supplement-budget-proof')


def verify_settled_supplement(api, root, parent_root, parent_run, current_run, oid, candidate):
    """Verify an explicit pair of receipts, with no admission or execution authority."""
    root = Path(root).resolve()
    checkout = git_state(api, root, require_clean=True)
    if checkout['head'] != candidate:
        api.fail('regression-supplement-current-candidate')
    roots = readonly_evidence_roots(api, root, [parent_root])
    if len(roots) != 1:
        api.fail('regression-supplement-independent-parent-required')
    parent_root, _ = roots[0]
    if parent_root.is_relative_to(root) or root.is_relative_to(parent_root):
        api.fail('regression-supplement-independent-parent-required')
    parent = _supplement_observation(api, parent_root, parent_run, oid, 'failed')
    current = _supplement_observation(api, root, current_run, oid, 'passed')
    if current['git'] != checkout or git_state(api, root, require_clean=True) != checkout:
        api.fail('regression-supplement-current-candidate')
    if (parent['identity'] != current['identity'] or parent['run_id'] == current['run_id']
            or parent['budget']['key'] == current['budget']['key']
            or parent['candidate_sha256'] == current['candidate_sha256']):
        api.fail('regression-supplement-lineage-mismatch')
    base = parent['git']['head']
    if (base == candidate or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', base)):
        api.fail('regression-supplement-parent-candidate')
    _impact_git(api, root, 'merge-base', '--is-ancestor', base, candidate)
    return {'schema': 'toolchain.regression-settled-supplement-verification.v1',
        'status': 'verified-association', 'obligation': current['identity'], 'parent': parent, 'current': current,
        'admission_credit': False, 'authorizes': []}


def _supplement_options(prog, *, add_help=True, dispatch=False):
    import argparse

    parser = argparse.ArgumentParser(prog=prog, add_help=add_help, allow_abbrev=False)
    parser.add_argument('--parent-root', required=True)
    parser.add_argument('--parent-run', required=True)
    if dispatch:
        parser.add_argument('--budget-approval')
        parser.add_argument('--retained-plan')
    else:
        parser.add_argument('--current-run', required=True)
    parser.add_argument('--obligation', required=True)
    parser.add_argument('--candidate', required=True)
    return parser


def _read_supplement(api, options, *, plan=None):
    try:
        value = verify_settled_supplement(api, api.ROOT, options.parent_root, options.parent_run,
                                         options.current_run, options.obligation, options.candidate)
        if plan is not None:
            scope = plan['coverage']['obligations'].get(options.obligation)
            if scope is None or plan['git'] != value['current']['git']:
                api.fail('regression-supplement-plan-scope-or-candidate')
            identity = value['obligation']
            fields = ('obligation_id', 'target_id', 'selector', 'consumer')
            groups = plan['coverage']['physical_groups'].values()
            owners = {g['row']['actual_owner'] for g in groups if options.obligation in g['members']}
            if (any(scope[key] != identity[key] for key in fields)
                    or owners != {identity['actual_owner']}
                    or api.digest(api.wire(scope['input_contract'])) != value['current']['input_contract_sha256']):
                api.fail('regression-supplement-plan-input-or-owner')
        return value
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        return {'status': 'blocked', 'reason': str(error), 'admission_credit': False, 'authorizes': []}


def _supplement_command(argv):
    import skill_baseline as api

    options = _supplement_options('skill_regression_orchestrator.py verify-supplement').parse_args(argv)
    value = _read_supplement(api, options)
    print(json.dumps(value, ensure_ascii=True, sort_keys=True))
    return 0 if value['status'] == 'verified-association' else 1


def _accept_supplement_in_plan(api, plan, association):
    """Change one planning decision when its only blocker is the verified parent."""
    oid = association['obligation']['obligation_id']
    obligation = plan['coverage']['obligations'][oid]
    parent = association['parent']
    current = association['current']
    producer = Path(parent['root'])
    old = plan['decisions'][oid]
    sources = old['history']['sources']
    blocked = [row for row in sources if row['status'] == 'blocked']
    reason = 'SKILL_ADMISSION:regression-related-history-failure-needs-original-owner'
    if (plan['actions'][oid] != {'action': 'blocked', 'reasons': [str(producer)+': '+reason], 'authorizes': []}
            or len(blocked) != 1 or blocked[0]['evidence_root'] != str(producer)
            or blocked[0]['reasons'] != [reason]
            or old['evidence']['selected_original'] != current['attempt']):
        api.fail('regression-supplement-plan-has-other-or-unmatched-blocker')
    root = Path(current['root'])
    claim, _ = applicable(api, root, plan['coverage'], obligation, [current['attempt']])
    if claim is None:
        api.fail('regression-supplement-current-receipt-not-applicable')
    exact_parent = {'root': str(producer), 'cycle': parent['cycle'],
        'target_id': obligation['target_id'], 'bank_key': parent['budget']['key'],
        'lineage': parent['lineage']}
    guard_reuse_history(api, producer, obligation, settled_supplement_parent=exact_parent)
    verified = {**blocked[0], 'status': 'settled-parent-with-current-supplement',
        'reasons': [], 'original_blocking_reasons': blocked[0]['reasons']}
    history = [verified if row is blocked[0] else row for row in sources]
    actions = dict(plan['actions'])
    actions[oid] = {'action': 'reuse', 'reasons': [], 'authorizes': []}
    decisions = dict(plan['decisions'])
    decisions[oid] = decision(obligation, actions[oid], candidate=claim, history=history,
        source_count=old['evidence']['registered_reference_count'],
        reference_checks=old['evidence']['reference_checks'])
    decisions[oid]['reasons'].append('settled-parent-and-current-receipt-verified-for-planning')
    consumer = obligation['consumer']
    summary = dict(plan['decision_summary'])
    counts = dict(summary[consumer])
    counts[old['status']] -= 1
    counts[decisions[oid]['status']] += 1
    summary[consumer] = counts
    applicability = dict(plan['applicability_summary'])
    applicability[consumer] = {**applicability[consumer], 'adoptable': applicability[consumer]['adoptable']+1}
    reuse = dict(plan['reuse_summary'])
    reuse[consumer] = {**reuse[consumer], 'pending': reuse[consumer]['pending']-1,
        'reusable': reuse[consumer]['reusable']+1}
    amended = {**plan, 'actions': actions, 'decisions': decisions, 'decision_summary': summary,
        'applicability_summary': applicability, 'reuse_summary': reuse,
        'reusable_claims': {**plan['reusable_claims'], oid: claim},
        'status': 'blocked' if any(x['action']=='blocked' for x in actions.values()) else plan['coverage']['status']}
    amended['plan_id'] = api.digest(api.wire({k: v for k, v in amended.items() if k != 'plan_id'}))
    return amended


def _supplement_plan_command(command, options):
    """Resolve only the authenticated supplement in the formal read-only plan."""
    import skill_baseline as api

    planned = subprocess.run(command, capture_output=True, shell=False, check=False)
    sys.stderr.buffer.write(planned.stderr)
    if not planned.stdout:
        return planned.returncode or 1
    plan = json.loads(planned.stdout)
    if plan.get('schema') != PLAN:
        sys.stdout.buffer.write(planned.stdout)
        return planned.returncode or 1
    association = _read_supplement(api, options, plan=plan)
    ordinary_plan_id = plan['plan_id']
    if association['status'] == 'verified-association':
        try:
            plan = _accept_supplement_in_plan(api, plan, association)
        except (OSError, ValueError, KeyError, TypeError) as error:
            association = {**association, 'status': 'blocked', 'reason': str(error)}
    verified = association['status'] == 'verified-association'
    report = {'schema': 'toolchain.regression-plan-with-supplement-observation.v1',
        'status': plan['status'] if verified else 'blocked', 'plan': plan,
        'ordinary_plan_id': ordinary_plan_id, 'settled_supplement': association,
        'admission_credit': False, 'authorizes': []}
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 1 if report['status'] == 'blocked' else 0


def _impact_command(command, location):
    import skill_baseline as api

    planned=subprocess.run(command,capture_output=True,shell=False,check=False)
    sys.stderr.buffer.write(planned.stderr)
    result=json.loads(planned.stdout)
    if 'coverage' not in result:
        sys.stdout.buffer.write(planned.stdout)
        return planned.returncode
    try:
        impact=case_impact(api,api.ROOT,result,location)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        impact={'status':'blocked','reason':str(error),'authorizes':[]}
    print(json.dumps(impact,ensure_ascii=True,sort_keys=True))
    return 0 if impact['status']=='ready' else 1


FRESH_VDD_PARENT = '860a367822ed263b520b78fd843b2de04e78de5ec70ac4fdd09a5ebb15092a90'
FRESH_VDD_PRODUCER = Path('C:/Windows/Temp/s2fresh004')
FRESH_VDD_HEAD = '925af7012e88bc716fbdf654c1d29eecc7a2e997'
FRESH_VDD_OID = 'obligation-29eaade0724e800d51e722fba7a38c587034dc05ac64c3b78dc7559e3321d59d'
FRESH_VDD_SELECTOR = '.agents/skills/vdd-execution-plan/scripts/tests/test_v1_classification_repair.py'


def _sealed_run_inputs(api, root, reference, file):
    """The immutable descriptor, plan and origin verified with this exact parent RUN."""
    from skill_baseline_continuation import _reference
    return {'run':reference, **{name:_reference(api,root,api.path(root,path.relative_to(root).as_posix()))
            for name,path in (('origin',file.parent/'run-origin.json'),
                              ('plan',file.parent.parent/'orchestration-plan.json'),
                              ('result',file.parent.parent/'orchestration-result.json'))}}


def _sealed_composition_parent(api, root, reference, checkout, *, independent=False, scoped_parent=False,
                               base_proof=None, collected=None):
    """Read a pinned batch-end result without allocating its next generation."""
    from skill_baseline_continuation import _read, _run_read
    parent = _run_read(api, root, reference=reference)
    location = reference['path']
    file = api.path(root, location)
    plan = parent['plan']
    inputs = _sealed_run_inputs(api,root,reference,file) if collected is not None else None
    warm = inputs is not None and inputs == base_proof
    result = (_read(api,root,inputs['result']) if warm
              else _verify_supplement_run_result(api, root, file, parent))
    origin = _read(api,root,inputs['origin']) if warm else api.read_json(file.parent / 'run-origin.json')
    if (parent['state'] != 'terminal' or parent['terminal_reason'] not in {'partial', 'pause'}
            or result['status'] != 'partial' or result['git'] != checkout or result['mode'] != 'reuse'
            or origin['candidate_sha256'] != parent['candidate_ref']['candidate_sha256']
            or origin['run_id'] != parent['run_id'] or origin['coverage_request_id'] != plan['coverage_request_id']
            or origin['verification_cycle'] != parent['verification_cycle']
            or current_cycle(api, root, origin['verification_cycle']['id']) != origin['verification_cycle']
            or api.current(root) != parent['predecessor']):
        api.fail('regression-composition-parent-binding')
    if not warm and api.digest(api.wire({k: v for k, v in plan.items() if k != 'coverage_request_id'})) != plan['coverage_request_id']:
        api.fail('regression-composition-parent-binding')
    entries, facts, reader = _retained_preflight_inputs(api, root, parent, origin, result)
    if independent:
        if reference['sha256'] != FRESH_VDD_PARENT:
            api.fail('regression-independent-parent-scope')
        accepted = {key: item for key, item in parent['claims'].items() if item['evidence_state'] == 'passed'}
        if scoped_parent:
            import skill_baseline_evidence as evidence
            with evidence.retained_candidate_views(), evidence.retained_attempt_reader(reader):
                validate_composition_retained(api, root, plan, accepted, origin,
                    coalesce_external_checks=True, ledger_entries=entries, source_facts=facts, scoped_parent_reader=reader)
        else:
            validate_composition_retained(api, root, plan, accepted, origin, coalesce_external_checks=True,
                                          ledger_entries=entries, source_facts=facts)
    else:
        if not warm or location.startswith(COMPOSITION_GENERATIONS+'/'):
            verify_composition_generation(api, root, location, parent, read_attempt=reader)
        _composition_attempts(api, root, parent, location, read_attempt=reader)
    passed = {oid for oid, item in parent['claims'].items() if item['evidence_state'] == 'passed'}
    if set(entries) != passed or not passed <= plan['obligations'].keys():
        api.fail('regression-composition-parent-unsealed-claims')
    if collected is not None:
        if inputs != _sealed_run_inputs(api,root,reference,file):
            api.fail('regression-composition-parent-binding')
        collected.base_proof = inputs
    return parent, origin


def _receipt_inputs(api, obligations, source_runs):
    ids = [obligations] if isinstance(obligations, str) else list(obligations)
    if not ids or len(set(ids)) != len(ids) or (len(ids) > 1 and len(source_runs) != 1):
        api.fail('regression-composition-independent-scope')
    return [(oid, path) for oid in ids for path in source_runs]


def compose_receipts(api, root, parent_ref, oid, source_runs):
    """Project one independent, settled obligation onto a sealed parent. Read only."""
    root = Path(root).resolve()
    checkout = git_state(api, root, require_clean=True)
    parent, origin = _sealed_composition_parent(api, root, parent_ref, checkout)
    additions, claims = _project_receipt_inputs(api, root, checkout, parent, origin,
                                                _receipt_inputs(api, oid, source_runs))
    return {'schema': 'toolchain.regression-composed-receipt-view.v1', 'parent': parent_ref,
            'candidate_ref': parent['candidate_ref'], 'coverage_request_id': parent['plan']['coverage_request_id'],
            'claims': claims, 'passed': sum(c['evidence_state'] == 'passed' for c in claims.values()),
            'sources': additions, 'authorizes': []}


def _prospective_projection(api, root, checkout, parent, record, oid, state):
    """Verify a native pre-dispatch declaration against its actual predecessor."""
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _reference
    native_plan = state['plan']
    if len(native_plan['physical_groups']) != 1:
        api.fail('regression-prospective-source-scope')
    group, = native_plan['physical_groups'].values()
    binding = group['row'][evidence.PROSPECTIVE_DECLARATION]
    previous = binding['parent']
    if (not record or oid != evidence.BUDGET_REPLAY_OBLIGATION or not is_receipt_successor(previous['path'])
            or previous != _reference(api,root,api.path(root,previous['path'])) or group['members'] != [oid]
            or set(native_plan['obligations']) != {oid}):
        api.fail('regression-prospective-source-scope')
    prior = _successor_record(api,root,previous['path'])
    if (prior['parent'] != record['parent'] or any(e['obligation']==oid for e in prior['sources'])
            or not all(e in record['sources'] for e in prior['sources'])):
        api.fail('regression-prospective-parent-mismatch')
    base_group, = (g for g in parent['plan']['physical_groups'].values() if oid in g['members'])
    if base_group['members'] != [oid] or oid in parent['claims'] and parent['claims'][oid]['evidence_state']=='passed':
        api.fail('regression-prospective-source-scope')
    original = {**parent, 'claims':{k:v for k,v in parent['claims'].items() if v['evidence_state']=='passed'},
                'coverage_request_id':parent['plan']['coverage_request_id']}
    expected = evidence.budget_replay_binding(api,previous,record['parent'],original,checkout['head'])
    row = evidence.budget_replay_row(api,base_group['row'],expected)
    contract = evidence.input_contract(api,root,row)
    if (binding != expected or group['row'] != row or not contract['complete']
            or group['input_contract'] != contract or native_plan['obligations'][oid] != {
                **parent['plan']['obligations'][oid], 'input_contract':contract}
            or sorted(state['claims'][oid]['nodes']) != evidence.BUDGET_REPLAY_NODES):
        api.fail('regression-prospective-native-input-mismatch')
    return native_plan


def _project_receipt_inputs(api, root, checkout, parent, origin, inputs, *, successor_record=None, retained_ids=(), retained=None, collected=None):
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _run_read
    plan = parent['plan']
    claims = parent['claims'].copy()
    additions = []
    verified_candidate = False
    catalogs = _PreflightCatalogs(api) if retained_ids else None
    if not inputs:
        api.fail('regression-composition-obligation-outside-parent')
    for oid, location in inputs:
        obligation = plan['obligations'].get(oid)
        if not obligation or not obligation['required']:
            api.fail('regression-composition-obligation-outside-parent')
        groups = [g for g in plan['physical_groups'].values() if oid in g['members']]
        if len(groups) != 1:
            api.fail('regression-composition-independent-scope')
        from skill_regression_s2_frozen_dispatch import matches_path, project
        if matches_path(obligation["selector"],location) and successor_record is not None:
            group, = groups
            submitted = sorted(i for i,p in inputs if p==location)
            if sorted(group["members"]) != submitted or oid in claims:
                api.fail("regression-released-native-scope")
            entry = next(e for e in successor_record['sources'] if e['obligation'] == oid)
            prior = (retained or {}).get(oid)
            if prior is not None and prior['entry'] != entry:
                prior = None
            reader = catalogs if oid in retained_ids else None
            args = (api,root,successor_record["parent"],parent,origin,group,oid,location)
            try:
                item = project(*args,owner_catalogs=reader,prior=prior,entry=entry,collected=collected)
                if reader is not None:
                    reader.verify()
            except _CatalogViewChanged:
                catalogs = None
                item = project(*args,entry=entry,collected=collected)
            claims[oid] = item
            additions.append({"obligation":oid,"run":location,"attempt":item["attempt"],"added":1,
                              "released_native_group":group["group_id"]})
            continue
        state = _run_read(api, root, location)
        source_claim = state['claims'].get(oid, {})
        verification_plan, verification_origin = plan, origin
        if any('prospective_declaration' in g['row'] for g in state['plan']['physical_groups'].values()):
            verification_plan = _prospective_projection(api,root,checkout,parent,successor_record,oid,state)
            # Project against the actual native request carrying the new declaration.
            # The original coverage ID and all original obligation contracts stay sealed.
            verification_origin = None
            obligation = verification_plan['obligations'][oid]
            for producer,_ in readonly_evidence_roots(api,root,plan.get('reuse_evidence_roots',[])):
                guard_related_root(api,root,producer,obligation,selected_source=root)
        if (state['run_id'] == parent['run_id'] or state['verification_cycle'] != parent['verification_cycle']
                or source_claim.get('input_contract_sha256') != api.digest(api.wire(obligation['input_contract']))):
            api.fail('regression-composition-independent-cycle-or-input-mismatch')
        if not verified_candidate:
            if evidence.read_candidate(api, root, parent['candidate_ref']) != api.candidate(root, plan['consumers']):
                api.fail('regression-composition-candidate-drift')
            verified_candidate = True
        group = groups[0]
        if len(group['members']) > 1:
            submitted = sorted(i for i, path in inputs if path == location)
            if (submitted != sorted(group['members']) or not group['input_contract']['complete']
                    or state['candidate_ref'] != parent['candidate_ref']):
                api.fail('regression-composition-independent-scope')
            source = _supplement_observation(api, root, location, oid, 'passed', shared_group=group)
        else:
            source = _supplement_observation(api, root, location, oid, 'passed')
        identity = source['identity']
        if (source['git'] != checkout or source['run_id'] != state['run_id']
                or source['cycle'] != parent['verification_cycle'] or source['attempt'] != source_claim['attempt']
                or source['input_contract_sha256'] != source_claim['input_contract_sha256']
                or identity['actual_owner'] != groups[0]['row']['actual_owner']
                or any(identity[k] != obligation[k] for k in ('obligation_id', 'target_id', 'consumer', 'selector'))):
            api.fail('regression-composition-independent-candidate-or-scope')
        reference = source['attempt']
        item = evidence.claim(api, root, verification_plan, obligation, reference, current_run=verification_origin, live=False)
        if (item['evidence_state'] != 'passed' or item['origin'] != 'reused'
                or item['nodes'] != source_claim['nodes'] or item['phase_count'] != source_claim['phase_count']):
            api.fail('regression-composition-independent-coverage')
        validate_composition_retained(api, root, verification_plan, {oid: item}, verification_origin)
        previous = claims.get(oid)
        if previous is not None and (previous['evidence_state'] != 'passed' or previous['attempt'] != reference):
            api.fail('regression-composition-existing-claim-conflict')
        if previous is None:
            claims[oid] = item
        additions.append({'obligation': oid, 'run': location, 'attempt': reference, 'added': int(previous is None)})
        if verification_plan is not plan:
            additions[-1]['prospective_coverage_request_id'] = verification_plan['coverage_request_id']
    return additions, claims


RECEIPT_SUCCESSORS = 'logs/skill-regression-receipt-successors'
RECEIPT_SUCCESSOR = 'toolchain.regression-receipt-successor.v1'


def is_receipt_successor(location):
    return bool(isinstance(location, str) and re.fullmatch(
        RECEIPT_SUCCESSORS + r'/[0-9a-f]{64}/successor\.json', location))


def _successor_record(api, root, location):
    if not is_receipt_successor(location):
        api.fail('regression-receipt-successor-location')
    record = api.read_json(api.path(root, location))
    if (record.get('schema') != RECEIPT_SUCCESSOR or set(record) != {'schema','parent','sources'}
            or api.digest(api.wire(record)) != location.split('/')[-2]
            or is_receipt_successor(record['parent']['path'])):
        api.fail('regression-receipt-successor-binding')
    return record


def _independent_source_entry(api, parent_ref, member, file):
    from skill_baseline_continuation import _reference, _run_read
    if parent_ref['sha256'] != FRESH_VDD_PARENT or member != FRESH_VDD_OID:
        api.fail('regression-independent-obligation-scope')
    producer = Path(__file__).resolve().parents[1]
    location = file.relative_to(producer).as_posix()
    reference = _reference(api, producer, api.path(producer, location))
    state = _run_read(api, producer, reference=reference)
    if set(state['claims']) != {member}:
        api.fail('regression-independent-source-scope')
    source = {'schema': EXTERNAL_REFERENCE, 'source_root': str(producer), 'reference': reference}
    attempt = {**source, 'reference': state['claims'][member]['attempt']}
    return {'obligation': member, 'source': source, 'attempt': attempt}


def _startup_without_checkout(api, runtime, root):
    """Keep all startup values; remove only the known native scripts prefix and owned cache path."""
    environment = dict(runtime['startup_environment'])
    parts = environment['PYTHONPATH'].split(os.pathsep)
    if Path(parts[0]) != root / 'scripts':
        api.fail('regression-independent-startup-changed')
    environment['PYTHONPATH'] = parts[1:]
    return {**{k:v for k,v in runtime.items() if k not in {'startup_environment','pycache_prefix'}},
            'startup_environment':environment}


def _verify_independent_startup(api, root, parent, producer, native):
    from skill_baseline_continuation import _read
    import skill_baseline_evidence as evidence
    runtime = _read(api, producer, native['artifacts']['case-report.json'])['runtime']
    if runtime['no_site'] or runtime['executable'] != native['binding']['executable']:
        api.fail('regression-independent-startup-changed')
    actual = _startup_without_checkout(api, runtime, producer)
    for claim in parent['claims'].values():
        if claim['evidence_state'] != 'passed' or claim['origin'] != 'fresh':
            continue
        witness = evidence.verify_attempt(api, root, claim['attempt'])
        if witness['binding'].get('execution_profile',{}).get('execution_mode'):
            continue
        prior = _read(api, root, witness['artifacts']['case-report.json'])['runtime']
        if _startup_without_checkout(api, prior, root) == actual:
            return
    api.fail('regression-independent-startup-changed')


def _independent_vdd_claim(api, root, checkout, parent, entry):
    """Read the new producer on its own terms; the accepted ledger stays at its original root."""
    from skill_baseline_continuation import _read, _run_read
    import skill_baseline_evidence as evidence
    oid = entry['obligation']
    producer, reference = original_reference(api, root, entry['source'])
    # Installing a reader cannot make its directory an additional issuer.
    if (producer != FRESH_VDD_PRODUCER.resolve()
            or git_state(api, producer, require_clean=True)['head'] != FRESH_VDD_HEAD):
        api.fail('regression-independent-producer-drift')
    if (producer == root or oid != FRESH_VDD_OID
            or parent['claims'].get(oid, {}).get('evidence_state') == 'passed'):
        api.fail('regression-independent-obligation-scope')
    state = _run_read(api, producer, reference=reference)
    plan = state['plan']
    if (set(plan['obligations']) != {oid} or len(plan['physical_groups']) != 1
            or plan['consumers'] != ['vdd'] or len(state['attempts']) != 1 or plan.get('reuse_evidence_roots')
            or plan.get('admission_supplement') or state['verification_cycle'] == parent['verification_cycle']):
        api.fail('regression-independent-source-scope')
    receipt = _supplement_observation(api, producer, reference['path'], oid, 'passed')
    group, = plan['physical_groups'].values()
    base, = (g for g in parent['plan']['physical_groups'].values() if oid in g['members'])
    if (group['members'] != [oid] or base['members'] != [oid] or group['selector'] != FRESH_VDD_SELECTOR
            or receipt['git'] != git_state(api, producer, require_clean=True)
            or receipt['candidate_sha256'] == parent['candidate_ref']['candidate_sha256']
            or any(receipt['identity'][key] != parent['plan']['obligations'][oid][key]
                   for key in ('obligation_id','consumer','target_id','selector','actual_owner'))):
        api.fail('regression-independent-obligation-scope')
    _impact_git(api, producer, 'merge-base', '--is-ancestor', checkout['head'], receipt['git']['head'])
    changed = set(_impact_git(api, producer, 'diff', '--name-only', checkout['head'], receipt['git']['head']).decode().splitlines())
    if not changed <= {api.POLICY, 'scripts/skill_regression_modes.py', 'scripts/skill_regression_orchestrator.py'}:
        api.fail('regression-independent-test-input-changed')
    native = evidence.verify_attempt(api, producer, receipt['attempt'])
    binding = native['binding']
    old_contract = base['input_contract']
    contract = group['input_contract']
    declared = contract['declaration']
    if (binding.get('admission_supplement') or binding.get('execution_profile',{}).get('execution_mode')
            or base['row']['environment_profile'].get('execution_mode') or group['row']['environment_profile'].get('execution_mode')
            or any(old_contract.get(k) != contract.get(k) for k in ('execution_recipe','cases','pytest_configuration','collector_semantics'))
            or any(old_contract['environment'].get(k) != contract['environment'].get(k)
                   for k in ('platform','python','executable','executable_sha256','flags'))
            or any(p in changed for key in ('implementation','fixtures','assertion_sources','configuration','data','dynamic_inputs','collector_rules')
                   for p in declared.get(key,[]))):
        api.fail('regression-independent-test-input-changed')
    original_policy = api.read_json(api.path(root, api.POLICY))
    current_policy = api.read_json(api.path(producer, api.POLICY))
    old_row, = (r for r in original_policy['catalog']['targets'] if r['selector'] == FRESH_VDD_SELECTOR)
    new_row, = (r for r in current_policy['catalog']['targets'] if r['selector'] == FRESH_VDD_SELECTOR)
    for key in ('dependency_contract','environment_profile'):
        new_row[key] = old_row[key]
    if original_policy != current_policy:
        api.fail('regression-independent-test-input-changed')
    _verify_independent_startup(api, root, parent, producer, native)
    start = _read(api, producer, native['artifacts']['budget-start.json'])
    end = _read(api, producer, native['artifacts']['budget-end.json'])
    if (start['prior'] != {'spent':0,'failures':0} or not 0 < start['active_attempt']['reserved_seconds'] <= 1800
            or end != {'spent':receipt['budget']['spent'],'failures':0}
            or not 0 < end['spent'] <= start['active_attempt']['reserved_seconds']):
        api.fail('regression-independent-budget-unsettled')
    item = state['claims'][oid]
    if (state['attempts'] != [receipt['attempt']] or entry['attempt'] != {**entry['source'], 'reference':receipt['attempt']}
            or any(set(c['nodes']).intersection(item['nodes']) for c in parent['claims'].values()
                   if c['evidence_state'] == 'passed')):
        api.fail('regression-independent-receipt-mismatch')
    return {**item, 'origin':'reused','attempt':entry['attempt'],'references':[entry['attempt']],
            'historical_evidence_root':str(producer)}


def independent_materialized_claim(api, root, value, current_run, oid, item):
    """Reopen the exact projected source when the full coverage proof is assembled or verified."""
    from skill_baseline_continuation import _reference, _run_read
    proof = value['receipt_successor']
    if oid != FRESH_VDD_OID or not is_receipt_successor(proof['path']):
        api.fail('regression-independent-materialization-scope')
    if proof != _reference(api, root, api.path(root, proof['path'])):
        api.fail('regression-receipt-successor-binding')
    record = _successor_record(api, root, proof['path'])
    if record['parent']['sha256'] != FRESH_VDD_PARENT:
        api.fail('regression-independent-parent-scope')
    parent = _run_read(api, root, reference=record['parent'])
    file = api.path(root, record['parent']['path'])
    result = _verify_supplement_run_result(api, root, file, parent)
    if (value['plan'] != parent['plan'] or value['candidate_sha256'] != parent['candidate_ref']['candidate_sha256']
            or current_run != api.read_json(file.parent/'run-origin.json')):
        api.fail('regression-independent-parent-scope')
    entries = [e for e in record['sources'] if e['obligation'] == oid]
    if len(entries) != 1 or entries[0]['attempt'] != item['attempt']:
        api.fail('regression-independent-source-scope')
    return _independent_vdd_claim(api, root, result['git'], parent, entries[0])


def _evaluate_successor(api, root, record, *, scoped_parent=False, retained_sources=(), retained=None, collected=None, base_proof=None):
    from skill_regression_original_reader import needs_original_reader, original_reader_session
    with original_reader_session() as session:
        if needs_original_reader(api,root,record):
            session.load(api,root)
        return _evaluate_verified_successor(api,root,record,scoped_parent=scoped_parent,retained_sources=retained_sources,
                                            retained=retained,collected=collected,base_proof=base_proof)


def _evaluate_verified_successor(api, root, record, *, scoped_parent, retained_sources, retained, collected, base_proof):
    if retained_sources or collected is not None:
        import skill_baseline_evidence as evidence
        originals = [row['attempt'] for row in (record['sources'] if collected is not None else retained_sources)]
        trusted = [v['entry']['attempt'] for v in (retained or {}).values()]
        with evidence.retained_candidate_views(), evidence.intake_originals(root, originals, authenticated=trusted, transaction=getattr(collected, 'transaction', None)):
            return _evaluate_successor_record(api, root, record, scoped_parent=scoped_parent, retained_ids={row['obligation'] for row in retained_sources}, retained=retained, collected=collected, base_proof=base_proof)
    return _evaluate_successor_record(api, root, record, scoped_parent=scoped_parent, collected=collected, base_proof=base_proof)


def _evaluate_successor_record(api, root, record, *, scoped_parent=False, retained_ids=(), retained=None, collected=None, base_proof=None):
    from skill_baseline_continuation import _reference
    checkout = git_state(api, root, require_clean=True)
    base = record['parent']
    independent = [e for e in record['sources'] if e['source'].get('schema') == EXTERNAL_REFERENCE]
    local = [e for e in record['sources'] if e not in independent]
    order = [entry['obligation'] for entry in record['sources']]
    if len(independent) > 1 or order != sorted(set(order)) or not order:
        api.fail('regression-receipt-successor-duplicate')
    parent, origin = _sealed_composition_parent(api, root, base, checkout, independent=bool(independent), scoped_parent=scoped_parent,
                                               base_proof=base_proof, collected=collected)
    from skill_regression_s2_frozen_dispatch import fresh_path
    inputs = []
    physical = getattr(collected, 'transaction', None)
    shared = {g['selector'] for g in parent['plan']['physical_groups'].values() if len(g['members']) > 1} if physical else set()
    for entry in local:
        run = entry['source']
        obligation = parent['plan']['obligations'].get(entry['obligation'], {})
        selector = obligation.get('selector')
        share_run = selector in shared and fresh_path(selector) == run['path']
        # A pinned RUN read authenticates the very bytes that are parsed.
        # Reuse it in projection, including for a second physical-group member.
        if share_run and set(run) == {'path','sha256'}:
            try:
                physical.load_run(run)
            except ValueError as error:
                if str(error) == 'SKILL_ADMISSION:frozen-reference-changed':
                    api.fail('regression-receipt-source-changed')
                raise
        elif run != _reference(api, root, api.path(root, run['path'])):
            api.fail('regression-receipt-source-changed')
        inputs.append((entry['obligation'], run['path']))
    claims = dict(parent['claims'])
    additions = []
    if inputs:
        additions, claims = _project_receipt_inputs(api, root, checkout, parent, origin, inputs, successor_record=record, retained_ids=retained_ids, retained=retained, collected=collected)
        if any(entry['attempt'] != added['attempt'] or not added['added']
               for entry, added in zip(local, additions)):
            api.fail('regression-receipt-successor-delta')
    if independent:
        entry, = independent
        item = _independent_vdd_claim(api, root, checkout, parent, entry)
        for other in additions:
            if set(claims[other['obligation']]['nodes']).intersection(item['nodes']):
                api.fail('regression-independent-receipt-mismatch')
        claims[entry['obligation']] = item
    for row in (r for r in additions if "released_native_group" in r):
        members = parent["plan"]["physical_groups"][row["released_native_group"]]["members"]
        protected = {node for k,c in claims.items() if k not in members and c["evidence_state"]=="passed" for node in c["nodes"]}
        if protected.intersection(claims[row["obligation"]]["nodes"]):
            api.fail("regression-released-native-accepted-overlap")
    # The single-selector pilot can only add disjoint coverage. Repeat the
    # pre-dispatch intersection check against the independently verified claims.
    for pilot_oid in (a['obligation'] for a in additions if 'prospective_coverage_request_id' in a):
        protected = {node for key, claim in claims.items() if key != pilot_oid for node in claim['nodes']}
        if protected.intersection(claims[pilot_oid]['nodes']):
            api.fail('regression-prospective-node-scope')
    required = {oid for oid, ob in parent['plan']['obligations'].items() if ob['required']}
    missing = sorted(oid for oid in required if claims.get(oid, {}).get('evidence_state') != 'passed')
    return {'schema': RECEIPT_SUCCESSOR, 'parent': base, 'candidate_ref': parent['candidate_ref'],
            'predecessor': parent['predecessor'], 'plan': parent['plan'], 'claims': claims,
            'coverage_request_id': origin['coverage_request_id'], 'sources': record['sources'],
            'passed': len(required) - len(missing), 'required': len(required), 'missing': missing,
            'qualification': 'incomplete' if missing else 'ready-for-review', 'authorizes': []}


def read_receipt_successor(api, root, location):
    return _evaluate_successor(api, root, _successor_record(api, root, location))


def save_receipt_successor(api, root, parent_ref, oid, source_runs, *, scoped_parent=False, retained_intake=False, retention=None):
    """Seal references only. Reopening the record repeats the native proof checks."""
    import tempfile
    from skill_baseline_continuation import _reference
    root = Path(root).resolve()
    original = parent_ref
    retained_sources = ()
    sources = {}
    if is_receipt_successor(parent_ref['path']):
        if _reference(api, root, api.path(root, parent_ref['path'])) != parent_ref:
            api.fail('regression-receipt-successor-binding')
        prior = _successor_record(api, root, parent_ref['path'])
        original = prior['parent']
        if retained_intake or retention is not None:
            retained_sources = prior['sources']
        sources = {entry['obligation']:entry for entry in prior['sources']}
    from skill_baseline_continuation import _run_read
    submitted_runs = {}
    for member, path in _receipt_inputs(api, oid, source_runs):
        if Path(path).is_absolute():
            entry = _independent_source_entry(api, original, member, Path(path))
        else:
            if path not in submitted_runs:
                run = _reference(api, root, api.path(root, path))
                submitted_runs[path] = run, _run_read(api, root, reference=run)
            run, state = submitted_runs[path]
            from skill_regression_s2_frozen_dispatch import shared_claim
            source = state["claims"].get(member)
            if source is None:
                source = shared_claim(path,state,member)
            if source is None:
                api.fail("regression-composition-independent-scope")
            entry = {'obligation':member, 'source':run, 'attempt':source['attempt']}
        if member in sources and sources[member] != entry:
            api.fail('regression-composition-existing-claim-conflict')
        sources[member] = entry
    record = {'schema':RECEIPT_SUCCESSOR, 'parent':original,
              'sources':[sources[key] for key in sorted(sources)]}
    journal = getattr(retention, 'admission_journal', None)

    def check_committed_head():
        if journal is not None and api.read_json(journal)['head'] != parent_ref:
            api.fail('regression-released-native-stale-head')

    check_committed_head()
    prior_proofs = retention.read(api,root,parent_ref) if retention is not None else {}
    # A changed discovery checkout discards this evaluation and its unpublished proofs.
    local = journal is not None and retention.local_checkpoint()
    if prior_proofs:
        reads = [(_HitDiscoveryView(), local), (None, False)]
    elif journal is not None:
        reads = [(None, True), (None, False)]
    else:
        reads = [(None, False)]
    for view, share_physical in reads:
        collected = None
        if retention is not None:
            from skill_regression_receipt_retention import CollectedSources, ReceiptTransaction
            collected = CollectedSources()
            collected.discovery_view = view
            collected.transaction = ReceiptTransaction(api, root) if share_physical else None
            collected.previous_base = retention.base_proof if local and prior_proofs else None
        state = _evaluate_successor(api, root, record, scoped_parent=scoped_parent, retained_sources=retained_sources,
                                    retained=prior_proofs, collected=collected, base_proof=retention.base_proof if retention is not None else None)
        location = RECEIPT_SUCCESSORS + '/' + api.digest(api.wire(record)) + '/successor.json'
        destination = api.path(root, location, exists=False).parent
        result = api.read_json(api.path(root, original['path']).parent.parent / 'orchestration-result.json')
        descriptor = {'schema':RESULT, 'mode':'reuse', 'git':result['git'], 'plan_id':result['plan_id'],
                      'run':location, 'status':'partial' if state['missing'] else 'review-required', 'authorizes':[]}
        files = {'successor.json':api.wire(record), 'orchestration-result.json':api.wire(descriptor)}
        destination.parent.mkdir(parents=True, exist_ok=True)
        def current_inputs():
            transaction = getattr(collected, 'transaction', None)
            valid = ((view is None or view.current(api, root))
                     and (transaction is None or transaction.current(collected)))
            check_committed_head()
            return valid

        if not destination.exists():
            with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
                staged = Path(temp) / 'sealed'
                staged.mkdir()
                for name, raw in files.items():
                    with (staged / name).open('xb') as stream:
                        stream.write(raw)
                        stream.flush()
                        os.fsync(stream.fileno())
                if not current_inputs():
                    continue
                try:
                    staged.rename(destination)
                except OSError:
                    if not destination.is_dir():
                        raise
        elif not current_inputs():
            continue
        break
    for name, raw in files.items():
        file = api.path(root, (destination / name).relative_to(root).as_posix())
        if file.read_bytes() != raw:
            api.fail('regression-receipt-successor-conflict')
    head = _reference(api, root, destination/'successor.json')
    if retention is not None:
        try:
            retention.publish(api,root,parent_ref,head,collected)
        except (OSError,ValueError) as error:
            # The canonical record was published and checked above. A missing
            # hint cannot invalidate that receipt or authorize the next one.
            retention.ack = None
            retention.publication_error = str(error)
    return {'status':'sealed-successor', 'run':head,
            'result':_reference(api, root, destination/'orchestration-result.json'),
            'passed':state['passed'], 'required':state['required'], 'authorizes':[]}


def _compose_receipt_command(argv):
    import argparse
    import skill_baseline as api
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--parent-run', required=True)
    parser.add_argument('--parent-sha256', required=True)
    parser.add_argument('--obligation', required=True, action='append')
    parser.add_argument('--source-run', action='append', required=True)
    parser.add_argument('--save-successor', action='store_true')
    options = parser.parse_args(argv)
    parent = {'path': options.parent_run, 'sha256': options.parent_sha256}
    try:
        operation = save_receipt_successor if options.save_successor else compose_receipts
        value = operation(api, options.root, parent, options.obligation, options.source_run)
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(json.dumps({'status': 'blocked', 'reason': str(error), 'authorizes': []}))
        return 1
    print(json.dumps(value, ensure_ascii=True, sort_keys=True))
    return 0


def main():
    # Retain canonical owner ancestry and Python options in a standalone call.
    argv=sys.argv[1:]
    if argv[:2]==["run","--released-parent"]:
        import argparse
        import skill_baseline as api
        from skill_regression_s2_frozen_dispatch import dispatch
        parser=argparse.ArgumentParser(allow_abbrev=False)
        parser.add_argument("--released-parent",required=True)
        parser.add_argument("--parent-sha256",required=True)
        parser.add_argument("--target",required=True)
        parser.add_argument("--restart-failed",action="store_true")
        opts=parser.parse_args(argv[1:])
        return dispatch(api,Path.cwd().resolve(),{"path":opts.released_parent,"sha256":opts.parent_sha256},opts.target,
                        restart_failed=opts.restart_failed)
    if argv and argv[0]=='compose-receipt':return _compose_receipt_command(argv[1:])
    if argv and argv[0]=='verify-supplement':return _supplement_command(argv[1:])
    if not argv or argv[0] not in {'plan','run','review'}:raise SystemExit('Use plan, run, review or verify-supplement')
    impact=None
    supplement=None
    flags={arg.split('=',1)[0] for arg in argv[1:]}
    start=None
    if flags & {'--start-obligation','--expected-plan-id','--retain-from-plan'}:
        import argparse
        options=argparse.ArgumentParser(add_help=False,allow_abbrev=False)
        options.add_argument('--start-obligation',action='append',required=True)
        options.add_argument('--expected-plan-id',required=argv[0]=='run')
        options.add_argument('--retain-from-plan',action='append',type=Path,
                             help='Require the original receipts from this same-checkout reuse plan at scoped start.')
        preview=argv[0]=='plan' and '--retain-from-plan' in flags and '--expected-plan-id' not in flags
        if ((argv[0]!='run' and not preview) or flags & {'--parent-root','--parent-run','--obligation','--resume-from'}
                or '--retain-from-plan' in flags and '--target' not in flags):
            options.error('Scoped start requires a new reuse composition')
        start,remaining=options.parse_known_args(argv[1:])
        argv=[argv[0],*remaining]
    if flags & {'--parent-root','--parent-run','--current-run','--obligation'}:
        parser = _supplement_options('skill_regression_orchestrator.py '+argv[0],
            add_help=False,dispatch=argv[0]=='run')
        if argv[0] not in {'plan','run'} or '--case-impact-from' in flags:
            parser.error('Supplement options require plan or run without --case-impact-from')
        if argv[0]=='run' and '--current-run' in flags:
            parser.error('A supplement run must produce its own current receipt')
        supplement, remaining = parser.parse_known_args(argv[1:])
        argv = [argv[0], *remaining]
    if '--case-impact-from' in flags:
        import argparse
        options=argparse.ArgumentParser(add_help=False,allow_abbrev=False)
        options.add_argument('--case-impact-from',type=Path)
        impact,remaining=options.parse_known_args(argv[1:])
        if argv[0]!='plan' or not any(arg.split('=',1)[0]=='--target' for arg in remaining):
            options.error('--case-impact-from requires plan and explicit catalog targets')
        argv=[argv[0],*remaining]
    if argv[0] in {'plan','run'}:
        requested=[argv[i+1] if part=='--mode' and i+1<len(argv) else part.split('=',1)[1]
            for i,part in enumerate(argv) if (part=='--mode' and i+1<len(argv)) or part.startswith('--mode=')]
        if any(mode!='reuse' for mode in requested):raise SystemExit('Use the canonical clean entry for clean execution')
        if not requested:argv += ['--mode','reuse']
    options=[part for key,value in sys._xoptions.items()
        for part in ('-X',key if value is True else key+'='+str(value))]
    command=[sys.executable,'-B',*options,str(Path(__file__).with_name('skill_baseline.py')),
        'orchestrate-'+argv[0],*argv[1:]]
    if impact:return _impact_command(command,impact.case_impact_from)
    if supplement and argv[0]=='plan':return _supplement_plan_command(command,supplement)
    if supplement:
        options=json.dumps({k:v for k,v in vars(supplement).items() if v is not None},sort_keys=True)
        return subprocess.run(command,shell=False,env={**os.environ,ADMISSION_SUPPLEMENT_OPTION:options}).returncode
    if start:
        binding={'obligations':start.start_obligation}
        if start.expected_plan_id is not None:
            binding['plan_id']=start.expected_plan_id
        if start.retain_from_plan:
            binding['retained_plans']=[str(path.resolve()) for path in start.retain_from_plan]
        options=json.dumps(binding,sort_keys=True)
        return subprocess.run(command,shell=False,env={**os.environ,COMPOSITION_START_OPTION:options}).returncode
    return subprocess.run(command,shell=False).returncode


if __name__=='__main__':raise SystemExit(main())
