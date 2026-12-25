"""Single fresh native dispatch for the two stopped-owner scopes on the original checkout."""
import json
from contextvars import ContextVar
from pathlib import Path
import subprocess
import sys

from skill_regression_s2_stopped_scope import CONTINUATION, DESTINATION, SELECTOR, UNSTARTED, SETTLED, VALIDATOR
from skill_regression_scheduler_017 import SELECTOR as SCHEDULER, MEMBERS as SCHEDULER_MEMBERS

PARENT = "860a367822ed263b520b78fd843b2de04e78de5ec70ac4fdd09a5ebb15092a90"
LOOP = "scripts/tests/test_i07_native_bridge_review_loop3.py"
SCOPES = {
    SCHEDULER: ("vdd", "s2-e9522-scheduler-017-fresh-01"),
    SELECTOR: ("all", "s2-e9522-ch456-fresh-01"),
    VALIDATOR: ("all","s2-e9522-validator-fresh-01"),
    LOOP: ("vdd", "s2-e9522-loop3-fresh-01"),
    **{s:("vdd" if len(m)>1 else "all","s2-e9522-closed-"+m[0][11:23]) for s,m in SETTLED.items()},
    **{selector:("all","s2-e9522-unused-"+oid[11:23]) for selector,oid in UNSTARTED.items()},
}


def fresh_path(selector):
    if selector in SCOPES:
        return "logs/"+SCOPES[selector][1]+"/native/run.json"


_STOPPED_SLOT = ContextVar('settled-failed-single-slot',default=None)


def _retry_path(selector):
    if selector in SCOPES:
        return "logs/"+SCOPES[selector][1]+"-retry/native/run.json"


def matches_path(selector,path):
    return selector in SCOPES and path in (fresh_path(selector),_retry_path(selector))


def _settled_failure(api,root,selector):
    """Account for the previous execution. It supplies no inputs, budget or claims to the new one."""
    import skill_baseline_evidence as evidence
    import skill_regression_orchestrator as orch
    from skill_baseline_continuation import _bank_path,_lineage_path,_owned_terminal_facts,_read,_reference,_run_read
    location=fresh_path(selector)
    file=api.path(root,location)
    state=_run_read(api,root,location)
    cycle=state['verification_cycle']
    if (root!=DESTINATION or state['state']!='terminal' or state['terminal_reason']!='partial'
            or len(state['claims'])!=1 or len(state['attempts'])!=1
            or cycle['id']!=SCOPES[selector][1] or orch.current_cycle(api,root,cycle['id'])!=cycle
            or _owned_terminal_facts(api,root,file.parent)!={'state':'cleanup-confirmed','raw_requests':1,'processes_started':1}):
        api.fail('regression-released-native-prior-not-settled-failure')
    oid,item=next(iter(state['claims'].items()))
    group,=state['plan']['physical_groups'].values()
    ref,=state['attempts']
    if (group['selector']!=selector or group['members']!=[oid] or item['evidence_state']=='passed'
            or item['attempt']!=ref):
        api.fail('regression-released-native-prior-not-settled-failure')
    attempt=evidence.verify_attempt(api,root,ref)
    key,=attempt['budget_keys'].values()
    end=_read(api,root,attempt['artifacts']['budget-end.json'])
    exit_record=_read(api,root,attempt['artifacts']['exit.json'])
    tid=group['row']['target_id']
    lineage=_reference(api,root,_lineage_path(api,root,tid,cycle))
    history=_read(api,root,lineage)
    if (exit_record.get('cleanup')!='confirmed' or exit_record.get('reader_complete') is not True
            or set(end)!={'spent','failures'} or api.read_json(_bank_path(api,root,key))!=end
            or history['banks']!=[key] or [a['reference'] for a in history['attempts']]!=[ref]):
        api.fail('regression-released-native-prior-not-settled-failure')
    return {'root':str(root),'cycle':cycle,'target_id':tid,'bank_key':key,'lineage':lineage}


