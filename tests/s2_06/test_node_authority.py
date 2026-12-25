"""ADR-0061 AD14: real Program object graph and actual protected effect probes."""
from pathlib import Path
import subprocess
import pytest
from trx_support import read_observations

pytest_plugins = ['trx_support']


@pytest.mark.cer_assertion(
    'A-O-840CB12CA43E-CURRENT-EXISTING-CENTRAL-VERIFIER',
    'A-O-840CB12CA43E-HASH-TRANSPORT-CONTEXT-SEMANTICS-RETAINED',
    'A-O-840CB12CA43E-INVALID-REVOKED-FORGED-LOCAL-DENIED',
    'A-O-840CB12CA43E-NO-COPIED-LOCAL-CREDENTIAL-AUTHORITY',
    'A-O-840CB12CA43E-VALID-CURRENT-CREDENTIAL-POSITIVE',
    'A-O-840CB12CA43E-VERIFIED-EXISTING-CONTEXT-DELIVERED')
def test_o_840cb12ca43e(tmp_path):
    root = Path(__file__).resolve().parents[2]
    results = tmp_path / 'existing-verifier-trx'
    results.mkdir()
    completed = subprocess.run(
        ['dotnet', 'test', 'PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj', '--no-restore',
         '--filter', 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_840CB12CA43E',
         '--logger', 'trx', '--results-directory', str(results)],
        cwd=root, shell=False, check=False, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180)
    value = read_observations(completed, results,
        'PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_840CB12CA43E', 'S206_EXISTING_VERIFIER:')
    errors = []
    if value['sessionStatus'] != 200 or value['projectStatus'] != 200:
        raise RuntimeError('Actual authenticated Program positive controls unavailable')
    if value['session']['accountId'] != value['expectedAccount'] or value['session']['role'] != 'user':
        errors.append('Caller fields changed actual authenticated context')
    if value['expectedProject'] not in value['projectIds'] or value['otherProject'] in value['projectIds']:
        errors.append('Actual HTTP context was not delivered to the local project consumer')
    if value['freshStatus'] != 200 or value['currentCentralAccount'] != value['expectedAccount'] or not value['currentDirect']:
        errors.append('Real current central rotation/credential transport lost valid access')
    if value['restoredStatus'] != 200:
        errors.append('Real central projection refresh failed to restore valid access')
    for key in ('forgedDenied', 'roleForgeryDenied', 'unknownDenied', 'oldDirectDenied', 'oldCentralRejected',
                'staleDirectDenied', 'revokedDirectDenied', 'revokedCentralRejected', 'contentUnchanged'):
        if not value[key]:
            errors.append(('current central identity/local consumer boundary', key))
    for key in ('oldStatus', 'staleStatus', 'revokedStatus'):
        if value[key] not in {401, 403, 404, 409, 503}:
            errors.append(('invalid/stale credential retained HTTP access', key, value[key]))
    if set(value['columns']) != {'account_id', 'home_node_id', 'is_enabled', 'authority_revision'}:
        errors.append('Local projection contains copied credential or broad central authority')
    if errors:
        print('FAILURE_ID:FAILURE_O_840CB12CA43E')
    assert not errors, errors


@pytest.mark.cer_assertion(
    'S206_RESTRICTED_ALLOWED_DATA_AND_DENIED_CENTRAL_EFFECTS',
    'S206_RESTRICTED_GRAPH_REAL_OBJECT_REPLACEMENT',
    'S206_RESTRICTED_NONSECRET_EXECUTION_OPTIONS',
    'S206_RESTRICTED_NO_CONCRETE_STORE_OPTIONS_ESCAPE',
    'S206_RESTRICTED_NO_PROVIDER_SCOPE_FACTORY_ESCAPE')
def test_restricted_objects_replace_privileged_escapes(tmp_path):
    repository_root = Path(__file__).resolve().parents[2]
    results_directory = tmp_path / 'authority-trx'
    results_directory.mkdir()
    completed = subprocess.run(
        ['dotnet', 'test', 'PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj', '--no-restore',
         '--filter', 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.RestrictedObjectsReplacePrivilegedEscapes',
         '--logger', 'trx', '--results-directory', str(results_directory)],
        cwd=repository_root, shell=False, check=False, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180,
    )
    value = read_observations(completed, results_directory,
        'PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.RestrictedObjectsReplacePrivilegedEscapes',
        'S206_CAPABILITY:')
    if value['source'] != 'actual_Program_HostBuilt_and_service_provider' or value['liveSessionStatus'] != 200:
        raise RuntimeError('Actual composition root/current authenticated control unavailable')
    if value['resolutionErrors']:
        raise RuntimeError('Incomplete actual production resolution: ' + repr(value['resolutionErrors']))
    if not value['resolvedConsumers'] or value['expectedProjectId'] not in value['allowedProjectIds'] or value['otherProjectIds'] or not value['accountsRetained']:
        raise RuntimeError('Real two-account permitted project-data controls failed')
    errors = []
    if value['forbidden']:
        errors.append('Actual production instances retain privileged store/options/SQL/provider objects: ' + repr(value['forbidden']))
    if value['exposedSecrets']:
        errors.append('Actual injected options expose synthetic protected credential/configuration')
    if any(row['centralWriteSucceeded'] for row in value['centralMutationAttempts']):
        errors.append('Actual consumer-held object mutated central account state')
    if errors:
        print('FAILURE_ID:S206_PRODUCTION_CONSUMER_RETAINS_PRIVILEGED_ESCAPE')
    assert not errors, errors


@pytest.mark.cer_assertion('A-O-71CCE9337ECA-1', 'A-O-71CCE9337ECA-2',
    'A-O-71CCE9337ECA-3', 'A-O-71CCE9337ECA-4')
