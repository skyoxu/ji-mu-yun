# VDD and Quick Dev regression admission

Authority: ADR-0041 and the owner's 2026-11-10 identity-separation instruction.
Skill admission approves the Skill package's owned bytes, never a task,
production write, RED, Q7/Q8 result, review or Acceptance. External component
qualification and native task/Knowledge checks separately control execution.
Task-specific status and paths belong in task ledgers, not this interface.

## Bounded current coverage (v3)

The source-owned catalog in `.agents/skill-baselines/policy.v1.json` (policy v2)
is the sole target and obligation inventory. Legacy suite and component lists
are derived compatibility views. Stable target/obligation IDs separate actual
ownership from required consumers; incidental status requires explicit proof of
independence. The [run-skill-regression leaf](../../.agents/skills/run-skill-regression/SKILL.md)
only calls the existing `scripts/skill_baseline.py` owner from repository root.

Its bounded public actions are `plan`, `status`, `run`, `resume` and `control`
(pause/cancel). Plan/status are read-only; execution needs exact catalog targets
and a fresh logs output, and resume names the prior terminal run. Unknown scope,
unsupported executable context, known exhausted targets and resource ownership
remain explicit associated blockers while eligible independent scope proceeds.
Primary, required component and proven incidental views are separate. A scoped
ready result is not formal full-catalog coverage, measurement, admission or S2
completion. Only the existing publisher may activate a complete measurement.

Immutable Attempts retain original candidates, argv, nonces, events, exits,
cleanup and costs. Current applicability is verified separately, including
intersecting module/class/function scope and actual assertion impact. Reuse
cannot erase a related failure, renew a budget or bypass unknown ownership.
The original failure/two-confirmation review chain and 3/2/1800/600 limits remain
with their logical execution unit; completed independent history stays archived.

New v3 execution uses an explicitly versioned source-backed recipe: an owned
fresh bytecode-read namespace and explicit repository pytest configuration,
root and conftest boundary. Declared controlled profiles also suppress automatic
site startup and optional plugins while using declared distributions. Runtime
observations are evidence, not a general external-read audit. Old v1/v2/v3 raw
argv and proof protocols keep their original readers and are never rewritten.
Notification hooks and the periodic observer read one persisted ready identity;
missing transport is not delivery. Raw unknown cleanup retains ownership and
blocks unsafe resume. All evidence remains under logs; no recovery, full run,
publication or fingerprint refresh is authorized by this interface description.

## Maintainer commands

From the repository root, use the same Python/pytest environment for the entire
candidate. The following commands use repository-relative paths on Windows and
Linux (`py -3 -B` may replace `python -B` on Windows):

```text
python -B scripts/skill_baseline.py candidate --out logs/baseline-v1/candidate.json
python -B scripts/skill_baseline.py test --candidate logs/baseline-v1/candidate.json --out logs/baseline-v1/regression --bootstrap --defer-admission
# Complete the owner-required review of this exact candidate and evidence.
python -B scripts/skill_baseline.py admit --measurement logs/baseline-v1/regression/measurement.json
python -B scripts/skill_baseline.py check
```

Before reserving a test unit, the native `test` CLI verifies that its own
OS-owned invocation satisfies the existing candidate-channel ancestor check.
Use the supported `python -u -B scripts/skill_baseline.py ...` form. On Windows,
set `PYTHONUTF8=1` only for that process when UTF-8 is needed; `-X utf8` is not
accepted by the unchanged strict ancestor parser. Unsupported or unverifiable
launchers refuse before creating the test output or any budget reservation.

`--defer-admission` retains a complete measurement without activating anything.
The later `admit` command rechecks unchanged content, predecessor, mandatory
case reports/nonces/hashes, successful unit exits and historical coverage before
atomic activation. Missing or modified measurements do not authorize startup.
It does not invent or substitute for independent review authority.

Only the first complete baseline may use `--bootstrap`. It requires both skills,
an empty admission store, and the historical optimization/source/test analysis.
There is no reset or force option. Once bootstrap state exists, deleting the
current pointer does not permit another bootstrap. Restore damaged records from
their byte-exact backup; do not manufacture a replacement approval.

For a genuine owned Skill change, prepare a fresh candidate and use the
existing regression/admission protocol without `--bootstrap`. `--skill vdd`
or `--skill quick-dev` selects the changed Skill. An external change never
requires either unchanged Skill to publish a successor fingerprint. Use the
component workflow below for runners and the native owners for tasks/Knowledge.
For a bounded diagnosis, `test --diagnostic-target <one-declared-module>` runs
only that module through the same fixture-only channel and can never write an
admission. It cannot be combined with `--bootstrap`; do not call its success a
complete regression result.

Use a fresh output directory. Keep failed results and fix relevant inputs before
retrying. Matching retries share cumulative unit costs and two failures block
another unchanged attempt. Limits are 1800 seconds total and 600 seconds without
genuine output per mandatory module, not per full round.

### One approved disk-resource recovery batch

Two disk interruptions are retained failures, not permission to reset a ledger.
After explicit owner approval and actual free space restoration to at least
512 MiB, `test --resource-recovery <logs/request.json> --defer-admission` may
measure one complete successor batch. It cannot be combined with bootstrap,
diagnosis or a partial Skill selection. The original 192/120 MiB preflight/run
floors and 1800/600 second cumulative unit budgets remain unchanged.

The request schema is `toolchain.skill-resource-recovery.v1`. It binds
`owner_confirmation` (`operation: one-disk-recovery-batch`, actual `message_id`),
the original candidate `path` and raw `sha256`, the successor's canonical
`candidate_sha256`, `output`, `platform`, `target`, original derived `unit_key`,
raw `ledger_sha256`, and exactly two distinct `failures`. Each failure binds its
native `directory` and raw hashes under `files` for `argv.json`, `request.json`,
`exit.json` and `stdout.log`. The native collector command, original candidate,
nonces and explicit `insufficient-disk-during-unit` exit must agree. A completed
case report, assertion failure, ordinary timeout, tampering or missing source
does not qualify. This is a trusted local maintainer record, not cryptographic
authentication against a malicious operator who can rewrite all local files.

The successor validation context is necessary because the repaired runner is a measured input; unchanged owned Skills do not need fingerprint publication. Only
the runner, its permanent regression file, the explicitly approved compiler
watchdog and its exact regression file, this guide, ADR-0041 and the existing
capability registry may differ from the interrupted candidate; suite targets,
policy, platform and tools stay fixed. Old cases remain and substantive new
coverage is mandatory. Original costs and failure counts carry forward under
the **original** unit keys. An exclusive persistent claim allows only one full
batch, including each declared occurrence when both Skills require the stopped
target. Space is checked again at each recovered launch. Any further failure
stops that permit; a crash also consumes it. Do not delete or edit claims.

The output retains the request, original ledger bytes, unit raw results and a
completed recovery receipt. `admit` rechecks their binding in addition to every
ordinary measurement check. Neither recovery nor an owner confirmation grants
formal task execution, changes an oracle or converts old failures into GREEN.

After successful admission, ordinary commands remain unchanged:

```text
python -B scripts/vdd/compile_plan.py --requirements <input.md> --out-dir <plan> --profile standard
python -B scripts/quick_dev/run.py --plan <plan> --slice <slice> --profile standard
```

## Fingerprints and test coverage

The `fingerprint` field binds sorted relative paths and exact bytes owned by
`.agents/skills/vdd-execution-plan/` or
`.agents/skills/quick-dev-tdd-adapter/`: instructions, internal built-in
references, schemas, assets and runtime helpers. Test directories are excluded;
a runtime import into an excluded owned test directory is rejected. Policy roots
cannot shrink or redirect this boundary. Changes to these owned bytes are real
Skill changes. External repository links describe separately owned interfaces.

`validation_snapshot` retains the complete policy-declared source/data closure,
including runner, contracts, Knowledge, local imports and parent initializers.
Suite source, AST, configuration and exact execution inputs remain independently
bound to real measurements. Changing them invalidates affected execution evidence,
not unchanged Skill admission. `runtime_fingerprint` binds external runtime
imports and shared runtime inputs; task/Knowledge data retain their native gates.
There is no persistent filesystem, permission or timestamp cache.

Legacy immutable records retain their original aggregate `fingerprint` bytes.
The reader derives the owned package view without rewriting records or proofs.
`check` verifies sealed lineage/proofs and current owned bytes only, including
when only the environment/platform changed. Missing/corrupt admission proof and
real owned changes still refuse. A public execution additionally verifies current
external runtime qualification; its errors begin `COMPONENT_VALIDATION:runtime:`.

The authenticated fixture broker still verifies its real OS ancestor, key,
candidate identity, exact entry bytes, live owned identity, complete validation
snapshot and fixture scope on every request. It never grants formal task authority.

### Independent external runtime qualification

For policy v2, mandatory component checks are derived from the sole catalog in
`.agents/skill-baselines/policy.v1.json`; the legacy v1 reader retains
`.agents/skill-baselines/component-checks.v1.json` and its original suite semantics. Maintain this external policy
with actual affected-consumer/source review; it cannot redefine Skill ownership.

```text
python -B scripts/skill_baseline.py candidate --out logs/runtime-review/candidate.json
python -B scripts/skill_baseline.py test --candidate logs/runtime-review/candidate.json --out logs/runtime-review/targeted --component runtime --workers 3
```

This uses the existing owned-process frozen runner, nonce/case collector,
cumulative budget, physical coverage and cleanup validation. It runs the declared
component targets, leaves other Skill regression obligations pending, and writes
only `.agents/skill-baselines/runtime-components/`. No Skill pointer or fingerprint
is published. Qualification binds current external runtime bytes, relevant test
and transitive import inputs, interpreter images/installed inputs, tool versions,
and the original frozen environment/history. Unobserved, failed, unknown-cleanup
or corrupt evidence cannot qualify; failed attempts are never replaced by one
later green result. Component histories and all original raw evidence are retained.

Subsequent unrelated task/Knowledge edits do not expire that qualification.
Changed runtime/test/environment inputs require their own targeted validation.
Legacy Skill records without the new independent runtime environment binding may
require this component qualification once; their Skill admission remains valid.
Do not mistake a partial component session for full Skill regression or task
completion. A full regression may reuse those actual results only through the
existing same-candidate, same-frozen-context continuation protocol.



The first baseline covers optimizations integrated through the actual 8-24 and
8-05 merge ancestry plus later main. The versioned `.agents/skill-baselines/bootstrap-history.v1.json` maps each
optimization family to required test nodes, records the fixed historical bounds
and hashes the retained source analyses under
`logs/toolchain-skill-baseline-20261029/`. Bootstrap refuses missing/changed
analyses and any family without mandatory executable coverage. The immutable
bootstrap record retains that mapping. This validates traceability, not the
semantic completeness of historical analysis. Legally replaced code is not restored.
The original Package B delivery corpus retains all 77 unmodified assertions
and runs against published commit `5197679049e709ea9d22212aacc6c09067b50ec1`.
Its exact old runtime-byte oracle is delivery-scoped, not a prohibition on later
authorized maintenance. The historical regression retains native child reports,
all 77 selected cases and all 231 successful phases. Historical replay never
counts as current-fingerprint behavior proof. All 39 functions without the old
native/child byte oracle also run unmodified on current source. The remaining
38 mixed or byte-only functions retain current instruction, dependency, scope
and source/atomic-binding checks in `test_current_toolchain_quality_contract.py`;
current native suites exercise reuse, RED refusal, real production refactor,
Q7/Q8 and delivered-input integrity separately. The per-case mapping in
`.agents/skill-baselines/package-b-current-coverage.v1.json` records the exact
original predicate, temporal reason and mandatory current witnesses; mapping
alone is not execution evidence or proof of semantic completeness. Full Git history
including the pinned commit and its original baseline is required. No Git
checkout/worktree switch or old-success receipt substitution is used.

Current package unit/fixture modules and declared shared-consumer modules are
mandatory. The Knowledge query module verifies the retained Windows ZIP against
its actual immutable run commit, not current changed runtime bytes. Passing that
archive reader on Linux proves archival integrity only; new current fingerprints
have no new Windows execution evidence. Normal query/permission, source-drift,
UTF-8, cancellation and subprocess tests still run against current code.
Each selected case must have successful setup/call/teardown, with no
skip, xfail/xpass, collection error, ambiguity, timeout or missing report. Tests
which deliberately exercise a failing child must themselves prove that rejection;
a skipped required outer case never counts as success.

A genuine owned Skill change requires substantive behavioral test growth over
its approved predecessor. Changes solely to external code, test configuration,
task extensions or Knowledge never trigger that Skill-core rule; their own
affected validation/evidence contracts still apply. Static checks reject deleting existing test bodies,
weakening/replacing their assertions, and rename/copy/comment-only increments.
Declared pytest display `ids`/`id` and CER identity marks do not make an
otherwise copied case new; actual parameter inputs and assertions remain bound.
The supported enhancement form preserves an existing body and appends genuine
assertions, or adds a distinct behavioral case. A changed helper, complex
refactoring of a test, or arbitrary logical equivalence is not mechanically
proved by AST comparison. The maintainer must review oracle/fixture semantics;
passing tests and extra assertion syntax alone are not a semantic proof.
Bug repairs retain pre-fix failing process results and post-fix passing results.

## Candidate-only evaluation

An unadmitted candidate can run only through the regression runner. A temporary
authenticated parent/child channel binds the frozen candidate, live OS-owned
runner ancestry and current disposable fixture root. An arbitrary environment
value or generic skip flag grants nothing. Candidate native commands cannot
target formal task output or production write paths outside that fixture.
Protected path options in this channel must use one exact `--flag value`
occurrence. Equals forms, abbreviations and duplicate protected path options
are rejected before native execution. This does not alter ordinary admitted
CLI syntax.
The channel is not a persistent service, an OS sandbox or protection against a
trusted maintainer deliberately rewriting the gate itself.