def shared_claim(path, state, member):
    for selector, members in (*SETTLED.items(), (SCHEDULER, SCHEDULER_MEMBERS)):
        if len(members)==2 and member in members and matches_path(selector,path) and len(state["claims"])==1:
            actual, item = next(iter(state["claims"].items()))
            if actual in members and state["plan"]["obligations"][actual]["selector"]==selector:
                return item
    if matches_path(LOOP,path) and len(state["claims"])==1:
        return next(iter(state["claims"].values()))


def check_group(api, root, base_ref, parent, group):
    if (root != DESTINATION or base_ref["sha256"] != PARENT or group["selector"] not in SCOPES
            or not group["input_contract"]["complete"] or not group["members"]):
        api.fail("regression-released-native-scope")
    if group["selector"] == SCHEDULER:
        from skill_regression_scheduler_017 import OWNER, require_archive
        if (group["members"] != SCHEDULER_MEMBERS
                or api.digest(api.wire(group["input_contract"])) !=
                "4c019d7e81c99b7df2aa32542717a401b85e21c18fcce97b68e1a99684aebd4c"):
            api.fail("regression-released-native-scope")
        require_archive(api, OWNER)


def guard_sources(api, root, parent, group, *, owner_catalogs=None, discovery_view=None):
    import skill_regression_orchestrator as orch
    for member in group["members"]:
        obligation=parent["plan"]["obligations"][member]
        orch.guard_reuse_history(api,root,obligation,owner_catalogs=owner_catalogs)
        for source,_ in orch.readonly_evidence_roots(api,root,parent["plan"].get("reuse_evidence_roots",[]),
                                                     discovery_view=discovery_view):
            orch.guard_related_root(api,root,source,obligation,owner_catalogs=owner_catalogs)


def retained_head(api, root, reference):
    """Reopen content-addressed native references; the previous official count is preserved."""
    from skill_baseline_continuation import _reference, _run_read
    import skill_regression_orchestrator as orch
    if _reference(api,root,api.path(root,reference["path"]))!=reference:
        api.fail("regression-receipt-successor-binding")
    record=(orch._successor_record(api,root,reference["path"]) if orch.is_receipt_successor(reference["path"])
            else {"parent":reference,"sources":[]})
    base=_run_read(api,root,reference=record["parent"])
    paid={k:v for k,v in base["claims"].items() if v["evidence_state"]=="passed"}
    for row in record["sources"]:
        source,ref=orch.original_reference(api,root,row["source"])
        old=_run_read(api,source,reference=ref)
        item=old["claims"].get(row["obligation"])
        if item is None:
            item=shared_claim(str(ref["path"]),old,row["obligation"])
        _,attempt=orch.original_reference(api,root,row["attempt"])
        if item is None or item["evidence_state"]!="passed" or item["attempt"]!=attempt:
            api.fail("regression-released-native-parent-claim")
        paid[row["obligation"]]=item
    # Refuse stale or divergent heads. Every sealed successor for this parent
    # must be contained in the exact predecessor passed to this dispatch.
    for file in (root/orch.RECEIPT_SUCCESSORS).glob("*/successor.json"):
        other=orch._successor_record(api,root,file.relative_to(root).as_posix())
        if other["parent"]==record["parent"] and any(r not in record["sources"] for r in other["sources"]):
            api.fail("regression-released-native-stale-head")
    return record["parent"],base,paid


def select_one(api, root, reference, selector):
    import skill_regression_orchestrator as orch
    base,parent,paid=retained_head(api,root,reference)
    groups=[g for g in parent["plan"]["physical_groups"].values() if g["selector"]==selector]
    if len(groups)!=1:
        api.fail("regression-released-native-scope")
    group,=groups
    check_group(api,root,base,parent,group)
    if set(group["members"]) & paid.keys():
        api.fail("regression-released-native-already-accepted")
    _,gap=orch._admission_gap_selection(api,root,parent["plan"]["consumers"],parent,paid,preview=True)
    if group["group_id"] not in gap["selected_groups"]:
        api.fail(gap["blocked_groups"].get(group["group_id"],{}).get("reason","regression-released-native-scope"))
    guard_sources(api,root,parent,group)
    proposed=orch.plan(api,root,parent["plan"]["consumers"],[selector],mode="reuse",workers=1,batch=False,
                       cycle=parent["verification_cycle"]["id"],evidence_roots=parent["plan"].get("reuse_evidence_roots",[]))
    if (set(proposed["actions"])!=set(group["members"])
            or any(a["action"]!="execute" for a in proposed["actions"].values())):
        api.fail("regression-released-native-not-dispatchable")
    return group