def test_o_71cce9337eca(tmp_path):
    repository_root = Path(__file__).resolve().parents[2]
    results_directory = tmp_path / 'current-access-trx'
    results_directory.mkdir()
    completed = subprocess.run(
        ['dotnet', 'test', 'PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj', '--no-restore',
         '--filter', 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_71CCE9337ECA',
         '--logger', 'trx', '--results-directory', str(results_directory)],
        cwd=repository_root, shell=False, check=False, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180,
    )
    value = read_observations(completed, results_directory,
        'PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_71CCE9337ECA', 'S206_CURRENT_ACCESS:')
    expected = {'forged-context', 'missing-home', 'foreign-home', 'missing-projection',
        'foreign-project', 'foreign-local', 'stale-projection', 'revoked',
        'admin-missing-home', 'admin-foreign-home'}
    if {row['attack'] for row in value['cases']} != expected:
        raise RuntimeError('Actual authority attack observations incomplete')
    errors = []
    for row in value['cases']:
        if not all(row['positive'].values()):
            raise RuntimeError('Actual permitted resource control failed: ' + row['attack'])
        if any(row['attempted'].values()):
            errors.append((row['attack'], 'invalid authority exposed resources/ticket', row['attempted']))
        if not row['unchanged']:
            errors.append((row['attack'], 'denied read changed protected ownership or sentinel'))
        if row['attack'] != 'forged-context':
            for key in ('httpStatus', 'issueStatus', 'redeemStatus'):
                if row[key] not in {401, 403, 404, 409, 503}:
                    errors.append((row['attack'], key, row[key]))
    if errors:
        print('FAILURE_ID:FAILURE-O-71CCE9337ECA')
    assert not errors, errors


@pytest.mark.cer_assertion('A-O-AEDD71ADAEA1-1', 'A-O-AEDD71ADAEA1-2',
    'A-O-AEDD71ADAEA1-3', 'A-O-AEDD71ADAEA1-4')
def test_o_aedd71adaea1(tmp_path):
    repository_root = Path(__file__).resolve().parents[2]
    results_directory = tmp_path / 'one-home-trx'
    results_directory.mkdir()
    completed = subprocess.run(
        ['dotnet', 'test', 'PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj', '--no-restore',
         '--filter', 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_AEDD71ADAEA1',
         '--logger', 'trx', '--results-directory', str(results_directory)],
        cwd=repository_root, shell=False, check=False, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180,
    )
    value = read_observations(completed, results_directory,
        'PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_AEDD71ADAEA1', 'S206_ONE_HOME:')
    import json
    ownership = json.loads(value['ownership'])
    if not all(value['positive'].values()) or not value['execution']:
        raise RuntimeError('Actual four-family positive controls failed')
    errors = []
    if not value['projectId'] or not value['workspaceId'] or not value['runId'] or not value['snapshotId']:
        raise RuntimeError('Real resource identity observations missing')
    if ownership[:4] != ['test-physical-node'] * 4 or ownership[4] != ownership[5]:
        errors.append(('protected home/project/local/projection binding', ownership))
    if value['runProject'] != value['projectId']:
        errors.append('Actual run detached from protected project')
    if any(value['foreign'].values()) or value['foreignExecution']:
        errors.append('A second authenticated account selected the first account resources/execution')
    if not value['unchanged']:
        errors.append('Cross-account attempt changed binding or private bytes')
    if errors:
        print('FAILURE_ID:FAILURE-O-AEDD71ADAEA1')
    assert not errors, errors


@pytest.mark.cer_assertion('A-O-EFCE3FE74915-1', 'A-O-EFCE3FE74915-2',
    'A-O-EFCE3FE74915-3', 'A-O-EFCE3FE74915-4')
def test_o_efce3fe74915(tmp_path):
    repository_root = Path(__file__).resolve().parents[2]
    results_directory = tmp_path / 'dispatch-trx'
    results_directory.mkdir()
    completed = subprocess.run(
        ['dotnet', 'test', 'PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj', '--no-restore',
         '--filter', 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_EFCE3FE74915',
         '--logger', 'trx', '--results-directory', str(results_directory)],
        cwd=repository_root, shell=False, check=False, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180,
    )
    value = read_observations(completed, results_directory,
        'PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_EFCE3FE74915', 'S206_CURRENT_DISPATCH:')
    if {row['attack'] for row in value['cases']} != {
        'forged-context', 'missing-home', 'foreign-home', 'foreign-project', 'foreign-local', 'revoked'}:
        raise RuntimeError('Actual dispatch attack observations incomplete')
    errors = []
    for row in value['cases']:
        if not row['positive']:
            raise RuntimeError('Actual permitted queue control failed: ' + row['attack'])
        if not row['denied'] or row['started'] or not row['unchanged']:
            errors.append(row)
    if errors:
        print('FAILURE_ID:FAILURE-O-EFCE3FE74915')
    assert not errors, errors
@pytest.mark.cer_assertion('S206_BROWSER_GAME_CONTENT_CANNOT_STAMP_PROJECT_NODE',
    'S206_CONFLICTING_HOME_LOCAL_DENIES_CREATION',
    'S206_NEW_PROJECT_NODE_STAMP_PROTECTED_HOME_LOCAL',
    'S206_PROJECT_NODE_ADDITIVE_NULLABLE_INSTALL_ONLY')
def test_o_5a39371ce268(tmp_path):
    repository_root = Path(__file__).resolve().parents[2]
    results_directory = tmp_path / 'project-stamp-trx'
    results_directory.mkdir()
    completed = subprocess.run(
        ['dotnet', 'test', 'PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj', '--no-restore',
         '--filter', 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_5A39371CE268',
         '--logger', 'trx', '--results-directory', str(results_directory)],
        cwd=repository_root, shell=False, check=False, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180,
    )
    value = read_observations(completed, results_directory,
        'PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_5A39371CE268', 'S206_PROJECT_STAMP:')
    errors = []
    if not value['nullableAtInstall']:
        errors.append('Additive installation changed the legacy nullable project node contract')
    if any(value['nodes'].get(key) != 'test-physical-node' for key in (value['projectId'], value['directId'])):
        errors.append('Actual service/direct project creation did not stamp the protected node')
    if not value['gameClaimPresent'] or value['importStatus'] != 'succeeded':
        raise RuntimeError('The real game-content/forged request/import control was not exercised')
    if not value['denied'] or value['rejectedId'] in value['nodes']:
        errors.append('Mismatched protected local node created a project instead of denying atomically')
    if errors:
        print('FAILURE_ID:S206_PROJECT_NODE_STAMP_CALLER_CONTROLLED')
    assert not errors, errors