The runner reuses the existing structured pytest case observer, preserves raw argv,
output, JUnit and case reports, and verifies unchanged candidate bytes after the
whole required suite. It then writes immutable proof/record files and atomically
activates the pointer. Formal startup rechecks content, suite/runner identity,
proof integrity and predecessor/test-increment lineage. A failed test or a
measurement without all required results produces no admission. Baseline reports
use a distinct schema and do not replace native task execution/dependency proof.
The outer regression observer does not install a second dependency-read auditor
around task tests; the task execution collector remains unchanged.

Pytest removes only each successful case's own `tmp_path` using its supported
`tmp_path_retention_policy=failed` setting. Failed case fixtures and all outer
reports remain. A resource monitor stops the owned process tree before the disk
is exhausted; a resource stop is a failed unit, never a pass.

Only this runner's disposable test scratch may be removed after successful
collection; raw test reports remain. It never cleans another task, old evidence,
device configuration or a business workspace. Keep sufficient space before each
module. On interruption, preserve partial outputs and admission state; do not
reinterpret partial results as approval.

## Platform and trust limits

Admission is platform/Python-family scoped. Linux fixture/native Python tests do
not prove real Windows ACL, Job Object, Runner, process ownership or deployment.
Windows requires its own actual supported-platform execution before approval.
The registry is a single trusted-maintainer integrity mechanism, not external
PKI or an adversarial custody system. Private configuration is not published by
this mechanism. Nothing here authorizes GitHub push, PR, merge or deployment.

## Complete historical capability reconciliation

The first admitted candidate proves its recorded current regression, not by itself every historical optimization. The expanded [capability baseline](toolchain-skill-capability-baseline.md) starts at the first 8-05 seed, includes 8-24 and all reachable changes to the fixed main cutoff, and records explicit retirements, current owners and permanent witnesses. Its full commit ledger distinguishes incidental references from effective capability changes. Keep the original first-bootstrap history immutable; later corrected coverage and changed content use the existing successor/increment path, never a reset bootstrap.

The CH456 fresh CI harness now performs candidate, full guarded test, admission and check before normal metrics. A failed mandatory case exits before admission. The checked-in sequence is also exercised locally by the tiny real runner; that wiring evidence does not claim the Windows job or live model metrics were run. This reconciliation is reviewed in the current work session on the existing branch, not through independent A/B sessions.

## Portable publication regressions

Query regressions must not borrow a device's current Knowledge generation. The
fixture preparer uses immutable main Git objects, the unchanged registered
policy, and the existing native request/producer at a fresh pytest-owned root.
It performs the real evaluation and publication verification there. The real
repository's catalog, projection, index, device configuration and maintainer
request are neither read as fixture inputs nor published by the test. The
explicit preparer CLI remains a separately bound runtime/validation input; no copied policy,
forged current pointer or test-only publication bypass is used.

Historical V3 replay retains its original plan/snapshots and oracles, but runs
its real advice lookup in that isolated data fixture with the public source
files that Locator returns. Complete repair input identity is checked after
ordinary read-only admission and before querying; invalid input must not depend
on a running device publication to be rejected. Valid input continues through
the existing query, source, permission and behavior gates. This test setup is
not permission for BMAD or an agent to publish the actual repository Knowledge.

## Independent Knowledge binding maintenance

ADR-0041's 2026-11-08 decision supersedes the old full-remeasurement-only data
refresh rule. The owner's 2026-11-10 instruction further separates all Knowledge
data/policy from the two Skill identities. Native publisher/source-selection,
eligibility, policy and integrity checks remain Knowledge authority. Their
checker/publisher code is separately bound runtime content, never silently merged
into the owned Skill fingerprint. Legacy certificates and failures remain intact.

After authorized native Knowledge publication, use the independent owner:

```text
python -B scripts/knowledge_binding.py check
python -B scripts/knowledge_binding.py update
```

`check` returns current/unbound/stale-binding only after the existing native
publisher has verified generation layers, evaluation, source/main identity,
policy and maintainer publication request. `update` binds both VDD and Quick
Dev to that valid data in append-only logs/knowledge-bindings records and a
separate .agents/knowledge-bindings pointer. It performs no Knowledge publication,
Skill candidate/test/admit or task execution, and does not rewrite prior
admission. Policy/eligibility/selection changes and unverified data reject;
they require their owning review. Corruption is never repaired by replacing
a hash. A check/update cannot override a global user hold on fingerprint work.

Execution owners retain per-read-set source identities. Data refresh invalidates
the executions that actually depend on changed bytes; it is not current proof
for old runs or a reason to rerun unrelated Skill suites. A code/checker/schema
change still requires ordinary Skill regression and admission once functional
work is finished and the user hold permits it.

### Interrupted baseline module accounting

ADR-0041: the baseline runner records an active, nonce/output-bound reservation
of the remaining 1800-second allowance before spawning each mandatory module.
The reservation is not observed elapsed time. A normally completed module
settles its measured cumulative cost and failure count; an unresolved reservation
blocks reentry before output creation or process launch. It cannot be cleared by
the disk-only recovery permit. Preserve partial outputs and original counters.
For the already stopped `logs/d02/quick-dev/115` only, conservative maintenance
closure may retain the known cost, count the observed interruption, and reserve
the entire unknown remainder with its original nonce and ledger preimage. This
does not fabricate a native exit/case report or permit retry of that old unit.
Any relevant source successor still requires the ordinary candidate, complete
mandatory tests, exact review and admission; no bootstrap or budget reset.

## Explicit test-contract succession

ADR-0041's 2026-11-08 decision supports approved contract changes without
silently weakening the additive guard. The repository-owned versioned
`.agents/skill-baselines/test-contract-migrations.v1.json` binds an Accepted ADR,
old source archives, exact old/new test identities, retained protections and
every old assertion's current mandatory witness. Entries explicitly distinguish
preserved protection from superseded implementation detail. All unlisted
changes still fail the ordinary additive check. A registry entry cannot replace
an unknown/different predecessor or remove an unrelated test. Its archived
original module bytes must equal the immutable predecessor suite file hash,
including its in-module fixture/helper context; equal function AST alone is insufficient.

Original modules are retained byte-for-byte under test-contract-history as
`.py.txt` data. They are parsed without importing or collecting them. Candidate
creation seals the matching registry/ADR/archive text and witness identities
inside the suite. Measurement, admission and later lineage revalidate that
sealed proof against the same measured content and mandatory case inventory;
old records never read a newer registry to obtain an exception. Normal complete
successful case reports remain required, with no skip/xfail or historical-pass
substitution. This is a traceable maintenance mechanism for a trusted single
maintainer; AST and assertion maps do not mechanically prove equal strength.
Review the rationale and both original/current predicates when changing them.

The present migration retains all Knowledge corruption controls and puts them
at their actual owner: executable/eligibility/admission defects fail Skill
checks; publication/layer/request defects fail independent Knowledge binding.
The former full-remeasurement-only data oracle is superseded. Business-path
auto-grants become no-default controls plus source-bound explicit task tests;
cache immutability, duplicate refusal and owner/role separation remain current.
No regression, Knowledge binding update or fingerprint publication is performed
by preparing this registry. User execution holds continue to control timing.