def dispatch(api, root, reference, selector, *, restart_failed=False):
    from skill_regression_modes import git_state
    stopped=_settled_failure(api,root,selector) if restart_failed else None
    token=_STOPPED_SLOT.set(stopped)
    try:
        group=select_one(api,root,reference,selector)
    finally:
        _STOPPED_SLOT.reset(token)
    skill,cycle=SCOPES[selector]
    if restart_failed:
        cycle+='-retry'
    out="logs/"+cycle
    if (root/out).exists() or (root/"logs/skill-regression-cycles"/cycle).exists():
        api.fail("regression-released-native-prior-dispatch")
    command=[sys.executable,"-X","utf8","-B",str(root/"scripts/skill_baseline.py")]
    flags=["--skill",skill,"--mode","clean","--workers","1","--no-batch","--target",selector]
    proposed=json.loads(subprocess.check_output(command+["orchestrate-plan"]+flags,cwd=root))
    coverage=proposed["coverage"]
    if len(coverage["physical_groups"])!=1 or len(coverage["batches"])!=1:
        api.fail("regression-released-native-dispatch-count")
    child,=coverage["physical_groups"].values()
    if (len(child["members"])!=1 or not set(child["members"])<=set(group["members"])
            or list(proposed["actions"].values())[0]["action"]!="execute"
            or child["selector"]!=selector or child["input_contract"]!=group["input_contract"]
            or proposed["git"]!=git_state(api,root,require_clean=True)):
        api.fail("regression-released-native-inputs")
    args=command+["orchestrate-run"]+flags+["--new-cycle",cycle,"--out",out]
    gate={"controller":git_state(api,Path(__file__).resolve().parents[1],require_clean=True),
          "parent":reference,"selector":selector,"native_plan_id":proposed["plan_id"],"argv":args}
    # An exclusive durable start marker makes a concurrent or interrupted call
    # fail closed before a second entry into the real, unchanged launcher.
    gate_file=root/(out+".launch.json")
    with gate_file.open("xb") as stream:
        stream.write(api.wire(gate))
        stream.flush()
        import os
        os.fsync(stream.fileno())
    return subprocess.run(args,cwd=root,check=False).returncode


def _current_observation(api, root, state, location, actual, previous, inputs, transaction=None, *, physical=None):
    """Refresh a previously authenticated one-attempt result against live state."""
    import skill_baseline_evidence as evidence
    import skill_regression_orchestrator as orch
    from skill_baseline_continuation import _lineage_path, _read, _reference, verify_lineage_claim

    source = previous['observation']
    item = state['claims'][actual]
    ref = item['attempt']
    if ref != source['attempt'] or ref != previous['entry']['attempt']:
        return None
    native = physical.native(ref) if physical else orch._retained_native(api,root,ref)
    if native is None:
        return None
    cycle = orch.current_cycle(api,root,state['verification_cycle']['id'])
    if cycle != state['verification_cycle'] or cycle != source['cycle']:
        return None
    ob = state['plan']['obligations'][actual]
    lineage = _reference(api,root,_lineage_path(api,root,ob['target_id'],cycle))
    if lineage != source['lineage']:
        return None
    history = _read(api,root,lineage)
    if history.get('legacy_origin') or len(history['attempts']) != 1 or history['attempts'][0]['reference'] != ref:
        return None
    file = api.path(root,location)
    if inputs is None or inputs != previous.get('run_inputs'):
        return None
    result = physical.record(inputs['result']) if physical else _read(api,root,inputs['result'])
    origin = physical.record(inputs['origin']) if physical else _read(api,root,inputs['origin'])
    if (result['git'] != source['git'] or origin['run_id'] != state['run_id']
            or origin['candidate_sha256'] != state['candidate_ref']['candidate_sha256']
            or origin['coverage_request_id'] != state['plan']['coverage_request_id'] or origin['verification_cycle'] != cycle):
        return None
    enrolled = evidence.read_candidate(api,root,state['candidate_ref'])
    candidate = physical.candidate(enrolled['skills']) if physical else api.candidate(root,list(enrolled['skills']))
    if enrolled != candidate:
        api.fail('regression-supplement-current-candidate')
    # This exact run, native artifact closure, origin, and single-member
    # plan were authenticated at the committed predecessor. For a plain
    # complete equal contract the original comparator is pure equality.
    exact = False
    if transaction is not None and len(native['groups']) == 1:
        row = next(iter(state['plan']['physical_groups'].values()))['row']
        native_group, = native['groups'].values()
        expected = ob['input_contract']
        exact = (native_group['members'] == [actual] and native_group['input_contract'] == expected
                 and item['input_contract_sha256'] == api.digest(api.wire(expected))
                 and transaction.contract(row) == expected)
    if not exact and evidence.claim(api,root,state['plan'],ob,ref,current_run=origin,live=True) != item:
        return None
    verify_lineage_claim(api,root,ob,item,verified_attempt=(ref,native))
    key = source['budget']['key']
    settled = orch._observation_bank(api,root,ob,cycle,key)
    if {'key':key,**settled} != source['budget'] or _reference(api,root,_lineage_path(api,root,ob['target_id'],cycle)) != lineage:
        return None
    return source