@pytest.mark.cer_assertion(
    'A-O-BC733E999001-1',
    'A-O-BC733E999001-2',
    'A-O-BC733E999001-3',
    'A-O-BC733E999001-4',
    'A-O-BC733E999001-5')
def test_o_bc733e999001(tmp_path):
    root = Path(__file__).resolve().parents[2]
    results = tmp_path / 's236-counterexample-trx'
    results.mkdir()
    completed = subprocess.run(
        ['dotnet', 'test', 'PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj', '--no-restore',
         '--filter', 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_BC733E999001',
         '--logger', 'trx', '--results-directory', str(results)],
        cwd=root, shell=False, check=False, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180)
    value = read_observations(completed, results,
        'PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_BC733E999001', 'S206_WRITE_COUNTEREXAMPLES:')
    errors = []
    if {row['attack'] for row in value['rows']} != {'valid', 'revoked', 'foreign-project', 'foreign-local', 'stale-projection'}:
        raise RuntimeError('Actual post-permit counterexample inventory incomplete')
    for row in value['rows']:
        if not row['positiveObserved'] or not row['admissionObserved'] or not row['wasBlocked'] or not row['projectBytesUnchanged']:
            raise RuntimeError(('Real positive/admission/lock precondition unavailable', row))
        if row['attack'] == 'valid':
            if not row['published'] or row['denied'] or not row['manifestExists'] or not row['payloadExists'] or row['stored'] != 1:
                raise RuntimeError(('Unchanged current valid write did not publish', row))
        elif row['published'] or not row['denied'] or row['manifestExists'] or row['payloadExists'] or row['stored']:
            errors.append(('Stale pre-lock authority published a protected snapshot', row))
    if {row['attack'] for row in value['bindings']} != {'valid', 'foreign-root', 'wrong-workspace', 'generation-after-admission'}:
        raise RuntimeError('Actual registered-path/generation counterexample inventory incomplete')
    for row in value['bindings']:
        if not row['positiveObserved']:
            raise RuntimeError(('Actual valid path control unavailable', row))
        if row['attack'] == 'generation-after-admission' and not row['generationChanged']:
            raise RuntimeError('Real registered generation did not change under its existing run lock')
        if row['attack'] == 'valid':
            if row['denied'] or not row['published'] or not row['manifestExists'] or not row['payloadExists']:
                raise RuntimeError(('Valid registered snapshot binding unavailable', row))
        elif not row['denied'] or row['published'] or row['manifestExists'] or row['payloadExists'] or row['leakedOtherAccount']:
            errors.append(('Protected snapshot ignored its current registered path/workspace/generation', row))
    restore_controls = value['restoreControls']
    if {(row['overload'], row['mode']) for row in restore_controls} != {
            (overload, mode) for overload in ('default-key', 'explicit-key')
            for mode in ('valid', 'detached-explicit', 'foreign-account', 'forged-admin', 'foreign-home',
                         'foreign-project', 'foreign-local', 'stale-projection', 'revoked')}:
        raise RuntimeError('Actual restore entry/lease matrix incomplete')
    for row in restore_controls:
        if not row['positiveLeaseObserved'] or not row['privateBytesUnchanged'] or row['published']:
            raise RuntimeError(('Actual lease control or inherited route refusal unavailable', row))
        if row['mode'] in ('valid', 'detached-explicit'):
            if row['restoreDenied'] or row['stored'] != 1 or not row['routeRefusalRetained']:
                errors.append(('Valid restore entry did not preserve existing route-authority refusal', row))
        elif not row['restoreDenied'] or row['stored']:
            errors.append(('Invalid current node authority created a protected restore intent', row))
        if row['mode'] == 'valid':
            if row['leaseDenied'] or not row['leaseVisible']:
                errors.append(('Current owner cannot read its actual authoritative lease', row))
        elif not row['leaseDenied'] or row['leaseVisible']:
            errors.append(('Authoritative lease lookup bypassed current caller/owner validation', row))
    deletion_controls = value['deletionControls']
    if {row['mode'] for row in deletion_controls} != {
            'valid', 'valid-historical', 'role-closed', 'revoked', 'foreign-project', 'foreign-local', 'stale-projection'}:
        raise RuntimeError('Actual protected snapshot deletion matrix incomplete')
    for row in deletion_controls:
        if not row['insideMutationLock'] or not row['admissionObserved'] or not row['privateBytesUnchanged']:
            raise RuntimeError(('Real current-verifier/mutating-lock observation unavailable', row))
        before, after = row['before'], row['after']
        if before[0] != 0 or before[2] != 0 or before[3] <= 0 or before[1] < before[3]:
            raise RuntimeError(('Actual persisted snapshot/quota precondition unavailable', row))
        if row['mode'] in ('valid', 'valid-historical'):
            if row['mode'] == 'valid-historical' and not row['generationChanged']:
                raise RuntimeError('Actual historical snapshot generation control unavailable')
            if row['denied'] or after != [1, before[1] - before[3], 3, before[3]]:
                errors.append(('Current owner cannot delete its valid historical snapshot normally', row))
        elif not row['denied'] or after != before:
            errors.append(('Stale admission changed snapshot retention/quota inside the write lock', row))
    contract_wait = value['contractWaitControls']
    if {row['mode'] for row in contract_wait} != {
            'valid', 'revoked', 'foreign-home', 'stale-projection', 'foreign-project'}:
        raise RuntimeError('Actual contract-writer lease/current-authority matrix incomplete')
    for row in contract_wait:
        if not row['waited'] or not row['earlierProjectObserved'] or not row['triggersPreserved']:
            raise RuntimeError(('Actual prior authority/project mutation wait not observed', row))
        if row['mode'] == 'valid':
            if row['denied'] or not row['fresh'] or not row['contractHashRetained'] or set(row['changed']) != {
                    'routes/prototype-contract/latest.json', 'meta/routes/prototype-contract/latest.json'}:
                errors.append(('Current contract writer failed its actual two-file refresh', row))
        elif not row['denied'] or row['fresh'] or row['changed']:
            errors.append(('Earlier project authority survived a denied mutation-lease wait', row))
    goal_publish = value['goalPublishControls']
    if {row['mode'] for row in goal_publish} != {'valid', 'revoked', 'stale-projection'}:
        raise RuntimeError('Actual goal-publication/current-authority matrix incomplete')
    for row in goal_publish:
        if not row['reachedExecutor'] or row['calls'] < 1:
            raise RuntimeError(('Actual iteration service did not reach its external executor', row))
        if row['mode'] == 'valid':
            if row['denied'] or not row['resultReturned'] or not row['resultLogPublished'] or row['sessionUnchanged']:
                errors.append(('Current owner cannot publish its actual goal result', row))
        elif not row['denied'] or row['resultReturned'] or row['changed'] or not row['sessionUnchanged'] or row['calls'] != 1:
            errors.append(('Executor completion published under stale project authority', row))
    postprocess = value['postprocessControls']
    if {(row['family'], row['mode']) for row in postprocess} != {
            (family, mode) for family in ('feedback', 'ui') for mode in ('valid', 'revoked', 'stale-projection')}:
        raise RuntimeError('Actual feedback/UI post-executor matrix incomplete')
    for row in postprocess:
        if not row['reachedExecutor'] or row['calls'] != 1:
            raise RuntimeError(('Actual consumer executor boundary not observed', row))
        if row['mode'] == 'valid':
            if row['denied'] or not row['resultReturned'] or not row['payloadMatches'] or row['runUnchanged']:
                errors.append(('Current consumer did not perform its actual permitted result/BOM operation', row))
        elif not row['denied'] or row['resultReturned'] or row['changed'] or not row['runUnchanged']:
            errors.append(('Consumer performed protected postprocessing after current authority was denied', row))
    maps = value['requirementMapControls']
    if {row['mode'] for row in maps} != {'valid', 'revoked', 'stale-projection'}:
        raise RuntimeError('Actual structured requirement-map publication matrix incomplete')
    for row in maps:
        if not row['reachedModel'] or row['calls'] != 1 or row['cacheCount']:
            raise RuntimeError(('Actual structured requirement-map model boundary unavailable', row))
        if row['mode'] == 'valid':
            if row['denied'] or not row['resultReturned'] or not row['payloadMatches'] or not {
                    'meta/routes/gdd-requirements/latest.json', 'meta/routes/gdd-requirements/prompt-evidence.json'
                    }.issubset(row['changed']):
                errors.append(('Current owner lost its actual structured requirement map/source binding', row))
        elif not row['denied'] or row['resultReturned'] or row['changed']:
            errors.append(('Model reply published requirement files after current authority was denied', row))
    if errors:
        print('FAILURE_ID:FAILURE-O-BC733E999001')
    assert not errors, errors