Task observations use the generic `scripts/task_ledger.py` owner; the task
importer owns proposal data and does not enter the Skill fingerprint. See
[Task ledger and extensions](task-ledger-and-extensions.md) for initialization,
reading, append-only maintenance, stale inputs and task-extension v2 bindings.
This diagnostic path grants no native status or Skill admission.


## Controlled frozen-candidate continuation

ADR-0041 (2026-11-09) adds an optional path; existing complete ordinary runs
remain valid. Prepare a candidate through the normal CLI, then run:

```text
python -B scripts/skill_baseline.py test --candidate logs/candidate.json --out logs/frozen-first --frozen-session --defer-admission
python -B scripts/skill_baseline.py test --candidate logs/candidate.json --out logs/frozen-retry1 --resume-from logs/frozen-first/session.json --retry-target scripts/tests/test_exact_module.py --defer-admission
```

Use the exact declared target, fresh output and latest terminal session. One
target may occur in both skills; only its failed/unconfirmed occurrences run.
Previously passed occurrences keep their original nonce, path and raw report.
Each attempt has immutable request/argv/exit/stdout/JUnit/case-report and budget
start/end evidence. The original shared candidate/target/platform budget is
never renamed or reset. Three attempts maximum per logical unit and the native
two-failure stop both apply. An active reservation or unknown process result
blocks continuation. Do not remove a claim or reservation to enable another run.

A real assertion failure needs two consecutive complete passes, then explicit
impact review. A review-only continuation does not execute tests or spend a new
allowance. Its `--retry-review logs/review.json` document has schema
`toolchain.regression-retry-review.v1`, candidate_sha256, context_sha256,
authorizes:[], and units keyed by the exact logical `skill:index`. Each row binds
attempts_sha256 (canonical JSON of the complete attempt list), decision
`accept-recorded-intermittency`, a nonempty impact_assessment, and nonempty
protection_evidence path/SHA-256 references to retained JSON evidence under logs.
Assess the concrete defect and safety impact; a claim alone does not establish
protection. No fixed category system or blanket waiver is required or provided.
Unresolved safety, source/permission, verification and cleanup defects stay blocked.

Only a complete session can emit measurement.json. `admit --measurement ...`
revalidates current input/environment identity, every original attempt and
cumulative budget lineage before normal publication. Admission stores a hashed
continuation certificate including prior_failed_attempts and quality
`prior-failures-retained` or `clean`; startup checks this sealed history as well
as the normal successful case proofs. No failed attempt is rewritten as passed.

The frozen scope includes ordinary repository files (including ignored files),
bootstrap analysis inputs, raw Core candidate, interpreter bytes and flags,
installed distribution contents/metadata, import search path, Git identities,
and a digest of the environment (secret values are not stored). Logs, admission
outputs and standard interpreter/cache directories are derived outputs, excluded
from the ordinary input walk. If a test consumes fixtures there, declare them
before the first run using `--frozen-inputs logs/inputs.json` with schema
`toolchain.regression-inputs.v1` and roots:[exact repository-relative files or
directories]. These readonly declarations confer no permission. Reparse inputs
are rejected. This explicit scope is not an arbitrary filesystem read auditor;
external mutable services or undeclared derived-directory inputs do not qualify
for reuse without an adequate frozen input contract. Network state is not proof
of a stable environment merely because variables match.

Source, test input, environment or predecessor changes reject reuse before
launch/admission. Legacy artifacts without this full continuation
contract remain historical evidence; this feature does not import their
passed counts into a new candidate. Once a candidate has a frozen origin, the legacy ordinary run/measurement path
cannot bypass that history. Continue and admit within the producer root and
environment; copying an in-progress session to another checkout is not reuse
of the same context. A new runner mechanism changes external runtime/validation inputs and
requires its own affected component qualification. Only an actual owned Skill
change requires a new Skill-core admission.


## Bounded three-worker frozen regression

The owner-approved default for new frozen measurements is three workers.
`test --frozen-session --workers 3 --defer-admission` uses one coordinator to
record session results and scheduling events. Every launched attempt receives
its own authenticated broker, scratch directory, nonce and raw receipts.
The existing candidate-channel ancestor, live source, permission and full
inventory checks remain mandatory. Ordinary/diagnostic runs remain serial;
`--workers` is accepted only for frozen measurements and continuations.

`regression_execution.parallel_targets` in the existing baseline policy names
reviewed independent modules or exact declared selectors. Unregistered targets
are global serial barriers: the coordinator drains other work before starting
one and starts no peer until it finishes. The initial safe set comprises the
39 read-only Package B selectors, pure semantic bundle validation, model config
temporary-directory tests and isolated task-ledger fixtures. Historical copies,
watchdog/timing tests, shared repository mutators and unreviewed targets remain
serial. The explicit slow independent subset is described below. This is not a claim that all units are
independent or that three workers imply a threefold speedup.

The budget key still binds candidate, exact declared target and platform,
including shared targets required by both Skills. The coordinator never
dispatches that key twice concurrently. All native unit entry paths also take
an exclusive per-key filesystem lease, so a competing ordinary/diagnostic
entry cannot overwrite a reservation. Cumulative costs, failure counts and
1800/600 second limits stay unchanged. An active reservation or crashed lease
is retained and blocks work; there is no stale-PID takeover or automatic reset.

The worker count and effective reviewed target set are part of the frozen
context. A continuation cannot switch that profile, root, environment or
candidate to reuse evidence. Every real failure remains in its original history.
Cancellation stops submission and signals owned workers; all in-flight workers
are drained before the coordinator returns. Abrupt controller loss retains
unknown attempts, budget reservations and claims. Missing verification or
cleanup never produces a passed unit or admission.

Each frozen unit records read-only owned-Job CPU, peak memory and process
metrics when available. Sampling does not change Job limits or cleanup guards;
cleanup CPU after the last sample may be excluded. Unsupported metrics are
reported as unavailable. Scheduling receipts and metrics are diagnostic:
native case inventories, nonces, complete cleanup, budget lineage, retry review
and normal admission remain the authority. No old result is imported across
changed candidates or execution profiles.


## Physical execution and logical coverage (v2)

An explicitly reviewed exact target in `regression_execution.deduplicate_targets`
may satisfy multiple mandatory Skill obligations with one physical execution.
This list defaults to empty. No module/selector substitution or target wildcard
is inferred. All grouped obligations must declare identical case inventories.
The frozen execution profile binds this list, worker count and parallel targets;
changing any of them requires a new candidate/context and fresh evidence.

The v2 session retains every logical `skill:index` unit and a canonical physical
group map. Group identity binds the candidate, environment/context, exact target,
each Skill fingerprint, suite and case inventory. Each physical attempt binds
its group, unique execution identity, attempt index, owned producer/executable,
nonce and complete coverage-obligation list. Alias units must project exactly
the same attempt history/state. A nonce is unique between physical attempts;
it may appear in multiple logical proofs only through that verified map.

The producer, resume validator, measurement, portable continuation certificate,
admission verifier and startup proof verifier enforce the same contract. Missing
obligations, changed members, independently reused nonces, unequal case digests,
altered projection histories and unrelated proof claims fail closed. The normal
complete inventory, exit, reader, cleanup, source and budget checks still apply.