def project(api,root,base,parent,origin,group,oid,location,*,owner_catalogs=None,prior=None,entry=None,collected=None):
    selector=group['selector']
    stopped=_settled_failure(api,root,selector) if location==_retry_path(selector) else None
    token=_STOPPED_SLOT.set(stopped)
    physical = getattr(collected, 'transaction', None)
    if (not entry or location != fresh_path(selector)
            or (len(group['members']) == 1 and not getattr(collected, 'previous_base', None))):
        physical = None
    if physical is not None:
        physical.obligation = oid
        physical.active_attempt = entry['attempt']
    try:
        return _project_one(api,root,base,parent,origin,group,oid,location,owner_catalogs=owner_catalogs,
                            prior=prior,entry=entry,collected=collected,physical=physical)
    finally:
        if physical is not None:
            physical.obligation = None
            physical.active_attempt = None
            if len(group['members']) == 1:
                ref = entry['source']
                physical.runs.pop((ref['path'],ref['sha256']), None)
        _STOPPED_SLOT.reset(token)


def _check_static_projection(api, root, base, parent, group, oid, location, state, actual, gate, produced, cycle):
    """ADR-0041. Validate static bindings against the authenticated RUN, plan and launch."""
    import skill_regression_orchestrator as orch
    from skill_regression_original_reader import verify_issuer
    selector = group['selector']
    if not matches_path(selector,location) or len(state["attempts"])!=1 or len(state["claims"])!=1:
        api.fail("regression-released-native-scope")
    plan=state["plan"]
    if (actual not in group["members"] or oid not in group["members"] or len(plan["physical_groups"])!=1
            or set(plan["obligations"])!={actual} or state["verification_cycle"]["id"]!=cycle
            or state["verification_cycle"]==parent["verification_cycle"]
            or plan["execution_policy"]["mode"]!="clean" or plan.get("reuse_evidence_roots")
            or plan.get("admission_supplement") or state.get("composition_start")):
        api.fail("regression-released-native-scope")
    child,=plan["physical_groups"].values()
    registered=(orch._successor_record(api,root,gate["parent"]["path"])["parent"]
                if orch.is_receipt_successor(gate["parent"]["path"]) else gate["parent"])
    controller_root=Path(gate["controller"]["root"])
    first=Path("C:/Windows/Temp/s2fresh-scope007").resolve()
    previous=Path("C:/Windows/Temp/s2-scope-unused008").resolve()
    nested=Path("C:/Windows/Temp/s2-scope-nested009").resolve()
    closed=Path("C:/Windows/Temp/s2-scope-closed010").resolve()
    registered011=Path("C:/Windows/Temp/s2-scope-remain011").resolve()
    verified_original=verify_issuer(api,root,oid,location,state["attempts"][0],gate)
    controller_valid=(verified_original or controller_root==Path(__file__).resolve().parents[1]
                      or (controller_root==registered011 and selector in (CONTINUATION, VALIDATOR)
                          and gate["controller"]["head"]=="dd2d1ed6d1878bdca285633e2a26dc008b1c4daa")
                      or (controller_root==closed and gate["controller"]["head"]=="41f93ed1eb87f3743e2f0a50969d3d17c4ee3c94")
                      or (controller_root==nested and gate["controller"]["head"]=="2c6e19a93ff7ee3d6bd505050c710699ed792779")
                      or (controller_root==previous and gate["controller"]["head"]=="527e5eadc0e95af82778456abe821fe5bda75ece")
                      or (controller_root==first and gate["controller"]["head"]=="ff9264f0e1a71c54bbf9ee494802603e59253583"))
    if (registered!=base
            or gate["selector"]!=selector or gate["native_plan_id"]!=produced["plan_id"]
            or not controller_valid):
        api.fail("regression-released-native-launch-binding")
    if selector == SCHEDULER and not verified_original and (controller_root != Path(__file__).resolve().parents[1]
            or gate["controller"] != orch.git_state(api, controller_root, require_clean=True)):
        api.fail("regression-released-native-launch-binding")
    if (child["members"]!=[actual] or child["input_contract"]!=group["input_contract"]
            or child["row"]["actual_owner"]!=group["row"]["actual_owner"] or child["selector"]!=selector):
        api.fail("regression-released-native-inputs")