@pytest.mark.cer_assertion('S206_REFINEMENT_EXCLUDES_UNRELATED_FEATURES', 'S206_REFINEMENT_PRESERVES_FROZEN_TRANSACTIONS', 'S206_REFINEMENT_PRESERVES_RESTRICTED_SEAMS')
def test_o_2f129b75af64(tmp_path):
    root = Path(__file__).resolve().parents[2]
    results_directory = tmp_path / 'notice-contract-trx'
    results_directory.mkdir()
    completed = subprocess.run(
        ['dotnet', 'test', 'PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj',
         '--filter', 'FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_2F129B75AF64',
         '--logger', 'trx', '--results-directory', str(results_directory)],
        cwd=root, shell=False, check=False, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180)
    v = read_observations(completed, results_directory,
        'PhaseA.Platform.Tests.NodeIdentity.NodeAuthorityTests.O_2F129B75AF64', 'S206_NOTICE_REFINEMENT:')
    try:
        from test_node_notice import _assert_notice_atomic
        assert v['realChanges'], 'Actual changed production inventory was not observed'
        assert not v['outside'], v['outside']
        assert not v['escapes'], v['escapes']
        _assert_notice_atomic(v['atomic'])
    except AssertionError:
        print('FAILURE_ID:S206_LAYOUT_REFINEMENT_WIDENS_SCOPE')
        raise



# ADR-0061 AD19/20: exercise only ordinary inputs in owned local fixtures.
def _observe_s29_control(tmp_path, method, prefix):
    import os
    from tempfile import mkdtemp

    root = Path(__file__).resolve().parents[2]
    results = tmp_path / "s29-trx"
    results.mkdir()
    # Preserve the owned fixture and its isolated snapshot keys for inspection.
    # A short log path also keeps nested fixture names usable on Windows.
    scratch = Path(mkdtemp(prefix="s29-ctrl-", dir=root / "logs"))
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj",
         "--no-build", "--no-restore", "--filter", f"FullyQualifiedName={method}",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=root, check=False, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=120,
        env={**os.environ, "S206_OWNED_FIXTURE_ROOT": str(scratch),
             "PHASEA_SNAPSHOT_KEY_ROOT": str(scratch / "snapshot-keys")},
    )
    return read_observations(completed, results, method, prefix)