One physical failure fails all grouped obligations. Retry limits and cumulative
budget apply once to that physical attempt; the original failure never disappears.
Two complete consecutive confirmations and the existing bound impact review are
still required. The review names physical representatives and covers their full
immutable histories. The full logical coverage remains mandatory for admission.

Candidate input is stored once at a content-addressed immutable logs path. Each
worker keeps its own broker/key/context, scratch, nonce and receipts while reading
that exact candidate blob. Compact v2 checkpoints bind its raw and semantic hashes;
they do not rewrite the full candidate on each completed obligation. Native child
authentication still recomputes the enrolled subject and verifies live ancestor,
source and permissions. Changed/missing shared input blocks resume and admission.

`--frozen-target TARGET` may select pending targets for a focused first batch or
continuation. The complete logical obligation map and frozen context remain
unchanged. A partial batch cannot publish a complete measurement/admission. Valid
completed attempts are reused only in that same candidate/context; unknown or
unsettled results remain blocked. This is not cross-candidate evidence reuse.

Model notification is task orchestration, outside either Skill fingerprint.
Normal progress and already authorized execution stay in the local controller.
Decision hooks and one five-minute fallback observer share a durable event ID,
consumer and claim; delivery grants no approval. Local safety/cleanup precedes a
control-blocked event. An event file is not proof of idle-model wake capability.
The task operator must qualify a real transport or retain the fallback observer.


## Current and future Skill subjects and consuming entries

The existing policy `skills` map declares each subject's `owned_root`, consumer
`entry`, validation roots and mandatory suites. Historical aliases remain readable
without re-registering or rewriting their admissions. A new subject's sealed
candidate retains its owned directory: changing/removing an external policy row
does not revoke unchanged, historically admitted core bytes. External entry,
runtime, task and Knowledge qualification remains separate.

For a new subject after repository bootstrap, select only its candidate and use
`test --enroll` (optionally `--defer-admission` and the existing `admit` step).
This executes all its declared suites and preserves existing result/nonce/budget
rules. Publication appends its first reference to `current.json.enrollments` and
its normal platform scope under the existing publication lock. The original
`bootstrap.json`, other subjects' references and historical records stay intact.
Later updates follow ordinary predecessor/increment lineage to that first anchor.
This is no registration service and grants no production execution authorization.

Candidate fixture entry permission is explicit: existing `plan` and
`implementation` profiles retain their checks; an independent entry can use the
`paths` profile with declared `path_options` and nonempty `required_paths`.
Only those exact separated options are accepted, once each, and all supplied
paths must remain in the active private scratch. Unknown subjects do not fall
through to an existing consumer. This trusted-maintainer channel is not an OS
sandbox or a grant for task extensions to override safety or completion rules.

The baseline collector imports the shared `scripts/skill_case_collector.py`,
whose typed report/subtest observation retains the original behavior. It no
longer imports a different Skill's owned collector. Existing owned copies remain
unchanged for their own historical/native consumers.

Knowledge bindings describe content independently of a consumer registration
list. Legacy label lists remain readable; label-only differences do not expire
the content binding or force publishing Knowledge or any Skill fingerprint.
Native publication/source verification and dependent execution invalidation
remain in effect.

## Reviewed slow independent targets

`independent_targets` is an explicitly ordered subset of reviewed parallel
targets. Only this subset may move before the original serial barriers; it
must have no dependency on another target's outputs or shared mutable state.
All remaining serial targets retain their relative order and never overlap
any worker. The source/environment, full execution profile and physical
coverage contract stay frozen. No heuristic/name match grants independence.

The measured dominant Knowledge query and baseline/continuation fixture
modules use private temporary repositories, independent brokers and ephemeral
ports. Their immutable shared source/Git inputs permit exact-target dedup and
independent prioritization. The first native slow batch is a resource review
boundary; historical timings are planning evidence, not peak-resource proof or
a promised speedup. Actual Job CPU/peak memory and class-8 cumulative IO are
recorded. Reserved ExtendedLimits.IoInfo fields are not IO measurements.
Actual repository mutators, watchdog/resource-sensitive and unknown targets
stay serial. In particular, the handoff fixture temporarily mutates a real
repository test source and cannot overlap other targets.


## Native cross-root legacy-failure bridge

ADR-0041 and `spec-i07-native-bridge.md` authorize a bounded implementation;
verification uses only newly created disposable pytest roots. Real K185/j6 is
still running with an unresolved other serial reservation and is not eligible.
This interface neither synthesizes terminal observations nor performs recovery.

The internal API is `skill_baseline_native_bridge.prepare(api, current_root,
Origin(original_root, session_relative_path, exact_original_target,
current_inputs=optional_current_relative_declaration))`. There is
no absolute-root CLI option and no general command/token/owner-credential input.
All relative artifact paths retain the ordinary containment/reparse checks.
Preparation requires a native terminal v2 owner, complete original integrity and
settled full-run banks, enough original retry allowance, and one supported exact
current catalog unit. Unresolved, unknown or related resource leases remain
barriers; only the qualified independent native foreign leases described below
may be excluded. Complete metadata uses local effective inputs. Unknown metadata retains the existing strict native frozen-current scope
through a versioned candidate/full-context sidecar; it is never relabeled complete. Its
persisted target ID is used directly. Missing/ambiguous units and unknown facts
reject before claim/index writes. An archive copy is not another budget owner.

The original `continuation-claim.json` is created exclusively and blocks a second
child across roots or legacy routes. The current root receives a versioned bridge
index and v2 lineage. Current dispatch uses ordinary `run`/`resume`, exact catalog
selectors and the existing coordinator/collector/owned Job. The unresolved legacy
unit must be requested in full; independent targets remain allowed. The executor
locks the original full bank domain and rechecks current facts before reserving,
starting or settling. Foreign leases require actual native terminal, source,
isolation and nonconflicting scope/resource proof to be excluded; otherwise their
impact stays unknown. They are never removed or taken over. No original balance is
copied into a current-root bank, and an existing same-key local physical bank/lease
is a conflict even if its bytes match.
A partially written claim/index/lineage or unknown cleanup remains blocking;
there is no automatic rollback, timeout unlock, PID takeover or recovery CLI.

Native v4 Attempts carry `toolchain.native-regression-budget-owner.v1`; current
source/output/argv/candidate stay distinct from the original owner root, sealed
v2 session, failure and key. Cross-root reservations use v2 with explicit
execution_root. V2 lineage stores `legacy_origin` as an original-format reference,
not a fabricated v3 Attempt. All shared proof consumers revalidate the originals,
actual bank chain, current effective inputs and required coverage. An unrelated
whole-candidate change may preserve this unit's applicability; related source,
profile, inventory or impact changes cannot. Raw historical identities stay intact.