def _project_one(api,root,base,parent,origin,group,oid,location,*,owner_catalogs=None,prior=None,entry=None,collected=None,physical=None):
    import skill_regression_orchestrator as orch
    import skill_baseline_evidence as evidence
    from skill_baseline_continuation import _run_read,_read
    from skill_baseline_continuation import _reference
    from skill_regression_receipt_retention import read_proof
    check_group(api,root,base,parent,group)
    reference = entry['source'] if entry is not None else None
    if reference is not None and reference.get('path') != location:
        api.fail('regression-receipt-source-changed')
    state = physical.run(reference) if physical else _run_read(api,root,location,reference=reference)
    selector = group['selector']
    _, cycle = SCOPES[selector]
    if location == _retry_path(selector):
        cycle += '-retry'
    if len(state['claims']) != 1:
        api.fail("regression-released-native-scope")
    actual, = state['claims']
    output = Path(location).parents[1].as_posix()
    gate_file = api.path(root, output + '.launch.json')
    inputs = None
    if physical is not None:
        inputs = physical.inputs(reference)
        gate = physical.record(inputs['launch'])
    elif collected is not None:
        inputs = orch._sealed_run_inputs(api,root,reference,api.path(root,location))
        inputs['launch'] = _reference(api, root, gate_file)
        gate = read_proof(api, root, inputs['launch'])
    else:
        gate = api.read_json(gate_file)
    launch_parent = gate['parent']
    if (_reference(api,root,api.path(root,launch_parent['path'])) != launch_parent
            or gate['controller'] != orch.git_state(api,Path(gate['controller']['root']),require_clean=True)):
        api.fail("regression-released-native-launch-binding")
    if physical is not None:
        physical.track(launch_parent)
    # Membership, the selected cycle, and the live authorities are checked on every
    # call. Only reuse the static verdict from this exact committed local session.
    ordinary = (physical is not None and collected.previous_base and collected.base_proof == collected.previous_base
                and group['members'] == [actual] and oid == actual and state['verification_cycle']['id'] == cycle)
    same_binding = (ordinary and prior is not None and prior['entry'] == entry
                    and prior.get('run_inputs') == inputs and prior.get('static_projection') is True)
    def verify_static():
        if physical is not None:
            produced = physical.record(inputs['plan'])
        elif inputs is not None:
            produced = read_proof(api, root, inputs['plan'])
        else:
            produced = api.read_json(root/output/'orchestration-plan.json')
        _check_static_projection(api,root,base,parent,group,oid,location,state,actual,gate,produced,cycle)

    if not same_binding:
        verify_static()
    child, = state['plan']['physical_groups'].values()
    plain = (group['members'] == [actual] and location == fresh_path(selector)
             and child['input_contract']['complete'] and not child['input_contract']['declaration'].get('applicability')
             and 'prospective_declaration' not in child['row'] and 'prospective_declaration' not in group['row'])
    transaction = physical if ordinary and plain else None
    source = (_current_observation(api,root,state,location,actual,prior,inputs,transaction,physical=physical)
              if prior is not None else None)
    matched = source is not None
    if same_binding:
        if matched:
            physical.base = collected.base_proof
        else:
            verify_static()
    if not matched:
        source = orch._supplement_observation(api,root,location,actual,"passed",run_reference=reference,
                                              candidate_reader=physical.candidate if physical else None,
                                              physical=physical)
    if source["git"]!=orch.git_state(api,root,require_clean=True):
        api.fail("regression-released-native-inputs")
    enrolled=evidence.read_candidate(api,root,parent["candidate_ref"])
    candidate = physical.candidate(enrolled['skills']) if physical else api.candidate(root,list(enrolled['skills']))
    if enrolled!=candidate:
        api.fail("regression-composition-candidate-drift")
    native = physical.native(source['attempt']) if physical and matched else None
    if native is None:
        native = evidence.verify_attempt(api,root,source["attempt"])
    begin=physical.record(native['artifacts']['budget-start.json']) if physical else _read(api,root,native["artifacts"]["budget-start.json"])
    end=physical.record(native['artifacts']['budget-end.json']) if physical else _read(api,root,native["artifacts"]["budget-end.json"])
    if (begin["prior"]!={"spent":0,"failures":0} or end!={"spent":source["budget"]["spent"],"failures":0}
            or not 0<end["spent"]<=begin["active_attempt"]["reserved_seconds"]<=1800):
        api.fail("regression-released-native-budget")
    discovery_view = getattr(collected, 'discovery_view', None) if matched else None
    guard_sources(api,root,parent,group,owner_catalogs=owner_catalogs,discovery_view=discovery_view)
    ob=parent["plan"]["obligations"][oid]
    item = prior['claim'] if matched else evidence.claim(api,root,parent["plan"],ob,source["attempt"],current_run=origin,live=False)
    if (item["evidence_state"]!="passed" or item["origin"]!="reused" or item["nodes"]!=state["claims"][actual]["nodes"]
            or item["phase_count"]!=state["claims"][actual]["phase_count"]):
        api.fail("regression-released-native-projection")
    if matched:
        checked = orch.validate_composition_retained(api,root,parent["plan"],{oid:item},origin,
                     coalesce_external_checks=True,ledger_entries={oid:prior['ledger']},source_facts={},
                     discovery_view=discovery_view,transaction=physical)
        matched = checked['reused'] == [oid]
    elif owner_catalogs is None:
        orch.validate_composition_retained(api,root,parent["plan"],{oid:item},origin)
    else:
        # The policy index may be shared. Every history, budget and lineage is read live.
        orch._validate_retained(api,root,parent["plan"],{oid:item},origin,owner_catalogs=owner_catalogs,
                                coalesce_external_checks=True,ledger_entries={},source_facts={})
    if collected is not None:
        if physical is None:
            closing = orch._sealed_run_inputs(api,root,reference,api.path(root,location))
            closing['launch'] = _reference(api, root, gate_file)
            if inputs != closing:
                api.fail('regression-receipt-source-changed')
        collected[oid] = {'entry':entry,'observation':source,'claim':item,'run_inputs':inputs,
                          'ledger':{'claim_sha256':api.digest(api.wire(item)),'reference':item['attempt']}}
        if plain:
            collected[oid]['static_projection'] = True
        collected.reused += int(matched)
        if physical is not None:
            def recheck(entries):
                from skill_regression_receipt_retention import CollectedSources
                current = CollectedSources()
                proof = project(api, root, base, parent, origin, group, oid, location,
                                entry=entry, collected=current)
                if proof != item:
                    return False
                entries[oid] = current[oid]
                entries.reused -= int(matched)
                return True
            physical.recheck[oid] = recheck
    return item