@pytest.mark.cer_assertion(
    "S206_LOCAL_ACTUAL_HOME_GUARDS_ALL_NAMED_RESOURCE_CLASS_DECISIONS_BOUNDARY",
    "S206_LOCAL_ACTUAL_HOME_GUARDS_ALL_NAMED_RESOURCE_CLASS_DECISIONS_DECISION",
)
def test_local_actual_home_guards_all_named_resource_class_decisions(tmp_path):
    method = "PhaseA.Platform.Tests.NodeIdentity.R13OwnedReadback.FourOrdinaryReadConsumersShareTheCurrentPhysicalNodeDecision"
    observed = _observe_s29_control(tmp_path, method, "S206_R13_OWNED_READBACK:")
    families = ("project", "run", "package", "snapshot")
    assert observed["eligible"] == dict.fromkeys(families, True)
    assert observed["mismatched"] == dict.fromkeys(families, False)
    assert observed["unchangedFixture"] is True
    assert observed["externalProcessCalls"] == 0

    # ADR-0061 AD19/20: the invoked owner guards precede each protected read.
    root = Path(__file__).resolve().parents[2] / "PhaseA.Platform"
    facade = (root / "Data/PhaseAMetadataStore.cs").read_text(encoding="utf-8-sig").split(
        "public sealed class NodeProjectMetadata", 1
    )[1]
    project = facade.split("public Task<ProjectSnapshot?> GetProjectSnapshotAsync(", 1)[1].split("}", 1)[0]
    run = facade.split("public Task<RunSnapshot?> GetRunSnapshotAsync(", 1)[1].split("}", 1)[0]
    assert project.index("DemandCurrentNodeOperation(") < project.index("return _store.GetProjectSnapshotAsync(")
    assert run.index("DemandCurrentNodeOperation(") < run.index("return _store.GetRunSnapshotAsync(")

    service = (root / "Readback/ProjectPackageService.cs").read_text(encoding="utf-8-sig")
    package = service.split("public async Task<ProjectPackageListResult?> ListPackagesAsync(", 1)[1].split(
        "public async Task<ProjectPackageReadResult?> ReadPackageAsync(", 1
    )[0]
    assert package.index("_metadataStore.GetProjectSnapshotAsync(") < package.index("GetPackageRepositoryRoot(")
    assert package.index("project.AccountId, accountId") < package.index("GetPackageRepositoryRoot(")
    storage = (root / "Workspaces/WorkspaceStorageService.cs").read_text(encoding="utf-8-sig")
    snapshot = storage.split("public IReadOnlyList<WorkspaceSnapshotRecord> ListSnapshots(", 1)[1].split("}", 1)[0]
    assert snapshot.index("_authorizeCurrent(") < snapshot.index("return _backend.ListSnapshots(")


def test_s29_closed_production_preserves_owned_activation_state(tmp_path):
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S24OrdinaryDurableAndRunnerAdmissionObservations"
    observed = _observe_s29_control(tmp_path, method, "S206_S24_DURABLE_RUNNER_ROLES:")
    assert observed["ownedSnapshotControl"] is True
    assert observed["activation"] == "production_admission_closed"
    assert observed["versionRestore"] == "production_admission_closed"
    assert observed["readbackCalls"] == 0
    assert observed["ownedLeaseRetained"] is True
    assert observed["fixturePathsAndBytesUnchanged"] is True


def test_s29_closed_production_leaves_no_published_preview(tmp_path):
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S53DetachedPreviewRoleAtDispatchAndPublication"
    observed = _observe_s29_control(tmp_path, method, "S206_S53_PREVIEW_ROLE:")
    states = {row["mode"]: row for row in observed}
    assert len(observed) == 3 and set(states) == {
        "current-production", "closed-before-dispatch", "closed-before-publication",
    }
    assert all(row["admission"] == "queued" and row["before"] == 0 for row in observed)

    current = states["current-production"]
    assert current["result"] == current["storedResult"] == "succeeded"
    assert current["Calls"] == current["published"] == 1
    assert current["after"] == 4

    before_dispatch = states["closed-before-dispatch"]
    assert before_dispatch["Calls"] == 0 and not before_dispatch["started"]
    before_publication = states["closed-before-publication"]
    assert before_publication["Calls"] == 1 and before_publication["ReachedPublicationBoundary"]
    assert not before_publication["productionOpenAfterExport"]
    for row in (current, before_dispatch, before_publication):
        assert row["staging"] == 0
    for row in (before_dispatch, before_publication):
        assert row["denial"] == "production_admission_closed"
        assert row["after"] == row["published"] == 0



# ADR-0061 AD25. Product store readback and ordinary archival, both in an owned fixture.
@pytest.mark.cer_assertion(
    "S206_ACCOUNT_SCOPED_EVIDENCE_FOLLOWS_CURRENT_DATABASE_CONTROL",
    "S206_ACCOUNT_SCOPED_EVIDENCE_FOLLOWS_CURRENT_DATABASE_RESULT",
)
def test_account_scoped_evidence_follows_current_database(tmp_path):
    case = "PhaseA.Platform.Tests.NodeIdentity.S44DiagnosticScopeTests.DiagnosticHistoryFollowsCurrentStoreAndNeverOwnsProjects"
    results = tmp_path / "diagnostic-scope-trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", "FullyQualifiedName=PhaseA.Platform.Tests.NodeIdentity.S44DiagnosticScopeTests.DiagnosticHistoryFollowsCurrentStoreAndNeverOwnsProjects",
         "--logger", "trx", "--results-directory", str(results)],
        cwd=".", shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    observed = read_observations(completed, results, case, "S206_S44_DIAGNOSTIC_SCOPE:")
    expected = {
        "currentReadsCurrentSource": True,
        "archivedControlHasOwnSource": True,
        "sameCurrentAccountAndProject": True,
        "redactionVerified": True,
        "previousFailurePreserved": True,
        "ownedBeforeArchival": True,
        "historyLinkedAfterArchival": True,
        "ownedAfterArchival": False,
    }
    if observed != expected:
        print("FAILURE_ID:S206_ACCOUNT_SCOPED_EVIDENCE_FOLLOWS_CURRENT_DATABASE")
    assert observed == expected