After two distinct complete native confirmations, the explicit review schema is
`toolchain.regression-retry-review.v2`: target_id, legacy_origin_sha256 (canonical
bridge reference), attempts_sha256 (complete current lineage prefix),
candidate_sha256 (the last confirmation), context_sha256 (canonical mapping of
that Attempt's group IDs to input contracts; frozen-current mode also binds its
versioned context reference), nonempty impact_assessment,
nonempty protection_evidence references and authorizes:[]. A wrong/absent review
cannot produce measurement. Review-only reentry starts no process and charges
nothing. Subsequent independent events follow normal v3 scope and new event
banks; the reviewed old bank/failure/prefix remains unchanged.

The real publisher still checks current identity, all necessary obligations and
exact predecessor before activation. Source/certificate/startup readers share
the same verifier. No isolated admission updates the production pointer. The new
mandatory bridge witnesses are registered in the existing source catalog and
capability mapping; registration is not a fingerprint refresh or admission.

For an unknown cohort the first current native owner, while holding the original
bank leases, seals `toolchain.native-bridge-frozen-current.v1` using the existing
full `context()` semantics. Explicit `current_inputs` uses the existing
`toolchain.regression-inputs.v1` declaration and current bytes. If the old full
session declared extra inputs, the unknown/frozen path requires an explicit
current declaration rather than guessing that every old input belongs to this
unit. The existing schema may express an empty current mapping when legitimate
and source-supported; declaration accuracy remains the existing maintainer duty,
not an external filesystem-read audit. Explicit inputs on a complete cohort also
select the bound frozen-current mode and are never silently ignored.

Both confirmations and review-only reused claims revalidate the current candidate,
full frozen context, declared inputs and native case facts. Review-only starts
zero processes and adds zero charges. Candidate/context/derived-input drift and
corrupt snapshot references reject reuse. Explicit service-current-execution
requirements are retained; identical snapshots cannot satisfy them. Ordinary v3
unknown behavior is unchanged. Complete cohorts retain local unaffected reuse.

The bridge seals the old report's actual node/parameter inventory. Native current
confirmations must retain every required original node as well as all current
cases; static function names alone are insufficient. Missing parameter cases
produce verification-incomplete evidence with actual raw exit/report and charged
cost preserved. The normal two-failure stop can therefore prevent another launch.
A different unresolved original event cannot be erased by selecting this Origin.
Shared source resource/scope/lineage leases consult the actual original active
bank, so unknown cleanup retains them as well as the original budget lease.

Preparation uses existing current scope/lineage mutexes and writes
`toolchain.native-regression-bridge-intent.v2` with state `preparing` before the
original single-child claim. If the cross-root commit fails, related ordinary
runs stay blocked without native launch; no automatic takeover or reset occurs.
The full old Session is verified, while selected-unit case/consumer mapping
includes only subjects that actually contain that unit. Descriptor faults remain
target-local. Current run reuse passes `live=True` to snapshot applicability;
historical `live=False` readers continue to verify the original sealed evidence.
After review, context-only drift creates a normal fresh v3 event.

Other failed units found in that same sealed original Session are retained as
`toolchain.native-regression-failure-link.v1` entries in their existing
`logs/skill-regression-bank-links/<target_id>.jsonl` streams. Each read-only link
binds selector/stable ID, original owner root, Session reference, unit keys, exact
Attempt-prefix digest and original bank key with `authorizes:[]`. It does not
permit execution of another unit. Related live consumers report
`regression-related-original-failure-needs-owner-confirmation`, including an old
otherwise valid measurement/certificate and parent/child selectors. The bank is
read from its explicit original owner, never inferred as current zero balance.
Historical reads remain sealed and read-only. Unknown related link versions
reject with `regression-bank-link-schema`; unrelated links do not block a unit.
The association survives a broken selected bridge index; the selected unit's
review does not close another unit's failure. No multi-unit recovery is added.


### Native bridge review-loop identity and partial publication

New preparations use `toolchain.native-regression-bridge-intent.v2`, extending
v1's preparing scope with `affected_scopes` for every verified related failure
before any per-unit link append. V1 intents remain blocked by their original
scope. Interrupted v2 preparation blocks all declared scopes in dispatch and
live measurement/certificate/admission/startup; unknown related versions reject.
Independent targets remain usable. Pending records and partial links are kept;
there is no automatic rollback or multi-unit recovery.

`toolchain.skill-unit-lease.v2` acquisition IDs are produced by the existing
exclusive open and sealed in `toolchain.native-lease-acquisitions.v1` native
request receipts. The exact same retained bank/resource acquisition, matched
to its native Attempt nonce, is required for independent lease exclusion.
A newly acquired lease with the same PID, key or output cannot borrow old
terminal proof. V1 leases stay historically readable and lack exclusion proof.

FROZEN native execution writes `input-stability.json` using
`toolchain.native-bridge-execution-stability.v2`. Shared consumers retain its
full-context end result permanently. Restoring inputs cannot make an observed
drift green; permitted fresh retries still charge the same original bank.
Legacy originals lacking this boundary remain authentic historical facts and
are locally inapplicable for current FROZEN coverage. Explicit FROZEN inputs
also apply when catalog metadata is complete. Service-current-execution
requirements cannot be satisfied by reused snapshots.

A lineage preserves `legacy_review` when a later normal v3 event publishes its
existing v1 `review`. Both immutable prefixes are reverified independently;
the original v2 failure, review, bank and costs are never replaced or reset.
These corrections change no CLI, owner authority, production admission or
fingerprint publication permission.


### Native bridge local blockers and unavailable end facts

The existing requested plan keeps bridge failures local to their actual physical
groups and consumer obligations. Preparing/unknown descriptors, absent lineage
and busy original owners produce incomplete claims while independent groups in
the same request continue. Planning equivalence failures are recorded with the
versioned `toolchain.native-bridge-plan-blocker.v1` object, never current success.
Required coverage and live publisher/startup verification retain those blockers.
LOCAL execution rechecks its existing catalog and input contract while holding
the actual original banks, before reservation or native start. It does not
require equality of the complete current candidate.

Unreadable, undecodable and empty bank-link streams reject their known filename
or catalog scope. Unrelated streams do not acquire global authority. Valid row
metadata and explicit scope associations retain their original protection.

STABILITY v2 adds availability=observed/unavailable. When the sealed context
cannot be read at the native end boundary, unavailable preserves its exact
path/raw hash, stable=false and an error, with absent digests represented as
null. Actual elapsed cost and observed assertion outcome still settle once;
confirmed cleanup/reader facts remain confirmed. Authenticity rejects while the
context is missing, and restoration cannot turn this negative end fact green.
Historical STABILITY v1 and missing-boundary originals keep their original
historical meaning. A successful stability fact cannot carry an error.

Budget-end evidence is persisted before clearing the active reservation. Failed
end/ledger publication does not authorize completion or lease release; existing
unsettled constraints remain. No real K185/j6 recovery is authorized. Cross-root
physical sharing of externally named resources remains unverified; this change
adds no identity mapping, blanket dual-root locks or new global gate.


### Native bridge unverified end observations

If a native Attempt has ended with an unavailable negative STABILITY v2 fact,
but its context cannot be authenticated, the coordinator retains the immutable
Attempt and exact artifact references as
`toolchain.native-regression-unverified-observation.v1`, with `authorizes: []`.
The associated lineage entry stays incomplete and pending authentication. It
cannot be used as historical proof, current passed coverage, review closure or
producer-owner authority. Shared proof consumers continue to require full
Attempt verification. Restoring context bytes leaves the negative end fact
incomplete. The pending scope cannot be retried to lose or repeat its cost;
independent groups continue, including status/resume/observation paths.

Physical metrics report actual observed starts, nodes and phases and distinguish
authenticated Attempts in versioned non-authorizing accounting. Reservation and
lease constraints remain after any additional budget-end/ledger write failure.
Malformed descriptors and lineages use only catalog-proven filename scopes and
valid explicit hints; associated corruption rejects without poisoning independent
targets. No new owner recovery, receipt requirement or publication right is added.


### Legacy confirmation eligibility and typed context capacity

Both confirmations closing a legacy failure are independently authenticated v4
Attempts for the same legacy Origin, original bank/owner and full logical unit.
Current review/live closure requires both FROZEN end boundaries to prove complete
stable execution. Missing-boundary originals remain historical facts, including
sealed historical coverage/certificate reads. LOCAL has no FROZEN boundary or
full-candidate equality requirement; later ordinary v3 events keep their existing
review contract. Review impact_assessment must be an actual nonempty string.

Frozen-current v1 JSON is read and written through the same dedicated context
reader. The existing 64 MiB snapshot allowance excludes its fixed envelope and
newline; native handoff verifies readability before reservation. Generic JSON
retains its 16 MiB limit. End-context Git nonzero/timeout produces a negative
stability fact and actual cost rather than discarding known native observations
or cancelling independent work. The observation diagnostic is
`diagnose-attempt-authentication`; observations still grant no proof authority.
Known live declaration/context errors after strict historical validation yield
existing false/incomplete applicability. A persistently corrupt incidental input
does not cancel independent primary coverage, erase cost or grant current green.


### Authenticated broker timing diagnostics

ADR-0041's bounded I07 increment appends toolchain.fixture-broker-timing.v2
rows to the existing channel-local broker-timing.jsonl after authenticated
accept. request_started_monotonic is sampled after the handshake, before
request polling/decoding; accept-queue time is outside this observation.
accepted=null means no validation decision formed; true/false is the actual
decision. failure_stage names a guard or interrupted stage. send_status records
the single send call, never confirmed delivery. Safe exception_type/reason and
partial stage elapsed_seconds survive validation or send errors. authorizes
is always empty. V1 rows remain immutable/readable. Idle accepts do not log
requests; diagnostic write failures do not alter processing or propagate over
the original result/error. Forced process loss may prevent a final row.

All original authentication, ancestry, fresh content/fixture checks and
five-second windows remain in force. Timing is diagnostic only, not an
Attempt, terminal, cleanup, budget settlement, admission or historical root
cause proof. Fault-injected protocol mechanisms and new isolated native
interface evidence must be reported separately from original-owner facts.


### Workflow budget event and ledger physical I/O

ADR-0041's bounded I07 repair applies the existing Win32 extended physical
spelling throughout workflow_unit_budget's event/ledger/report lifecycle.
Logical environment paths, scope and argv identities retain ordinary spelling.
Two actual supervised calls at one directory read and accumulate the same ledger;
a missing event-owner directory still fails instead of being created by a child.
This changes no total/idle budget, cleanup, authentication or recovery authority.

The exact source-cache interfaces use original pytest tmp_path basenames when
proving the observed 263-UTF16-unit event geometry. A candidate/input-bound fixture
call hook can preserve actual nested logs before normal successful tmp_path
teardown. Such copied bytes retain their original logical-path/hash mapping and
are observational evidence, never another owner or rewritten original history.
Fresh isolated passes do not close the original owner, original114 or the full
original eleven-node unit. Production admission and fingerprint pointers remain
unchanged.


### I07 review-loop capture and compatibility limits

ADR-0041's bounded iteration 1 preserves a final ledger filename lexically when
adding Win32 physical spelling; checkpoint replacement therefore replaces that
entry rather than following its symlink target. Event identities remain logical.
Broker v2 may include a safe optional error_code alongside its unchanged reason;
older v2 rows remain valid. Invalid non-object JSON is safely refused without
ending service for the next request. Unknown client labels never enter diagnostics.

The isolated source-cache witness records incomplete capture independently of
the original call outcome. Complete local manifests bind actual event/report/
ledger byte hashes and source/copy paths to the testcase's existing sealed JUnit
property. Readers authenticate the Attempt first, compare that sealed digest,
rehash copies and require logical sources in its own scratch. Jointly replacing
copies and their self-reported manifest or exchanging Attempts cannot substitute
for the seal. Report exit/reason and finite cumulative costs follow actual event
time, not UUID spelling, and the final report agrees with its ledger. Diagnostic
copies grant no authority, and no historical JUnit/capture is upgraded in place.


### Declared target input availability

ADR-0041's target-input-locality increment distinguishes the existing executable
`toolchain.regression-input-contract.v1` (including unknown completeness) from
`toolchain.regression-input-unavailable.v1`, a diagnostic for declared safe missing
implementation, fixtures, configuration, data or dynamic_inputs, or a specifically
queried unavailable distribution. The evidence
owner retains all obligations and reports origin, cause, affected scope,
references and restore-declared-inputs as the next action. It does not present a
partial inventory as a complete contract or infer a core identity change.

Plan/status do not execute unavailable targets. Run/resume skip their dispatch
and budget reservation; a late missing batch member is excluded while independent
members remain eligible. A required gap yields no complete measurement. A
source/hash-bound unrelated incidental gap remains visible and does not delay
otherwise complete required measurement, admit or check. Live consumers repeat
the same current input validation. Fresh/FROZEN fallback cannot grant absence a
pass; ordinary unknown fresh and historical live=False semantics remain intact.

If the real selected case removes its declared data, the raw Attempt, exit,
cleanup and settled budget remain facts. The associated group is unstable and
claim incomplete, even after restoration. No zero-start or assertion-failure
substitution is permitted. Safety/global errors are not caught as local absence.
Evidence for the bounded repair is indexed under
`logs/skill-regression-build-20261112/target-input-locality-01/`; source versions,
earlier failures, isolated consumer runs and costs remain separately identified.


### Reusing a completed native v2 success

The shared evidence owner discovers successful units only through registered
frozen origins, authenticates their existing immutable native artifacts, and
emits toolchain.legacy-success-reference.v1 references in current reused claims.
It retains original physical identity and exact node scope, including a proven
child selector of a passed parent module. Reading one finished unit does not
declare its original run terminal, acquire its owner, renew its budget or resolve
another failed unit. The existing failure/bank/lease checks remain live gates.

Current dependency completeness must be explicitly qualified. The shared
applicability comparison keeps actual target imports/declarations and collector
semantics while separating producer-only provenance. Current contracts retain
sealed target closure and versioned module-level collector facts; historical
proofs keep their own read semantics. Assertion extraction-only representation
changes are compatible only with unchanged source/body/signature/decorator and
semantic identities. Changed helpers, unknown inputs/environments, missing or
corrupt originals and unknown versions refuse locally.