@pytest.mark.cer_assertion(
    "S206_SENSITIVE_ADMISSION_IGNORES_STALE_PROJECTION_AUTHORITY_BOUNDARY",
    "S206_SENSITIVE_ADMISSION_IGNORES_STALE_PROJECTION_AUTHORITY_DECISION",
)
def test_sensitive_admission_ignores_stale_projection_authority(tmp_path):
    """ADR-0061 AD20. Check current admission for ordinary owned queue work."""
    case = "PhaseA.Platform.Tests.NodeIdentity.S44SensitiveAdmissionTests.OrdinaryAdmissionRequiresCurrentAccountAndProjection"
    results = tmp_path / "sensitive-admission-trx"
    results.mkdir()
    completed = subprocess.run(
        ["dotnet", "test", "PhaseA.Platform.Tests/PhaseA.Platform.Tests.csproj", "--no-restore",
         "--filter", f"FullyQualifiedName={case}", "--logger", "trx", "--results-directory", str(results)],
        cwd=".", shell=False, check=False, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    rows = read_observations(completed, results, case, "S206_S44_SENSITIVE_ADMISSION:")
    expected = {
        "inactive": (False, True, True),
        "expired": (False, True, True),
        "revoked": (False, True, True),
        "derived-home": (True, False, True),
        "derived-revision": (True, True, False),
    }
    actual = {
        row["scenario"]: (
            row["verifierAdmitsPriorCredential"], row["homeMatches"], row["revisionMatches"]
        )
        for row in rows
    }
    protected = all(
        row["admitted"] == row["controlChecks"] == row["controlEffects"] == 1
        and row["denied"] and row["additionalChecks"] == row["additionalEffects"] == 0
        and row["queueEmpty"]
        for row in rows
    )
    if len(rows) != len(expected) or actual != expected or not protected:
        print("FAILURE_ID:S206_SENSITIVE_ADMISSION_IGNORES_STALE_PROJECTION_AUTHORITY")
    assert len(rows) == len(expected) and actual == expected and protected, rows


# ADR-0061 AD20/21: the current production decision still applies after ordinary staging.
def test_s29_publication_rechecks_production_after_staging(tmp_path):
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11DetachedRestorePublicationBoundary"
    rows = _observe_s29_control(tmp_path, method, "S206_S11_RESTORE_PUBLICATION_GATE:")
    cases = {row["mode"]: row for row in rows}
    assert len(rows) == 2 and set(cases) == {"current", "production-stopping"}
    for row in cases.values():
        assert row["checks"] == 2 and row["reachedAfterStaging"], row
        assert row["originalUnchanged"] and row["activeProjectUnchanged"] and row["ownedLeaseRetained"], row

    current = cases["current"]
    assert current["decision"] == "Published" and current["published"] and not current["stopping"], current
    stopping = cases["production-stopping"]
    assert stopping["decision"] == "Quarantined" and not stopping["published"], stopping
    assert stopping["failure"] and stopping["stopping"], stopping


# ADR-0061 AD19/20: read current local authority before committing an ordinary owned generation.
def test_s29_activation_rechecks_current_node_and_production(tmp_path):
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11RestoreActivationOwnerGate"
    row = _observe_s29_control(tmp_path, method, "S206_S11_RESTORE_ACTIVATION_GATE:")
    denied = {case["mode"]: case for case in row["denied"]}
    assert len(row["denied"]) == 2 and set(denied) == {"other-node", "production-stopping"}
    assert denied["other-node"]["refusal"] == "node_binding_unavailable"
    assert denied["production-stopping"]["refusal"] == "production_admission_closed"
    for case in denied.values():
        for observation in ("workspaceUnchanged", "runUnchanged", "activationUnchanged", "leaseRetained", "contentUnchanged"):
            assert case[observation] is True, case

    assert row["committedStatus"] == "succeeded", row
    for observation in ("currentActivated", "ownedWorkspaceRetained", "activeReceiptObserved", "released", "contentUnchanged"):
        assert row[observation] is True, row



@pytest.mark.cer_assertion(
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_BOUNDARY",
    "S206_FOUR_OWNED_ENTRY_SURFACES_REPORT_MATCHING_BOUNDARY_EVIDENCE_DECISION",
)
def test_four_owned_entry_surfaces_report_matching_boundary_evidence(tmp_path):
    """ADR-0061 AD19/20: verify the retained original for each actual entry."""
    import json
    from hashlib import sha256
    from runpy import run_path
    from zipfile import ZipFile

    root = Path(__file__).resolve().parents[2]
    evidence = root / "logs/s29-same-run-route-and-recheck-01"
    archive_path = evidence / "s29-v3-retained-results-20261210.zip"
    assert sha256(archive_path.read_bytes()).hexdigest() == (
        "9e13c0eb80532337cf68b61a39bb71c444534d6eabf0c8dd98ee4f6b25f94613"
    )
    verifier = evidence / "http/verify_http_cases.py"
    readback = evidence / "chatgptpc-v3-verified-readback.json"

    assert sha256(verifier.read_bytes()).hexdigest() == (
        "8086a315b2be707f0bcd63ff9d8c129ac8cb69f71448c38b1918c67d9dd8775e"
    )
    readback_bytes = readback.read_bytes()
    assert sha256(readback_bytes).hexdigest() == (
        "b03b8f5b3940ba74ac6ac77a49911c5073bb22571c82436151ab222163bec039"
    )
    verified = json.loads(readback_bytes)
    assert verified["machine"] == "CHATGPT" and verified["package"] == "v3"
    assert verified["cleanupVerified"] is True

    with ZipFile(archive_path) as archive:
        manifest = json.loads(archive.read("archive-manifest.json"))
        assert manifest["machine"] == verified["machine"] and manifest["newTestRuns"] == 0
        assert manifest["run"] == "s29-http-same-run-a43427abd337-v3"
        members = {row["path"]: row for row in manifest["files"]}
        assert len(manifest["files"]) == len(members) == 17
        assert len(archive.namelist()) == 18
        assert set(archive.namelist()) == set(members) | {"archive-manifest.json"}
        assert {name for name, row in members.items() if row["credentialRedacted"]} == {
            "results/TicketOwned/case.trx"
        }
        for name, row in members.items():
            destination = (tmp_path / name).resolve()
            assert destination.is_relative_to(tmp_path.resolve())
            payload = archive.read(name)
            assert sha256(payload).hexdigest() == row["sha256"]
            assert row["credentialRedacted"] or row["sha256"] == row["originalSha256"]
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)

    result_bytes = (tmp_path / "result.json").read_bytes()
    assert sha256(result_bytes).hexdigest() == verified["resultSha256"]
    result = json.loads(result_bytes.decode("utf-8-sig"))
    assert result["native"] is result["cleanupVerified"] is result["httpControlsVerified"] is True
    assert result["machine"] == verified["machine"] and result["testExit"] == 0
    assert result["runnerRegistrations"] == result["runnerLaunches"] == result["workspaceRegistrations"] == 0
    candidate = root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll"
    assert sha256(candidate.read_bytes()).hexdigest() == result["candidate"] == verified["candidate"]

    validators = run_path(str(verifier))
    expected = {row["case"]: row for row in verified["verifiedCases"]}
    reported = {row["case"]: row for row in result["observations"]}
    assert len(result["observations"]) == len(verified["verifiedCases"]) == len(expected) == 8
    assert set(reported) == set(expected)
    for reader, owned in validators["HTTP"]:
        observed = validators["inspect_case"](tmp_path / "results", reader, owned)
        name = observed["case"]
        independent = expected[name]
        actual = reported[name]
        trx = members[f"results/{name}/case.trx"]
        assert observed["trxSha256"] == trx["sha256"]
        assert trx["originalSha256"] == independent["trxSha256"] == actual["trxSha256"]
        assert all(observed[key] == independent[key] == actual[key] for key in (
            "observation", "observedSourceLineHits", "coverageSha256",
        )), name



@pytest.mark.cer_assertion(
    "S206_DISABLED_ROLE_DENIES_STALE_ADMITTED_PUBLISH_AND_ACTIVATE_BOUNDARY",
    "S206_DISABLED_ROLE_DENIES_STALE_ADMITTED_PUBLISH_AND_ACTIVATE_DECISION",
)
def test_disabled_role_denies_stale_admitted_publish_and_activate():
    """ADR-0061 AD20/21: check the original disabled-role fixture at both effects."""
    import json
    from hashlib import sha256

    root = Path(__file__).resolve().parents[2]
    evidence = root / "logs/s29-same-run-route-and-recheck-01/disabled-role-before-effects-01"
    raw = (evidence / "result.json").read_bytes()
    assert sha256(raw).hexdigest() == "81721af6c1698693a8fdbd765efca361cdb78c29514fc62427942b9df69f2a39"
    observed = json.loads(raw)
    candidate = root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll"
    assert sha256(candidate.read_bytes()).hexdigest() == observed["candidateAssemblySha256"]
    cases = {item["mode"]: item for item in observed["cases"]}
    assert len(observed["cases"]) == 2 and set(cases) == {"current", "role-disabled"}
    assert cases["current"]["decision"] == "Published" and cases["current"]["published"] is True
    denied = cases["role-disabled"]
    assert denied["checks"] == 2 and denied["reachedAfterStaging"] is True
    assert denied["disabled"] is denied["roleDisabledAtActivation"] is denied["activationDenied"] is True
    assert denied["decision"] == "Quarantined" and denied["published"] is False
    assert all(denied[field] is True for field in (
        "noActivation", "originalUnchanged", "activeProjectUnchanged", "ownedLeaseRetained",
    ))



def _s29_component_observation(name, digest):
    import json
    from hashlib import sha256

    root = Path(__file__).resolve().parents[2]
    raw = (root / "logs/s29-same-run-route-and-recheck-01" / name / "result.json").read_bytes()
    assert sha256(raw).hexdigest() == digest
    observed = json.loads(raw)
    candidate = root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll"
    assert sha256(candidate.read_bytes()).hexdigest() == observed["candidateAssemblySha256"]
    return observed["cases"]


@pytest.mark.parametrize(
    ("case", "source", "digest"),
    [
        (
            "projection-disabled",
            "r1-authority-components-01",
            "114ef53b6cae6af2f40fdc0784eb767a7d9b634901d77e0a432c17c750bbe672",
        ),
        (
            "projection-stale",
            "r1-authority-components-01",
            "114ef53b6cae6af2f40fdc0784eb767a7d9b634901d77e0a432c17c750bbe672",
        ),
        (
            "projection-home-stale",
            "r1-projected-home-01",
            "9e277c352ffdcc3db9b223091ce0accc388f02d6be7504882cf22c0ecedb93d0",
        ),
    ],
)
def test_s29_independent_projection_refuses_both_effects(case, source, digest):
    """ADR-0061 AD19/20: deny at both effects when one disposable projection input differs."""
    rows = _s29_component_observation(source, digest)
    cases = {row["mode"]: row for row in rows}
    assert len(cases) == len(rows)
    assert cases["current"]["publicationDecision"] == "Published"
    row = cases[case]
    assert row["checks"] == 2 and row["reachedStaging"] is True
    assert row["testedThroughEffectGuard"] is True
    assert row["projectedDecision"] == row["activationDenied"] == "current_node_authority_required"
    assert row["publicationDecision"] == "Quarantined" and row["published"] is False
    assert row["stateRetained"] is True