The model_config three-case unit uses source-generated TemporaryDirectory
configuration and explicit codex_dir, not default CODEX_HOME. Its qualification
checks actual original Python/profile/distribution/namespace facts. Source-audited
declarations also cover Quick Dev and VDD model routing, workflow model routing,
artifact-proof compatibility and the temporary-root task ledger. Their actual
reuse follows the recorded shared-verifier batch results; qualification alone is
not a pass or a blanket promotion of statically unchanged targets. Relevant pytest
startup values must be authenticated in the native runtime evidence; current
defaults cannot prove unknown old values. Missing metadata is a local gap, not an
original execution failure. Verification and coverage
deltas are under logs/legacy-success-reuse-20261116-01, with originals, prior
fixture failures and zero-new-native reused consumer evidence version-labelled.


### Requesting a current fresh baseline

Use --fresh-baseline only with a new run and its explicit policy-selected target
list. The default run reuses applicable success; this option dispatches eligible
targets now while preserving existing grouping, locks, owners, failures and budgets.
Resume uses --resume-from without repeating the flag. It inherits the baseline
mode, revalidates completed proof from that parent chain and leaves pending targets
subject to fresh execution. Persistent Windows status-file replacement errors
remain refusals after the bounded transient-sharing retry.


For an explicitly authorized independent current verification cycle, use the
normal `run --new-cycle NAME --workers 3` CLI with exact catalog `--target`
selectors. This implies fresh execution; `--fresh-baseline` is unnecessary.
The name is unique per repository. Old results/costs are hash-referenced and
preserved; new bounded cost and lineage are separate. Ordinary `resume` inherits
the cycle. Same-root ownership and actual declared shared-resource conflicts
still isolate related jobs. New success never rewrites historical failure.


New verification cycles declare `obligation-group.v1` budget ownership: separately
required non-equivalent consumer executions have separate finite 1800/600-second
banks; equivalent merged obligations share one. Same-unit retries retain costs,
failures and the three-attempt limit. Target history and total physical cost are
retained. Existing cycles without the declaration keep their original semantics.


### Clean execution and evidence reuse

The canonical `orchestrate-plan/run --mode clean` entry calls the existing
execution owner through shared mode contracts, without importing the reuse
component. Every consumer executes independently with no historical or same-round
proof sharing. It accepts existing dirty Git state without changing it; execution
still binds its actual candidate, inputs, finite budgets and cleanup.

`orchestrate-plan/run --mode reuse` and the independent
`scripts/skill_regression_orchestrator.py plan/run` require a clean committed target
Git worktree before discovery or output. They never clean or commit it. Registered
target lineage indexes, existing cycle manifests and registered legacy success
sources provide discovery; optional terminal `--source-run` paths add explicit
sources. Historical cycle or whole-candidate inequality is not itself rejection.
Raw proof, complete relevant input/environment/coverage contracts and original
owner histories determine applicability. Related failures, unsettled or modified
budgets, unknown cleanup and held owners refuse locally. Unrelated candidate
changes preserve reuse when the target contract remains applicable.

`--new-cycle` selects an explicitly authorized destination cost domain; `--cycle`
continues an existing one with its finite costs, failures and native retry review.
Neither chooses the historical source domain. A new reuse cycle cannot reset an
unresolved related failure in another cycle; the original owner must confirm and
review it. Source banks and immutable evidence remain unchanged. Consumer stages
are serial and reviewed internal parallelism remains active.

Both modes use code-generated rooted output, ledger, temporary and cache rules.
Outputs default to `logs/skill-regression/<cycle>/<mode>/<run-nonce>`. Initial
terminal candidate review remains distinct from raw proof and native retry review;
it cannot grant admission. Legacy readers retain their historical semantics.


## Read-only original evidence roots

ADR-0041: `orchestrate-plan --mode reuse --evidence-root <original-repository-root>`
and standalone reuse `plan` may inspect registered original histories in explicit
source repositories. Repeat the option for multiple owners. The root contains
its original `logs/` registries and proof paths; it is not a relocated logs copy.
The target Git tree remains strictly clean. Source Git state is reported without
cleaning or committing it. Native source/cycle/candidate/receipt authentication,
associated failures, outstanding reservations and original owners stay with that
source. The freshly generated target contract is compared with sealed originals;
unknown target dependencies cannot inherit a foreign frozen-current snapshot.

The resulting plan has `read_only: true`, provenance-root metadata for derived
claims and per-consumer `reuse_summary` counts: total, reusable, not_reusable and
pending. Pending includes incomplete contracts, unavailable inputs and unresolved
source blockers. A complete contract with no applicable original requires a new
execution; it is not a Skill failure. Source files and native proofs are never
rewritten. Clean mode rejects this option. Bounded reuse run may use the same
original-root references and native rechecks; candidate review repeats their
original provenance/history checks. This publishes no Skill admission.


Read-only discovery resolves each registered legacy origin once for the requested
selector batch. Returned original references and their hashes remain unchanged;
every usable claim still passes native authentication and live budget/failure/owner
checks. No persistent evidence cache is introduced. Incomplete foreign input
contracts remain pending with `historical-proof-not-evaluated-incomplete-inputs`;
their histories are not evaluated for acceptance and the plan grants no execution
permission. Such pending targets do not delay inspection of independent complete
targets. A known target still checks a related outstanding reservation even when
its sibling has an incomplete input contract.

## Explicit applicability decisions

Under ADR-0041, each reuse-plan `decisions` entry reports one status and concrete
reasons: `reusable`, `needs-review`, `needs-current-validation`,
`insufficient-information`, or `not-reusable`. Input completeness, authenticated
selected evidence, semantic projections and per-root history/resource results
remain distinct. `adoption_permitted` is true only for an actual reusable claim.
`decision_summary` counts all five statuses; `applicability_summary` reports
compatible originals separately from adoptable ones. The older `reuse_summary`
keeps its original four-count interface.

Individually reviewed catalog profiles can compare existence-only inputs by
existence/type and prove irrelevant explicit-encoding or ambient-path changes.
Required code/case identity, recorded interpreter/distribution bytes, pytest
startup controls and import-shadowing names still bind. Only authenticated old
input/candidate bytes can close a newly reviewed local unit. The old declaration
and every failed or incomplete result remain unchanged. Source-backed native
case reports supply actual old observations, never current-machine guesses.
Unknown units keep per-selector audit reasons and require further evidence;
these notes cannot waive execution, original ownership, costs or admission.

A compatible source with blocked ownership does not shadow later registered
sources. The plan retains its original comparison and source-history denial.
For a proven independent unselected root, related completed frozen units use the
existing authenticated legacy verifier and reconcile their original base and
last budget receipts to the live bank. The old session may remain running;
this records related settlement only, without changing its state or adopting
its evidence. Selected producers and destinations keep strict owner checks.
For a shared legacy bank, reconcile the full original event subsequence for all
related physical executions, including separate consumer executions. Every prior
must match the preceding end and the final end must match the live bank; missing,
duplicate or reordered events do not establish settlement.
Within an obligation, a source already observed with blocked history does not
repeat authentication for its remaining references. Skipped references stay
explicitly unevaluated; final all-root and execution/review checks remain live.