def test_s29_ownership_bindings_reject_reassignment():
    """ADR-0061 AD19/20: check immutability separately from the effect-stage projection decisions."""
    rows = _s29_component_observation(
        "r1-authority-components-01", "114ef53b6cae6af2f40fdc0784eb767a7d9b634901d77e0a432c17c750bbe672"
    )
    cases = {row["mode"]: row for row in rows}
    assert len(cases) == len(rows)
    for case, reason in (
        ("account-home-immutable", "account_home_immutable"),
        ("project-node-immutable", "project_node_immutable"),
    ):
        row = cases[case]
        assert row["reachedStaging"] and row["schemaRejection"] == reason
        assert row["immutableAssignmentReachedEffect"] is False and row["stateRetained"] is True
        assert row["publicationDecision"] == "Published" and row["published"] is True



@pytest.mark.cer_assertion(
    "S206_PROTECTED_PUBLICATION_KEEPS_ORIGINAL_OWNER_AND_CURRENT_GUARD_BOUNDARY",
    "S206_PROTECTED_PUBLICATION_KEEPS_ORIGINAL_OWNER_AND_CURRENT_GUARD_DECISION",
)
def test_protected_publication_keeps_original_owner_and_current_guard():
    """ADR-0061 AD19/20: the original owning safeguard remains active at publication."""
    bindings = _s29_component_observation(
        "r1-initial-ownership-variants-01", "3e4a6a4755a2847aa39a2fbc2f2e492a65be7a7d68e998cb2699d48b0ae0824f"
    )
    home = [case for case in bindings if case["name"] == "account-home"]
    assert len(home) == 1 and home[0]["publishDenial"] == "current_node_authority_required"
    assert home[0]["retained"] is True and home[0]["authorityRowsReassigned"] is False

    reopened = _s29_component_observation(
        "publication-reopen-guards-01", "8693d5f7c25bfd2c88814cc27b8ec5f68a3ddcbf96fed306fa767a7b8455e0ab"
    )
    wrong_node = [case for case in reopened if case["name"] == "different-configured-node"]
    assert len(wrong_node) == 1 and wrong_node[0]["refusal"] == "node_binding_unavailable"
    assert wrong_node[0]["unchanged"] is True

    cases = _s29_component_observation(
        "disabled-role-before-effects-01", "81721af6c1698693a8fdbd765efca361cdb78c29514fc62427942b9df69f2a39"
    )
    observed = {case["mode"]: case for case in cases}
    assert len(cases) == 2 and set(observed) == {"current", "role-disabled"}
    assert observed["current"]["reachedAfterStaging"] and observed["current"]["decision"] == "Published"
    denied = observed["role-disabled"]
    assert denied["reachedAfterStaging"] and denied["disabled"] and denied["decision"] == "Quarantined"
    assert denied["published"] is False
    assert all(denied[field] is True for field in ("originalUnchanged", "activeProjectUnchanged", "ownedLeaseRetained"))



@pytest.mark.cer_assertion(
    "S206_CURRENT_COMPLETE_OWNER_IS_RECHECKED_BEFORE_ACTIVATION_BOUNDARY",
    "S206_CURRENT_COMPLETE_OWNER_IS_RECHECKED_BEFORE_ACTIVATION_DECISION",
)
def test_current_complete_owner_is_rechecked_before_activation(tmp_path):
    """ADR-0061 AD19/20: independently qualify the live owner inputs before an owned activation."""
    method = "PhaseA.Platform.Tests.NodeIdentity.NodeRoleClosureTests.S11RestoreActivationOwnerGate"
    controls = _observe_s29_control(tmp_path, method, "S206_S11_RESTORE_ACTIVATION_GATE:")
    denied = {item["mode"]: item for item in controls["denied"]}
    assert len(controls["denied"]) == 2 and set(denied) == {"other-node", "production-stopping"}
    assert denied["other-node"]["refusal"] == "node_binding_unavailable"
    assert denied["production-stopping"]["refusal"] == "production_admission_closed"
    assert controls["committedStatus"] == "succeeded" and controls["currentActivated"] is True
    for item in denied.values():
        assert all(item[key] is True for key in (
            "workspaceUnchanged", "runUnchanged", "activationUnchanged", "leaseRetained", "contentUnchanged",
        ))

    initial = _s29_component_observation(
        "r1-owned-effect-counters-01", "83086ce1ed03f272efa9dec430b49270d39391c7397e3d0532786fa5b4a3b22e"
    )
    assert len(initial) == 2
    assert {item["name"]: item["activationDenial"] for item in initial} == {
        "account-home": "current_node_authority_required", "project-node": "project_ownership_mismatch",
    }
    assert all(item["retained"] and item["activationAttempts"] == 1 and
               item["activationEffects"] == item["activationRequests"] == item["activationConnections"] == 0
               for item in initial)

    revisions = _s29_component_observation(
        "r1-authority-components-01", "114ef53b6cae6af2f40fdc0784eb767a7d9b634901d77e0a432c17c750bbe672"
    )
    for mode in ("projection-disabled", "projection-stale"):
        selected = [item for item in revisions if item["mode"] == mode]
        assert len(selected) == 1
        assert selected[0]["testedThroughEffectGuard"] and selected[0]["stateRetained"]
        assert selected[0]["activationDenied"] == "current_node_authority_required"

    import json
    from hashlib import sha256

    root = Path(__file__).resolve().parents[2]
    original = (root / "logs/s29-same-run-route-and-recheck-01/authority-transition/observation.json").read_bytes()
    assert sha256(original).hexdigest() == "712bbb76031a1b5f17fa07847caee65bbf71940c9e3940b21d81a68e7b95c9dc"
    account = json.loads(original)
    assert account["candidateAssemblySha256"] == (
        sha256((root / "PhaseA.Platform/bin/Debug/net8.0/PhaseA.Platform.dll").read_bytes()).hexdigest()
    )
    assert account["disabledActivation"] == "current_account_required" and account["retained"] is True
    assert account["alignedAccountHomeProjectionProjectAndNode"] is True and account["activeControl"] is True
