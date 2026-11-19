# ADR-0041: Bootstrap Review Execution Control Plane Ownership

- Status: Accepted
- Date: 2026-07-16

## Context

Bootstrap Review started as a plan-local manual review gateway. Repeated real runs proved the semantic review model useful, but process launch, artifact access, lease handling, retries, recovery, and lifecycle inspection became duplicated across temporary run helpers and a historical execution-plan directory.

A top-level router would add stateful dispatch without resolving authority. Extending historical script directories would also blur durable protocol ownership, plan-specific acceptance, and append-only evidence.

## Decision

Bootstrap Review uses a documented protocol with stateless adapters and explicit ownership boundaries.

- `docs/standards/bootstrap-review-control-plane.md` owns durable semantics, authority, lifecycle, and recovery rules.
- `.agents/skills/run-phase-bootstrap-review/` owns executable protocol, generic schemas, Artifact View, the Codex Exec runner, attempt/event records, repair closure, lifecycle inspection, and common validation tools.
- `execution-plans/<plan>/` owns contract instances, implementation-contract instances, plan-specific predicates, fixtures, and current-plan evidence. A plan-local validator remains the business acceptance authority for that plan.
- `execution-plans/2026-07-12-llm-review-evidence-gate-hardening/` is a compatibility adapter and migration fixture, not the durable implementation owner.
- `logs/` owns append-only run, attempt, review, audit, and recovery evidence.
- The external global `run-phase-bootstrap-review` Skill is a revision-bound thin route into the repository-owned Skill.
- Profile-declared formal companions, including `acceptance-inventory-attestation@1.0`, remain repository-owned Bootstrap protocol capabilities. Consumers bind and import their outputs but cannot create a competing reviewer, schema, launch authorization, or Artifact View.

The runner is an execution backend only. It does not own candidate acceptance, severity, review completion, done state, commit, handoff, or release authority. It must not become a hidden provider scheduler and must support evidence-based recovery without hidden mutable state.

Subprocess invocation uses argument arrays with shell execution disabled, an explicit environment-variable allowlist, and typed placeholders. Concurrency blocks only overlapping write sets, while freezing the Git index and detecting concurrent authority drift across the execution read set and dependency closure.

New plans formally bootstrap the protocol. Historical plans may receive read-only backfill and shadow validation only. A new run may supersede a stale run, but it starts from a fresh authority snapshot and is not itself born stale.

## Consequences

### Interrupted V1 source-cache recovery (2026-10-24)

The maintainer approved a bounded public recovery repair, without restarting the
real requirement compile. V1 extraction candidates may be replayed by frozen
section/ref, supplied interpretation context and exact extraction/source-role
policy. Query execution episode/time/stage and Git-only provenance are advisory,
not new extraction semantics. V0 still verifies actual current input bytes and
V2 still guards the current full obligation set. Full-domain source recall and
V3/downstream gates retain their independent validation and dependency scope.

For an old caller-session interruption, the public --resume-worker-session option
selects one original repository/output-bound transcript. It requires the exact
returned request/response, native output/cache and schema-valid native receipt;
timeout, cancellation and unconsumed replies do not qualify. Corruption and
conflicting matching candidates block. Source-content cache metadata is a raw
candidate optimization, never accepted compiler state, implementation evidence,
V2 authority or a published plan. Current native validation and current query
security checks remain mandatory; historical bytes are not rewritten or injected.

### Independent workflow execution budgets (2026-10-24)

The maintainer approved per-unit execution supervision for VDD and Quick Dev:
1800 seconds total and 600 seconds without genuine progress by default. VDD
uses semantic extraction/check/contract batches before V6 creates slices;
Quick Dev uses independent author/implementation/execution stages and Q6
commands inside a slice. Container time excludes independently bounded child
work. Round cumulative time is diagnostic cost, not an automatic whole-round
1800-second cutoff. Same-unit retries/resume spend the same cumulative allowance.
Native cache/reentry checks still decide whether completed work is reusable.

The scoped public-entry supervisor and unit events own time/cancellation only,
not plan readiness, RED, process receipts or Q7/Q8. Real subprocess bytes or
completed native sub-units are progress; polling, touches and artificial
heartbeats cannot renew inactivity. Timeout/cancel terminates the owned tree
and preserves partial state/history. Diagnostic cost ledgers never authorize
success. Historical frozen descriptors retain explicit shorter limits. Separate
business query budgets and provider/model configuration remain unchanged. Normal
recovery must not reuse an old aggregate per-run watchdog. The standalone quality
benchmark's explicit aggregate cap is separate from normal workflow execution.

### VDD Verification Contract Projection (2026-09-05)

Repository-owned V3 workers may share implementation owner, lane, paths and
slice context. Each active obligation must nevertheless have its own Acceptance
oracle, assertions and failure intents. Splitting obligation IDs while copying
a multi-behavior oracle does not establish atomic semantic coverage. Structural
constraints name an observable artifact/boundary check and its evaluation phase;
they cannot be proved by unrelated runtime return values or assumed in Given.

The V3 repair wire format uses one exact frozen-obligation map. Each required
key contains its own proof and complete execution context. Live workers do not
author group IDs or cross-object assignments: enumerating frozen obligation IDs
did not ensure the corresponding group was actually returned. Matching contexts
remain eligible for V6 merging; this does not require one slice per obligation.
Legacy grouped caches retain strict reference and atomic-contract checks.
Malformed references and multi-obligation shared oracles remain rejected;
historical evidence is never rewritten and cache format versions stay distinct.
The existing bounded repair budget and independent V4 semantic authority remain
unchanged. V5 checks semantic edges, V6 owns partitioning, and the downstream
plan/runtime checks still establish whether the declared constraints hold.

A Governance constraint with only test-harness-failure intents guards its
matched test execution. When frozen source refs, production owners and complete
validation argv match active Product/Platform expected-red behaviors with one
unambiguous lane, V3 projects the guard onto that lane before preflight and V6.
The guard retains its oracle, assertions, failure family and terminal check;
an invocation observation is not a separate implementation environment.
Different or ambiguous execution bindings remain unchanged. V6 continues to
enforce lane, owner, dependency and write/forbidden boundaries.

V1 extraction, source-gap additions and independent atomic recall distinguish
normative targets and explicit verification duties from descriptive current
state. Descriptions of existing defects remain transition/negative-test context;
their presence in source does not require implementing or preserving them.
Explicit baseline-verification duties and temporal qualifiers remain covered.
This is a semantic worker instruction, not a keyword-based deletion rule.
Source-role contract revisions partition affected transport caches; old worker
judgments are not silently reused as fresh judgments under a changed contract.
The exact-ID partition, coverage thresholds and single recheck budget remain.

V3 grouped wire, chunk recomposition and cached internal candidates apply the
same environment-aware execution-hint projection before cache admission and
execution-contract validation. Declared production owners remain writable;
missing production owners require the exact planned-file declaration in the
returned candidate. Exact source-authorized redundant fields may be projected,
but a validator cannot repair only a private copy and then return different
bytes. Raw semantic worker output and failed history remain unchanged.
V1 receives only semantic source and provenance, excluding V3-only
`execution_context_text`. Existing controller/Q2/RED ownership instructions are
planning/execution context, not new product features. The original frozen
context remains available to V3 for path, write and validation contracts;
independent recall continues to judge the actual product source. No product
obligation is removed by a keyword filter or replaced by a workflow instruction.
For table-authored inputs, V3 also receives the explicit file-level authoring
block from the same V0/V0A-frozen source file. Its source/hash provenance remains
visible in execution_context_sources; it is not another obligation source.
This prevents an individual row's V3 request from losing the common path,
write-set and validation contract stored outside that row. Per-obligation repair
retains applicable file context without changing source refs or V1 semantics.
The projection never rereads current files or supplies another file's context
as authority. Existing candidate validation, independent V4 and current runtime
production binding still decide admissibility; authoring instructions establish
no execution result or readiness.
An explicit empty-owner, all-test envelope retains its verification role across
schema repair and rollback recovery. A repair-stage label or stale rollback
field does not authorize promotion to a production writer. These projections
establish declarations only; current file existence, runtime binding and
independent V4 semantic alignment retain their existing gates and ownership.

### Existing Ownership Consequences

Real-semantic evaluation supervises the public compiler CLI with an independent
whole-compile budget (3600 seconds by default, explicitly configurable). This
budget is separate from per-worker repair limits. On timeout the supervisor
terminates its owned process tree and records any cleanup failure; it never
converts incomplete metrics into success. Compiler stages and actual worker
invocations append flushed diagnostic checkpoints before and after execution.
These records are non-authoritative and contain no prompt or backend trace.
Evaluation retains the run directory, cache, progress, process logs and final
result on success or failure. Explicit repair limits propagate to the child CLI.

V4 Acceptance alignment and its independent recheck use active obligations as
their exact proof targets. Deferred/excluded records and unresolved fragments
remain visible in a separate non-active context field, without acquiring an
Acceptance/RED requirement. This does not delete or merge obligations, promote
dispositions, or replace independent source recall. The versioned input scope
changes alignment cache identity; old judgments remain historical and are not
filtered into success. Active missing coverage and misalignment still fail.

When frozen source explicitly names production owners and limits production
writes to those owners, V3 removes those exact paths from model-authored
`execution_snapshot_paths`. Quick Dev treats execution snapshots as immutable
RED test/fixture inputs; production bytes remain bound through production
owners and candidate snapshots. Other paths retain their protection. Missing
source authority is not inferred from write sets or filenames; an explicit
owner also declared as a RED artifact is a source-role conflict, not permission
to weaken the RED freeze. This projection applies to initial V3 and its existing
repair path without changing Acceptance semantics or the GREEN predicate.

- Protocol changes are made once in the repository-owned Skill and projected through compatibility adapters.
- Plan-local validators retain domain acceptance authority.
- Generic schemas cannot drift independently across plans.
- Historical evidence remains immutable; annotations and indexes are additive and reproducible.
- Reviews cannot close with an open accepted P0/P1. Every P2 must have an explicit disposition; high-risk P2 cannot be deferred, and expired deferrals block automatically.
- This ADR is superseded only when these ownership or authority decisions change. Ordinary execution plans reference it instead of creating another ownership ADR.

V3 initial generation and grouped repair receive a bounded, advisory repository
file context with content hashes. Candidate discovery supplies existing paths,
not production-owner assignments or semantic authority. Workers must inspect
source and tests and may search beyond the incomplete candidate list. Repair
reuses the initial context when present. Subject labels and future observation
logs remain invalid substitutes for production entries and RED inputs; existing
path and coverage validators retain authority. This adds no worker retry.

Shared Python Codex execution uses temporary file-backed UTF-8 stdin and output
instead of pipe communication. A worker deadline triggers process-tree cleanup
(`taskkill /T /F` on Windows, a private process group on POSIX), with at most
10 seconds for tree termination and 5 seconds for the direct child to exit.
Cleanup failures remain explicit timeout diagnostics, never successful worker
results. Neither pipe EOF nor context-manager exit may introduce an unbounded
wait. This does not extend worker budgets or authorize another semantic retry;
the outer compiler watchdog remains the independent total runtime bound.

The CH456 formal acceptance entry forwards an explicit repair timeout override
to both real-semantic evaluation and the detached live-blind child. Each entry
records the override; omitting it preserves the existing 300-second repair
default. The live-blind 3600-second limit and completion predicates are unchanged.
An optional stop-on-failure mode writes a blocked runner summary after the first
failed prerequisite and does not run later checks or publish final completion.

V3 may reconcile one redundant missing snapshot path against the same hint's
single direct Python script command when the command file exists and the only
spelling difference is omission of its immediate parent directory. This narrow
projection requires no planned files and rejects existing snapshot paths,
multiple commands or snapshots, symlink targets, and paths explicitly mentioned
by frozen source contracts or other hint fields. It does not search the repository
for matching filenames or choose a different command. Acceptance, failure intents,
owner and write scopes remain unchanged. A hash-bound projection sidecar records
the before/after paths; raw worker output and caches remain unchanged. The normal
execution and semantic validators still run on the projected result.

Atomic recall retains the completed worker result under the exact source/index,
obligation payload and prompt identity, including results returned by the bounded
schema-repair path. Later checks of that identical input reuse the result and
recompute the normal recall gate, rather than obtain another model judgment only
because the initial transport timed out. Schema-valid source-gap and invented
findings are retained equally; this is not a passing-result cache. Changed inputs
or prompts require a new result. Hash, schema and frozen-domain validation remain
mandatory. Explicit injected fixtures bypass this run-local result store. Legacy
raw/repair caches are never scanned for a preferred judgment or retrospectively
promoted; historical failures remain unchanged.

### CH456 Practical Closeout (2026-09-07)

The maintainer accepts practical behavior/process equivalence rather than literal
reproduction of the original CH456 draft. The topic-specific supersession table
in [CH456 practical closeout](../ch456-practical-closeout.md) owns the current
interpretation of slice cohesion, optional external acceptance, deferred unseen
task generalization and historical Architecture reconciliation. Other semantic,
execution and evidence truth floors remain binding.

Critical semantic-chain, agent-context and detached structural/family mutation
checks now require complete rejection. One leaked case blocks both its metric
and the final gate even when a legacy summary reports threshold_passed=true.
Historical passing or failing evidence is not rewritten or rebound. Current
gate validation remains separate from the original live candidate evidence.
This decision adds no live run, retry, mandatory review or completion authority.

### Case Evidence Capability, Phase 1 (2026-09-07)

CER-R1--R3 extend the current Quick Dev producer, independent judge and Q7/Q8
consumers. A versioned case contract is embedded in the existing descriptor and
its selector identity; the report is embedded in the immutable process receipt.
The repository-owned pytest adapter runs the frozen selector once, recording
node IDs (including parameters), collection/selection and setup/call/teardown.
A per-run nonce, descriptor digest, stage and collector digest bind the report;
missing, incomplete or ambiguous reports fail closed. No summary-parser fallback
can issue current proof.

Assertion mappings use explicit node IDs or declared cer_assertion markers,
resolved across the collected set before deselection. All required cases must
satisfy the stage contract. RED requires a failing AssertionError call and its
scoped expected failure IDs; GREEN/REFACTOR require passing calls and the same
resolved case set as RED. Existing semantic/oracle review still owns whether
an assertion tests the intended behavior. Case identity is not semantic proof.

Q4 rejects stage-only RED predecessors. Q7/Q8 re-read every assertion edge and
its report, and rehash each mapped test file. Terminal may use its own frozen
selector. This retains existing write boundaries, snapshots, failure families
and implementation-complete ownership; it grants no Acceptance authority.
Historical receipts and CH456 closure remain unchanged. Single-process pytest
is supported; retries, parallel execution and other adapters require a later
explicit contract. CER-R4--R6 and live task validation remain separate work.

### Observed Behavior Routing, Phase 2 (2026-09-07)

The canonical VDD compiler projects per-obligation probe intent into the current
semantic bundle. It publishes no disposition or execution evidence. Quick Dev
adds probe and regression stages to its existing dispatcher and stable CLI.
Probe classification is derived per atomic obligation from the phase-1 case
report: all required cases pass means present, all satisfy expected behavioral
RED means missing, and all other combinations are unverifiable. Probe results
cannot authorize production implementation or stand in for formal RED.

For capability-bearing plans, the frozen four-stage coverage is a possible
missing-behavior path. Runtime Q7/Q8 derive the required path from the explicitly
bound probe: missing retains RED/GREEN/REFACTOR/terminal, present requires
regression/terminal. Every current obligation remains in coverage, including
mixed slices. Case mappings stay bound to the probe; production/dependency
hashes bind current regression and final proof. Extra declared regressions,
profile rules, snapshots and external Acceptance ownership remain unchanged.
Terminal materialization precedes Q7 snapshotting in the stable entry.

The existing run and immutable artifact model owns recovery. No parallel plan
state machine, auto-retry, global test discovery, new requirement type, or
mandatory governance workflow is added. Legacy bundles retain mandatory TDD;
new plans require controlled probes. Invalidated runs are preserved and a fresh
run establishes current behavior. An unverified model label has no routing
power. Static marker inspection only decides whether test authoring is needed.

Typed Deferred records remain in the same intent contract. Internal strategy
may be implementation-resolvable only with a complete observable/assertion and
write contract. Current-scope external-owner or blocking prerequisites fail
closed regardless of author-provided Booleans. Deferral cannot shrink coverage;
a scope exclusion requires the existing explicit source/scope decision.

## References

- `decision-logs/2026-07-16-bootstrap-review-self-audit-and-hardening-proposal.md`
- `docs/standards/bootstrap-review-control-plane.md`
- `execution-plans/2026-07-12-llm-review-evidence-gate-hardening/09-bootstrap-review-operator-guide.md`


## 2026-09-08: bounded Quick Dev stage recovery closeout

Current stage execution reserves an immutable run-local input binding before
starting its process and publishes a result seal only after complete stage
publication. Reentry verifies the original bytes and current inputs before
reusing a result. Incomplete or stale runs stop before process launch and retain
all history. The protocol does not manufacture completion from partial receipts.
The existing two-failure stop-loss applies at the common stage dispatcher using
explicit ordered history; no history discovery or second lifecycle is added.
Refactor checks reentry before worker invocation. Historical results without
these bindings are not silently upgraded. This decision is limited to 8-17
reentry, stop-loss wiring and CER-compatible recovery fixtures; 8-13 advanced
sharding and CH456 live acceptance are outside scope.


## 2026-09-19: reviewed-plan execution handoff repair

The canonical compiler may repair only the execution bindings of an existing
hash-bound, independently reviewed CER plan without rerunning semantic workers.
The public `--repair-quick-dev-handoff-from` mode publishes a distinct successor;
it does not overwrite the predecessor or claim that V1/V4 ran again. The repair
report binds the predecessor, reused reviews and unchanged semantic projection.
Obligations, acceptance Given/When/Then/oracles/assertions, slice membership,
production owners, terminal predicates and existing failure intents are retained.
Automatic handoff repair selects only executable non-Governance behavior/quality
for a new test expected-red role. Subject rejection required by an oracle is a passing test; infrastructure
faults and governance guards never acquire implementation authority.

Dedicated planned test entries are authored by Quick Dev. Production owners
remain candidate-bound but cannot also be frozen execution snapshots. Explicit
command targets outrank prose references to fixtures. Existing test regressions
are retained with proper argv/test-runner syntax; raw diagnostic and negative
validator invocations become explicit bounded-fixture oracle responsibilities
of the bound test, not zero-exit commands or independent behavior proof.

A source byte-identity correction is permitted only if the entire current UTF-8
source text equals the ordered frozen source entries after universal newline
and outer-whitespace normalization. Every affected old/new hash is recorded;
changed text, omitted preambles or new execution metadata require ordinary
semantic recompilation. Source files and historical records remain immutable.

Normal publication, completed-plan resume, and current Quick Dev validation
reject incompatible handoffs. The deterministic gates rerun before publication.
No test execution, present/missing disposition, implementation completion, C3
approval, or Acceptance authority is created; `authorizes` remains empty.


### Explicit runtime RED role for a governance-related machine check

Requirement category and observed test outcome are separate. A Governance
requirement can include an executable independent-verification assertion.
After reviewing that concrete machine oracle, the maintainer-directed repair
may explicitly select its existing failure intent with `--runtime-red-intent`
under the canonical handoff repair mode. This appends an expected-red role
using the existing failure ID and preserves the original diagnostic intent.
It changes only the bound slices and their coverage projections, preserving
all other slice contexts. It does not automatically convert governance or
constraint families. The current CER judge still requires a real case-bound
failing AssertionError after successful setup; a marker alone is insufficient.
Human authorization, substitute Trust Approval and Consumer exception decisions
remain outside this runtime role, regardless of the requirement category.

For 08-05 S1, `FI-6AED86AC07D0` binds a unit-level check of candidate-external
trust in `candidate_workspace.py`. Its unchanged oracle requires independent
verification instead of accepting the candidate declaration. Testing that
behavior is implementable; granting trust approval is not. The original
`target-binding-failure` remains diagnostic intent, and the new role binds
`UNVERIFIED-CANDIDATE-EXTERNAL-TRUST-REJECTED` as a test assertion failure.


### Q4 requires actual production progress (2026-09-19)

An implementation worker entered after clean expected RED must produce a
content change under a declared production owner. A zero exit, prose claim,
non-production-only change or edit restored to its original bytes is not
implementation progress. The worker adapter returns task-implementation-failure
with reason no-production-change; the independent Q4 finish gate enforces the
same rule using resolver-derived changes. Failed Q4 cannot publish a GREEN
descriptor or request run-green, and the public CLI returns a nonzero exit.

This is a necessary progress gate, not proof that a nonempty patch is correct.
Real GREEN and downstream gates remain required. A no-op REFACTOR after valid
GREEN remains legal. Historical attempts are immutable; repeated failures are
not retried until a relevant input or control-plane defect is repaired.

### Bounded V3 Candidate Correction (2026-09-20)

An explicit canonical-compiler input may correct named V3 candidate contracts
when independent V4 has exposed a wrong executable binding. The input is bound
to unchanged requirements bytes, retains exact source references, and has an
empty authorization set. It is authoring input, never a worker result, review
judgment or plan-ready receipt. Unselected contracts and historical caches are
retained. Normal deterministic identity construction, V3 execution validation,
independent V4, coverage, slicing and final publication gates remain required.
The correction cannot reuse a completed plan or increase the repair budget.
Runtime expected-RED is limited to an executable assertion; C3 approvals are
not supplied or inferred by a candidate correction.

### Published V3 Contract Repair Successor (2026-09-25)

The earlier prohibition on applying candidate correction to a completed
output directory remains: published bytes are never repaired in place. A
canonical CLI successor mode may instead use one explicit plan-ready
predecessor and a distinct empty sibling directory. It validates current
source bytes, bundle identity, semantic chain, independent V4 alignment and
atomic recall before deriving the unchanged per-obligation V3 contracts from
the published bundle. It does not copy an old worker cache or reuse V4 as a
current verdict. Only explicitly named contracts can change; drift in other
Acceptance, failure-intent or execution-hint semantics fails closed. The
successor still requires fresh V4 and every downstream gate. Historical plan,
cache, Quick Dev evidence, authorization and C3 status remain unchanged. If
fresh atomic recall discovers a source gap, this successor stops at V4; it
does not silently expand V1 under an Acceptance-only correction.

### Explicit caller-session transport (2026-10-20)

The maintainer authorized an additional host-session transport for VDD, Quick
Dev and deterministic Acceptance in online workspaces. The shared backend may
publish bound pending requests for the trusted current caller and consume its
actual responses, without requiring a Codex executable or API credentials.
Requests bind repository/session, nonce, exact prompt, mode and deadline; replies
are single-use non-authorizing inputs. Native consumers still own schema,
semantic, write-set, test and lifecycle checks. This is not an adversarial
sandbox or proof of a separate reviewer process. Local CLI defaults and optional
Bootstrap/complex-recovery capability policy remain unchanged. See
`docs/workflows/caller-session-execution.md`.


### Execution preflight and transport repair boundaries (2026-10-20)

The maintainer authorized bounded VDD stability repairs after the 08-06 online
compilation and review of retained 08-05/08-24 evidence. V3 candidates now have
a non-authorizing projection through existing execution and handoff gates before
V4 Acceptance alignment. Source recall remains distinct and may precede V3.
Preview operates on copies, records diagnostics by content hash and never
changes worker inputs. Final semantic, coverage and publication gates remain
mandatory; published historical evidence is not rewritten or reclassified.

Ordinary and grouped V3 schemas permit an empty owner array only as a shape.
The shared semantic rule allows it for bounded test-only governance/constraint
guards without expected-red or production rollback scope. An ownerless product
behavior remains invalid. Pytest node selectors retain their identity in argv;
filesystem checks use the file component. Conditional failure descriptions are
not unconditional failure programs; static checks do not establish real RED.

Normal/V3-group/V4-domain/V4-source-gap transports share a bounded retry policy.
Only positively identified transient service failures retry. Environment,
unknown failures, timeout and cancellation stop without schema repair or group
fan-out. Successful malformed responses retain one-shot schema repair, and
successful exact child caches survive interruption. Provider/model defaults
and shared backend ownership remain unchanged.

Absent declared future production owners are reported as consumer warnings.
Their first-use protocol belongs to Quick Dev; this change cannot authorize Q2
production seeding or missing-import RED. Existing exact semantic-projection
handoff repair remains the reuse route. Semantic changes require fresh V4.

Evidence and limits: `logs/vdd-stability-20261020/README.md`. This maintenance
does not implement Package A, certify acceptance, enable Bootstrap or change
Phase runtime behavior.


### Explicit new-entry preparation before RED (2026-10-20)

Following the actual blocked 08-06 online trial, the maintainer explicitly
requested repair of the first-use execution protocol and another online trial.
This decision narrowly replaces the blanket ban on ALL production file creation
before RED. It does not permit implementing feature behavior before RED or
letting the Q2 test author create its own production subject.

The stable Quick Dev CLI owns opt-in `prepare-entry`. It reruns Q1 and consumes
an explicit plan/slice/HEAD-bound input containing exact missing planned owner
paths and function signatures. Its deterministic renderer can only create
Python callables returning None and empty JSON interfaces. It rejects existing
or tracked-but-deleted paths, test/frozen/forbidden paths, symlinks, unknown
fields, arbitrary bodies/data and undeclared owners before mutation. The native
non-authorizing receipt records exact generated bytes; Q2 can revalidate it.
No worker, model verdict or preparation receipt can grant implementation.

Actual importable production entries therefore exist before tests are frozen,
without supplying the requested behavior. Controlled probe and formal RED must
still observe real result-contract AssertionError cases, exact failure IDs and
nonzero case counts. Missing-import/setup/file-presence failures remain invalid.
Q2 cannot modify production; Q4 still requires the native expected-red lineage.
All normal CLI and online transports share this same native opt-in action.

A Python -B invocation and multiple exact selectors must retain the complete
slice case surface. Broader terminal/regression commands do not become Q2 test
writers' targets and remain required Q6 checks. Static file-wide marker presence
cannot substitute for selected-node proof.

This is a bounded repository-maintainer protocol, not sandbox execution or a
new lifecycle state. Historical failures and 08-06 source/semantic bindings are
preserved. The entry preparation is not Package A or Skill-standard acceptance.
See `logs/quick-dev-first-use-20261020/README.md` for tests and actual evidence.


### Source-bound atomic repair after a controlled mixed probe (2026-10-20)

The authorized online 08-06 continuation found one published obligation that
combined three missing dependency diagnostics with an already-present static
execution boundary. It also misclassified a harness failure as expected RED.
The current probe correctly stopped; no production implementation is authorized
by that mixed or invalid proof.

The existing explicit published V1 split route is source-bound rather than
hard-coded to the historical FR-6 label or exactly two outcomes. A caller may
replace exactly one active predecessor obligation with two or more distinct
active outcomes bound to the same exact current source. The route rejects
unknown/duplicate/inactive targets, cross-source records, collisions with any
predecessor obligation, stale source bytes and incomplete V3 contracts. It is
non-authorizing authored input. Independent V4/atomic recall, downstream checks
and the canonical compiler remain mandatory, and all predecessor evidence is
immutable. Unrelated obligations/contracts are retained. This is a VDD repair
capability, not a Package A product feature or permission to bypass RED.

Published predecessor admission also verifies the exact source-index identity
shape emitted by V0: ordinary indexes hash entries, while case-section indexes
hash entries plus companions, including an explicitly empty companion list.
The full declared shape must match; entries-only fallback cannot hide companion
mutations. Historical index bytes are not rewritten.

When a shared planned pytest module has been partially authored by Q2, a
published repair may admit its incomplete static mapping only if every existing
marker belongs to this same plan and exact frozen test surface. Empty mappings,
unknown markers and markers assigned only to another file remain binding
errors. This is Q2 authoring admission, not case coverage: native probe/RED,
frozen selectors, runtime collectors and Q7/Q8 still require every exact case.
No marker, file or plan string is promoted to execution evidence.

Published V3 rehydration preserves each Acceptance's own preflight metadata
through its source-bound hint, instead of recomputing it from the merged slice's
broader owners. Unselected complexity/context/verification contracts must remain
unchanged; the final drift gate is retained and semantic edits still fail.

### Narrow Runtime Role Repair (2026-10-21)

An explicit runtime-role repair retains all valid current test paths, snapshots,
planned files and validation commands. Missing behavior RED roles alone do not
authorize whole-plan test rebinding. Conflicting execution bindings still use
the existing bounded repair path and report that disposition. No role is an
observed failure or human approval. Published handoff source identities use the
producer's exact shape: entries for legacy sources, or entries plus companions
when that key exists, including an empty companion list. Both validation and
republication use the same identity calculation.

### Shared Test Surface Selection (2026-10-21)

Handoff admission checks each existing planned test file against that file's
own assertion domain; markers in the first file cannot stand in for another
file. Current CER materialization may narrow a declared pytest file to complete
literal marker-bound node IDs without importing tests. Every parameter carrying
a required marker remains selected. Unsupported or incomplete static mappings
retain the declared selector and all existing runtime gates. The frozen probe's
argv, cwd, targets, fixtures and timeout remain identical through nonterminal
stages. Required agent-context regressions remain unchanged and execute through
the existing regression gate. No unknown failure, deselected required case, or
other slice's assertion becomes RED authority.

### 2026-10-21 terminal selector correction

Recompute Q2 literal CER bindings after test authoring, before the initial probe
freeze. Preserve that exact selector through nonterminal stages. Terminal uses
the original declared frozen module selection, including unmarked regressions,
with its independent timeout. Exact-marker narrowing cannot silently reduce
whole-plan terminal coverage. Native evidence writers and Q7/Q8 gates are unchanged.

### 2026-10-21 Package A runtime profile

Package A is an ordinary static-validator implementation, not a promotion of a
new detached judge. Its final fresh implementation replay selects the standard
runtime profile at Q1 and retains all process/case, Q6 regression, snapshot, Q7
and Q8 requirements. VDD plan-shape profiles remain independent. Historical
self-hosted slice runs are diagnostic/TDD history only; they are not relabelled
as standard receipts or detached-judge promotion evidence.

### 2026-10-21 documentary guard runtime dependency closure

A pure documentary/test-only guard with no production owners has an empty
production hash map. Its exact frozen tests, fixtures, plan and runtime roots
remain required. Actual production and transitive owner dependencies still use
the existing strict hash_refs path. This neither creates an implementation
owner nor grants production-write or expected-RED authority.


### Quick Dev usability maintenance (2026-10-22)

The maintainer authorized the reviewed Quick Dev maintenance improvements.
A CER obligation with mixed passed and genuine expected-failing cases remains
missing, with exact per-case RED continuity and full passing successor coverage.
Read-only session preflight checks explicit source/base, profile, snapshot roots,
paths and dependency ordering before execution. A bounded deterministic session
adapter calls native stage/reentry/Q7/Q8 owners and pauses for existing author,
implementation and refactor workers; it calls no model and gains no Acceptance
authority. Static selector inspection may narrow complete literal mappings within
declared scope; full terminal and required Q6 commands remain unchanged.
Existing local and online caller-session worker routes remain supported. The
reusable .NET/TRX helper stays deferred to pre-S2. This decision does not adopt
ADR-0062 or perform Package A Acceptance.

### Isolated VDD repair intake maintenance (2026-10-23)

The maintainer authorized a separate repair branch for the failed candidate
intake, subject to isolated regressions and independent A/B stabilization before
any replacement of the hosting toolchain. Ordinary candidate repair can carry
its original companions only with a complete source-index identity. Every
companion byte hash must be represented; omitted or changed input fails before
workers. No automatic companion discovery or cache authority is introduced.

A bounded test-path mapping may be applied before the first execution-contract
validation for ownerless constraint/governance contracts. Acceptance, oracle,
kind, owner and other semantics cannot change through this form. Existing path,
ownerless, fixture, execution, V4 and publication gates remain authoritative.
Raw caches and failed history remain immutable; derived projection receipts are
append-only. This maintenance does not authorize original requirement recovery,
implementation, Acceptance, publication, or replacement of the stable host.

### Isolated slice-dependency maintenance (2026-10-23)

The maintainer authorized a second isolated fix, based on the reviewed intake
repair, subject to independent A/B review before stable-host adoption. V6
cohesion projects exact V1 dependency IDs through slice membership. Handoff
derives the expected graph from the immutable predecessor before any repair.
Only historical missing fields may be filled; explicit empty or wrong edges
must reject without being overwritten. Obligation and slice cycles, dangling
IDs and duplicate membership fail closed. Prose and successor-authored edges
are not dependency authority. Existing semantic-scope and historical-intent
checks remain mandatory. No replay of extraction, source rewrite, implementation
or stable-host replacement is authorized by an isolated successful handoff.


### Deterministic empty TOML first-use extension (2026-10-23)

After the S7 public probe rejected its absent declared TOML production owner,
independent A/B review confirmed no supported preparation route. The maintainer
explicitly approved this limited extension on 2026-10-23. `prepare-entry` may
now prepare a `.toml` entry only with `exports=[]`, emitting exactly zero bytes,
a syntactically valid empty TOML document with no keys, values or defaults.
Unknown input fields, supplied content and nonempty exports remain rejected;
other file types remain unsupported. This extends only the file-type exception
in the 2026-10-20 decision, not production implementation authority.

Q1, plan/slice/actual HEAD binding, the owner/write/planned-new intersection,
frozen/forbidden/path/symlink checks, no-overwrite and tracked-deleted protection
remain unchanged. The native receipt binds the generated empty bytes and is
revalidated before use. Empty TOML is not configured behavior, observed RED,
or completion; Q2 remains test-only and Q4 requires actual behavioral RED.
No current business plan, historical evidence or running host is rewritten.

## Content-bound Quick Dev execution reuse (2026-10-24)

The maintainer-authorized cross-slice repair separates semantic slice identity
from actual execution inputs. Git commit provenance alone does not invalidate
unchanged execution content. Quick Dev may reuse a successful controlled pytest
original across slice/Q6/terminal consumers by explicit content-bound reference;
it must retain the original process/report identity and record zero new process
attempts for each use. VDD owns coverage and dependency declarations, augmented
by the consumer's conservative repository/environment inventory.

This narrowly supersedes mandatory duplicate process execution for an identical
successful input. It does not remove RED causality, case/assertion coverage,
Q6 required commands, Q7/Q8 snapshots or terminal exact cover. Readers revalidate
original bytes and current execution inputs at closure. Failed, timed-out,
missing, tampered or identity-incomplete proof cannot become reusable success.
Historical receipts are never relabeled. See the Quick Dev shared-execution
reference for bounded discovery, compatibility and rejection rules.

### Quick Dev call metadata boundary (2026-10-25)

Maintainer approval Sentinel_4476a30ec6a88191bb3c9b80cefabdf8 permits excluding
only the demonstrated volatile `CODEX_TOOL_CALL_ID` executor identifier from
the controlled Quick Dev pytest child and the matching environment fingerprint.
One provider serves both boundaries. It does not change VDD environments or
ignore arbitrary application, test, proxy, dependency or unknown variables.
The parent environment remains intact. The explicit
`quick-dev.pytest-environment.v2` rule rejects unversioned/older/unknown
aggregate identities; historical receipts and source hashes are never rewritten
or automatically upgraded. Actual subprocess dependency refusals, case coverage,
current-content binding and Q6/Q7/terminal/Q8 predicates remain unchanged.


## Explicit V3 compiler pause (2026-10-25)

Maintainer approval Sentinel_994707de86808191a4ad36d536154631 authorizes a bounded
public `--stop-after v3` boundary, after V3/V3A/execution preflight and before V4.
Normal pause is a non-authorizing result, not failure or plan-ready publication.
The default entry still runs through the existing gates. Only returned native
V3 candidates can be saved; drafts and fixture imports do not publish pause
checkpoints. Exact source/domain/profile/rule content binds replay. Current
security/source/V2 and native V3 validation/normalization/preflights remain
mandatory on resume; corrupt matching evidence fails closed. Existing unit
budgets and bounded retry ledgers are retained. No new plan lifecycle state or
execution permission is introduced.


## Bound missing-test declarations (2026-10-25)

Maintainer approval Sentinel_9834a5d1716c81918af8ea9399636fd0 permits the explicit
--handoff-planned-test mode in the existing handoff repair producer. Only absent,
previously snapshot/pytest/selector-bound test files may become planned; this
never creates files, expands write scope, changes requirements/oracles/runtime
roles, or weakens Q1. HEAD/index tracked deletion, existing paths, symlinks,
forbidden/unbound/production paths and mixed repair modes reject. Original
contracts remain immutable; the native producer reuses V1/V4, reruns its native
checks and publishes a distinct successor with real hashes/report. Normal
handoff behavior and lifecycle/implementation boundaries are unchanged.


## 2026-10-28 Read-only quality artifact RED binding

Package B migrates Skill JSON declarations through the already adopted,
read-only Package A validator. RED admission can bind an exact declared
`.agents/skills/<name>/skill-quality.v1.json` owner to a literal strict call
of `scripts.sc.validate_skill_quality.validate_package` using the fixed local
policy and repository root. The validator/helper/policy/schema bytes must
match Git HEAD, remain outside the candidate write set, and retain the declared
frozen inspection inputs. No arbitrary validator, dynamic target, alternate
policy, inventory result, path escape, symlink or rebound callable qualifies.
This extends static production binding only: structured case observations,
exact failure IDs, causal expected RED and the original Q4 write scope remain
mandatory. It grants no workflow, publication or filesystem permission.

The owned stage dispatcher performs RED production admission before either
reentry or execution. The public wrapper's early check alone was insufficient
when the first call had not yet materialized its descriptor. Rejected or
historical executions are preserved; no old receipt is relabeled as an execution
under the repaired dispatcher. Ordinary Python/.NET bindings and non-RED
stage routes retain their existing contracts.


## 2026-10-29: content-bound toolchain skill regression admission

The maintainer approved mandatory startup fingerprints for the public VDD and
Quick Dev entries and a shared regression runner. This is tool-content admission,
not task authorization, publication trust or Acceptance. Existing native source,
permission, RED/Q4, recovery, Q7/Q8 and terminal owners remain unchanged.

Fingerprints bind relative-path/file-byte inventories of Skill instructions,
execution code, contracts, schemas and actual shared code dependencies. The test
suite and runner identity are separately bound. Current Git provenance, time,
device/private configuration, run artifacts and admission records do not enter
cyclic content identity. A shared dependency change invalidates each affected
Skill. Missing, corrupt, changed or incompletely tested content fails closed.

Unapproved candidates may execute only in the controlled regression channel,
bound to the live runner and disposable fixture paths. There is no generic
formal-task bypass. Complete non-skipped mandatory process/case results and an
unchanged post-test candidate precede atomic activation of a versioned record.
The first baseline uses a one-time explicit bootstrap grounded in the actual
8-24/8-05 main ancestry and source/test optimization matrix. Subsequent content
changes require a substantive, non-removing test increment over the approved
predecessor. AST checks enforce a conservative subset; semantic oracle/fixture
review remains a maintainer duty, not a claim of automated semantic proof.

A historical GREEN is an immutable TDD predecessor, not reusable proof of the
current production bytes after an authorized Q6 refactor. Q7/Q8 may permit only
that slice's declared production-owner content delta; tests/fixtures, file mode,
other dependencies, engine, environment, selector, lineage and current final
REFACTOR/regression/terminal proofs remain checked. Execution reuse and stage
reentry retain their strict current-content checks.

Platform admission is based on actual execution. Linux evidence does not grant
Windows admission or prove native Windows ACL, Runner, Job Object or deployment.
No new external PKI, service platform, executor permission or release authority
is introduced. Operations belong to docs/workflows/toolchain-skill-baseline.md.

## 2026-10-30: owner-approved disk interruption recovery

The owner approved one bounded regression batch after the original two proven
disk interruptions and verified resource restoration. The regression runner
may bind a repair successor to the original candidate, platform, native failure
artifacts and cumulative unit ledger. Its content fingerprint changes honestly;
the original failed candidate and costs do not. Only the existing runner,
permanent regression tests, operational guide, this ADR and capability mapping
may change in this recovery; required targets and permissions remain fixed.

An exclusive, persistent claim consumes this one batch even on process loss.
It covers exactly the required Skill occurrences, rechecks at least 512 MiB
free space at recovered launches and refuses assertion failures, normal
timeouts, completed results, altered evidence and reuse. Two historic failures
remain two failures after successful measurement; spent time only increases.
Any further failure prevents completion. The ordinary 192/120 MiB disk floors,
1800/600 second budgets, case/no-skip proof and immutable admission predecessor
remain in force. Recovery metadata is outside the content fingerprint but is
bound to the final measurement and checked before atomic admission. It grants
no executor, formal-task, write-scope, reviewer or publication authority.

## 2026-10-30: startup and compiler process-tree compatibility

The owner approved a bounded repair after the unchanged ten-second public CLI
watchdog exposed startup duplication and an escaped supervised child. In the
authenticated regression channel, actual ancestry, channel key and frozen
candidate identity precede the broker request. The client supplies the declared
fingerprint; the actual ancestor broker recomputes current content and validates
entry bytes and fixture paths on each request. Ordinary startup retains its
complete admission check. No environment bypass or cross-call hash cache is
introduced. This avoids repeated stale-approval/client scans before both the
public parent and its supervised child, without relaxing the watchdog limit.

On Linux, the compiler watchdog reuses the existing owned-descendant termination
primitive, since its supervised child may own another process session. Windows
keeps its existing exact taskkill tree operation. A timeout must stop writes
from this invocation's descendants while leaving unrelated processes running.
The approved recovery source list adds only compiler_watchdog.py and its exact
test file for this repair. Original failures, costs and consumed permissions
remain; targeted diagnostics cannot activate a baseline or authorize another
complete batch.


## 2026-10-31: bounded native derived-publication refresh readmission

The maintainer explicitly approved this narrow exception to the prior rule that
every changed content fingerprint needs test growth. A pure, verified native
publication refresh may remeasure unchanged tool content without fabricated test
increments. This does not exempt code changes, including implementation of this
rule itself, from genuine permanent RED/GREEN regression coverage.

The canonical consumer projection stays in the live fingerprint. The only
eligible file delta is that exact projection, with only its source-snapshot and
catalog binding fields changing. Identical code/imports/tests/runner/policy/tools,
consumer eligibility, policy/exclusion/query-suite inputs and complete catalog
source/safety scope are mandatory. Current native publisher validation and its
actual main-bound authorization request, complete evaluation and source identities
establish provenance; an arbitrary path, filename, flag or self-assertion does not.
Indexed source content and anchor positions may refresh, never access authority.

A trusted predecessor admission must seal the previous validated publication.
Legacy records without it cannot be backfilled. Fresh complete non-skipped
mandatory process/case evidence and unchanged before/after/admit/activation
bindings precede a new atomic admission. The same bounded classification applies
to measurement, admission and startup lineage. Missing/corrupt predecessor proof,
unknown/mixed/semantic permission changes, invalid publication or unproved source
scope fail closed. Old evidence, failures, costs and permits are preserved.

Native main-only publication remains independent of tool-content admission.
Uncommitted source edits are never promoted as main facts; a main-bound Knowledge
check may remain current while the actual worktree tool candidate is tested.
This introduces no new execution, write, account or publication permission,
external authority service or Windows evidence. Maintenance commands and limits
are owned by docs/workflows/toolchain-skill-baseline.md.


### Explicit bounded Q6 caller snapshot (2026-11-06)

For a trusted caller explicitly selecting host-session Q6 with eight runtime
roots, the native worker may audit that declared closure rather than enumerate
the entire checkout. The native runner adds its semantic plan, agent context,
scope definition, RED/GREEN descriptors and observed predecessor results to the
readonly scope. Every production owner, allowed path and frozen path must be
covered. Roots, Git source/base identities, exact file bytes/executable state,
native delta and cross-boundary rename checks remain mandatory; unknown,
incomplete, reparse, excluded-cache or concurrently changing scopes fail closed.

This is an explicit trusted-caller operating mode, not an adversarial boundary
or an entire-repository write audit. The caller must perform only its requested
task without concurrent unrelated writes. The result records its actual scope.
Default CLI/API and unscoped worker audits are unchanged. No injected worker
may select this mode. Host-session retains the current caller's reasoning
configuration; no medium model configuration is forwarded to that transport.

The real worker still precedes native refactor descriptor materialization and
controlled tests. Required Q6 commands, RED continuity, Q7/Q8, failure history,
cumulative budgets and external Acceptance authority are unchanged. This mode
does not authorize reading a denied object or modifying its permissions.


The controlled executor's repository-noise probe uses staged/unstaged tracked
index deltas and explicitly selected nonderived source roots, never global
untracked status. Automatic untracked logs, execution plans, Python caches and
virtual environments are excluded before traversal, consistent with the native
source inventory. Tracked changes remain checked regardless of those names.
Actual target/fixture hashes, execution dependencies and declared runtime roots
still bind their exact inputs independently. Receipts name this bounded noise
scope; it is not proof of entire-workspace isolation. Legacy plan-routing
clean-worktree gates are unchanged and are not part of the stable S74 route.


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


### Explicit bounded Q2 caller snapshot (2026-11-06)

The existing trusted caller snapshot may also serve the native Q2 author when
its exact eight runtime roots and Git source/base identities are explicit.
This is the same native worker, host-session request/response and before/after
write audit; no external test author or injected completion replaces it. The
runner adds its semantic plan, selected context and scope definition as readonly
inputs and freezes existing execution inputs outside the planned author files.
Production owners stay forbidden. Default unscoped/CLI/API behavior is unchanged.

This checks the declared closure under the existing single trusted caller
limitation, not adversarial or entire-workspace isolation. Invalid, uncovered,
reparse, excluded-cache or changing inputs fail closed without global discovery.
Only a successful real author audit permits native descriptor materialization;
actual probe/case evidence, causal RED, Q4, Q6, Q7/Q8, budgets and Acceptance
ownership are unchanged. It authorizes no denied-object access, Windows
account/credential/ACL operation, production operation or historical rewrite.

### Task data and independent Knowledge bindings (2026-11-08)

The maintainer requires VDD and Quick Dev to remain loosely coupled to demand
directories. Common orchestration defects belong to the shared core; exact
task paths, selectors, fixtures, evidence links and scheduling belong to
versioned task inputs. Proven general correctness/security defects remain core
responsibility even when first discovered by one task. No task input may change
an oracle, runtime role, permission, native completion predicate or admission.

The explicit non-executable `--task-bindings` input freezes requirements,
source-index and optional predecessor identities. Its source-bound exact path
projections preserve every normal compiler gate. Legacy business tables have no
default consumer. Task inputs and all result-affecting extension dependencies
remain execution inputs; task code uses the existing controlled argv route.

This supersedes the 2026-10-31 requirement for complete Skill remeasurement
solely because the canonical Knowledge projection's source_snapshot_id or
catalog_sha256 changed. The independent repository Knowledge binding owner
checks native publication, main/source identity, evaluation and authorization,
and records non-authorizing consumer bindings. All projection structure,
eligibility, policy, source-selection and executable checker bytes remain
within their existing owning validation/admission boundaries. Native Knowledge
publication still requires its existing maintainer request. No historical
Skill certificate is rewritten and no old execution evidence becomes current.
Changed Knowledge read-set bytes invalidate the affected dependent execution
evidence under its owning contract; unchanged unrelated work is not implicitly
sent through complete Skill regression. One normal new-core admission remains
required after this code change. The current user hold prohibits any regression
or new fingerprint until all requested functional changes are complete.

The auxiliary ledger is append-only observation and scheduling data. Its source
presence, historical-original, current-native-validation and unknown axes stay
separate. Order-only/capability witness relations are not formal dependencies;
formal changes still use source-bound dependency_revision and normal V4.

### Explicit test-contract succession (2026-11-08)

The maintainer authorizes autonomous reconciliation of mandatory tests whose
old implementation assertions conflict with the approved task/Knowledge
decoupling requirements. Preserve effective source, permission, owner, role,
cache-integrity, native-publication and admission-proof protections. Do not
delete protection merely to pass or represent unexecuted tests as successful.

The default additive test guard remains. A generic explicit contract-succession
registry may replace an exact predecessor predicate only when the candidate
binds an Accepted ADR, immutable original test source, exact old/new semantic
identities and a complete mapping of old assertions to mandatory current
witnesses. Each map declares retained protection or explicit supersession and
its rationale. Original archives are parsed as text, never imported, collected
or represented as current behavior evidence. All nonmigrated tests remain
subject to the ordinary identical-or-append-only rule. The original module archive
must also match the predecessor admission suite file hash; an AST match alone
cannot substitute a different in-module fixture or helper context.

The registry, archive data and authority bytes belong to the measured content.
The native candidate seals the complete evidence needed for later lineage
validation; future registry edits cannot rebind an old admission. A mapping is
reviewed semantic traceability, not a proof of logical equivalence or execution.
The normal complete mandatory suite, setup/call/teardown reports, failed/skip
refusal, immutable predecessor/proof validation, budgets and atomic admission
still apply. There is no CLI, environment or task-input exemption and no new
bootstrap. No current admission is modified during development. Regression and
fingerprint publication remain held until all requested functionality is ready.


### Bounded continuation of a frozen regression candidate (2026-11-09)

Accepted maintainer decision, user confirmation Sentinel_ca0655579de88191841ad881c94f0da2:
support controlled individual retries and reuse of already successful units in
one unchanged frozen candidate. This supersedes only the requirement that all
successful unit artifacts reside under the latest measurement directory. No
mandatory target, assertion, source/permission gate, original result or budget
is removed. Formal failure-category and waiver systems are not introduced.

The optional native deferred-measurement path binds source bytes, declared
inputs, interpreter/dependency bytes, environment and exact invocation identity.
Source or context changes require a new candidate; old results remain historical.
Every retry keeps the original candidate/target/platform cumulative budget and
complete attempt chain. Maximum three attempts per logical unit, the existing
two-failure stop, 1800-second cumulative total and 600-second genuine idle limit
all apply. Unknown termination, verification/inventory failure or unconfirmed
descendant cleanup cannot be retried as an observed assertion failure or become
successful evidence. Unsettled reservations remain blocking.

A chain with a real failure requires two consecutive fully observed successful
confirmations AND an explicit source/context/attempt-bound impact assessment
with retained protection evidence. One later green never erases the failure.
This is a maintainer review, not automatic proof of safety or independent
approval. Unsupported impact or unresolved critical defects must remain blocked.
The admission carries an immutable prior-failures-retained certificate, so its
history is distinguishable from a clean run. Complete native target inventories,
setup/call/teardown success for promoted proofs, exact predecessor, atomic
activation and public-entry ancestry/source checks remain mandatory.

Exclusive session origins and single-child continuation claims prevent a fresh
output directory or branch from resetting a failed/unknown history. This path
does not retrospectively convert legacy runs without the required context and
cleanup evidence into reusable proofs, and grants no task execution authority.


### Current backend non-authority contract succession (2026-11-09)

Accepted maintainer decision: reconcile C07's historical Package B backend byte
oracle with the approved common transport lifecycle repair. Equality to the
Package B delivery tree remains historical evidence, not a perpetual prohibition
on authorized backend maintenance. Keep the original 77-function corpus and its
published-tree replay unchanged. Preserve the exact prior current module as data
and bind it to both approved predecessor suite hashes; map every old assertion.

Replace only the backend no-touch predicate with a real local production-text
transport witness. A model-shaped claim of admission/publication authority must
remain untrusted returned/output-file text: read-only command construction,
source/admission preservation, refusal after actual source change, and rejection
of that text as a forged native measurement are mandatory. No live provider or
new permission is involved. The other six owner/canonical/operator/document and
validation-command assertions remain exact. Current owned-process timeout,
descendant cleanup, source/provenance and public-entry controls remain mandatory.

This successor protects current non-authority behavior while the byte pin stays
in the immutable historical corpus. Assertion mapping is reviewed traceability,
not automatic proof of logical equivalence. No failed result is erased and no
waiver, classification exemption or reduced mandatory inventory is introduced.


### Frozen collector live Job observation (2026-11-09)

The frozen wrapper uses the existing replay transport's active observation
pattern: consume bounded creation notifications and retain exact member handles
while the child runs, with the same 5 ms polling used by the existing owner.
Do not defer all identity acquisition until termination, when destroyed/reused
PIDs can no longer establish lifetime coverage. A real 502-process local probe
retained insufficient coverage without live observation and complete coverage
with it. The existing private Job, foreign-PID prohibition, lifetime/accounting
equality, signaled-handle conditions and original 5-second cleanup deadline
remain exact. No missing notification is reclassified as success.

Retain the original controller exception alongside raw attempt evidence instead
of replacing it with a later missing-artifact message. Unknown cleanup still
leaves the original reservation unsettled and blocks evidence promotion. Old
K32 results remain unchanged and cannot transfer to a changed candidate.


### Bounded native regression workers (2026-11-09)

The owner explicitly approved starting subsequent frozen measurements with
three workers after the existing in-flight measurement, without hot changes.
Adopt a single result/event coordinator, independent authenticated per-attempt
fixture brokers and raw receipts, and exclusive shared-key budget leases on
all native collection paths. Registered independent targets may overlap;
unregistered, shared-state or resource-sensitive units are global serial
barriers. Bind the worker profile to the frozen context. Preserve all existing
budgets, unknown reservations, failed attempts, source/permission checks,
process cleanup and normal complete-measurement admission requirements.
Cancellation and controller loss confer no recovery or completion authority.
Resource receipts are sampled diagnostics, never substitutes for native proof.
This decision creates no test waiver, cross-candidate reuse, task-plan approval,
model-speed setting or new publication authority.


### Explicit physical execution coverage succession (2026-11-09)

The owner-approved optimization separates physical attempts from mandatory logical
coverage. Exact target/case equivalence must be explicitly reviewed and frozen.
The v2 contract binds every obligation, physical identity, nonce, budget history,
failure/confirmation/review and proof consumer through normal admission/startup.
Shared immutable candidate input may replace repeated full checkpoint copies;
it cannot replace live source/permission validation or permit context changes.
Original v1 evidence remains readable and immutable; it is not converted into
new v2 physical success. Task-level event delivery and five-minute fallback
observation are execution strategy, not Skill approval or test evidence.


### Source-owned regression catalog (2026-11-12)

Under the maintainer's explicit Story/Build instruction for Story 1.1, converge
the existing policy suites and necessary runtime-component declarations into
the versioned catalog in the tracked policy path. ADR-0062 authoring ownership
remains in force. Stable target and consumer-obligation identities are distinct
from the preserved historical skill:index positions. The single loader derives
legacy suite and component views; v1 fixtures retain their original file path
and error behavior, and unknown versions fail explicitly.

Actual ownership is descriptive. Explicit required_by edges and consumer roles
retain every existing mandatory obligation, including mixed Package B checks.
Incomplete dependency/profile metadata remains unknown and cannot establish
incidental status or evidence reuse. Catalog declarations do not change native
execution, budgets, failure history, concurrency eligibility, certificates,
public-entry checks or publication ownership. Migration digests record source
provenance; they do not prohibit future catalog additions or grant admission.
No candidate, fingerprint refresh, complete regression, admission, Knowledge
publication or S2 continuation is authorized by this catalog increment.


### Current regression coverage and local applicability (2026-11-12)

Under the maintainer's explicit complete Epic 1 Story/Build instruction and
the adopted skill-regression-orchestration SPEC/architecture, extend the source
catalog increment with a thin run-skill-regression leaf calling the existing
baseline owner. This supersedes the frozen-only full-candidate/context equality
restriction solely for explicitly versioned current coverage claims. Original
v1/v2 sessions, attempts, budgets and certificates retain their original schema
and strict live-consumption behavior; explicit historical validation checks
their sealed inventory and original bindings without inventing current facts.

The evidence owner verifies immutable originals first, then compares current
per-target dependency/profile/namespace and consumer contracts. Complete proven
equivalent contracts may share one physical attempt; compatible exact selector
lists may share one process. Unknown cohorts remain separately diagnosed and
cannot establish reused coverage. Raw origin candidate, group-input digest,
argv, nonce, node/parameter and setup/call/teardown facts remain bound. Ordinary
call assertions can be projected locally; public fixture/collection/process
faults, missing phases and unknown cleanup cannot produce partial false green.

Current coverage carries the source policy and necessary consumer closure.
Explicitly unrelated incidental results remain visible independently and cannot
delay an otherwise complete primary measurement. Ownership does not imply an
exemption. The existing publisher revalidates current candidate/core identity,
predecessor and claims immediately before activation; startup and historical
certificate readers use the same versioned verifier. No new publisher, waiver,
full-regression launch, fingerprint publication or S2 continuation is authorized.

Stable target lineages retain unique physical attempts and original bank links
across candidates/batches/consumer aliases. Three attempts, two-failure stop,
1800-second cumulative and 600-second idle budgets, two successful confirmations
and explicit review after failure remain unchanged. Persistent controls stop
dispatch and drain the existing process owner; unknown reservations/resources
are not renewed by elapsed time or PID guesses. Notifications and fallback read
one persisted ready identity; absent upload/delivery transports are explicit.

Live validation may use a fresh per-call import namespace index and pure
content-keyed AST parses. Filesystem resolutions and current bytes are never
cached across calls. Preserve source, initializer, configuration, reparse and
new-shadow checks and the existing five-second authenticated broker deadline.
Only proportional exact targeted fixtures and original failed interfaces prove
this increment; historical failures and production admission pointers remain.


### Native cross-root legacy-failure succession (2026-11-12)

The maintainer explicitly authorized the bounded source implementation and
proportional disposable-fixture verification in
`_bmad-output/implementation-artifacts/spec-i07-native-bridge.md`. This replaces
only the preceding fixture-only implementation boundary. It grants no write,
settlement, takeover, replay or recovery of real K185/j6 history and no production
admission, fingerprint publication, full regression or S2 continuation.

The existing baseline/continuation, collector, process owner and publisher retain
execution and acceptance ownership. A narrow typed internal Origin API verifies
a sealed terminal native v2 session, original producer identity, every original
Attempt and the full settled run budget/resource domain before creating the
existing exclusive single-child claim. Running/unknown state, insufficient
confirmation headroom, any unresolved reservation or relevant lease-only/unknown
resource lease fails closed. A foreign lease remains untouched and may be excluded
only by actual native terminal proof, current source/isolation qualification and
no selector/resource/serial conflict. Missing PIDs, elapsed time and caller-authored owner
assertions establish no authority. Preparation and dispatch recheck under the
actual original bank leases; partial publication remains blocked rather than
being reset or taken over.

A versioned bridge reference retains the original v2 failure prefix separately
from current native v4 Attempts. The exact original bank/key remains cumulative
and each physical Attempt is charged once. Execution/source/output root and
budget-owner root are explicit. Current catalog stable identities and supported full-unit contracts are bound
before mutation. Complete cohorts use local applicability; unrelated candidate
changes are not a global gate. Unknown cohorts may instead use explicit versioned
current frozen-candidate/full-context proof through the same native owners. Their
metadata remains unknown. Current invocation, consumer contexts and complete
actual parameter-node inventories are verified; old sharing alone is insufficient.
Explicit current regression-inputs declarations retain derived/log inputs without
copying the old full-session scope. Existing service freshness remains in force.
Old unknown success without this new native proof cannot be promoted. The original full unit still needs two distinct consecutive complete
confirmations and an explicit source/context/Attempt-bound v2 review. All existing
measurement, certificate, admission and startup consumers use the shared verifier.
Unknown nested versions reject; old v1/v2/v3 originals remain readable by their
own contracts and are never relabeled as new success.

A reviewed legacy event retains its immutable prefix, failures and original
charges. Later independent events retain the existing v3 logical-scope budget
rules, rather than permanently sharing the old event's attempt/time allowance.
Other independent targets remain executable in the same requested plan. Existing
three-attempt, two-failure, 1800-second cumulative and 600-second idle limits,
necessary coverage closure, exact publisher predecessor and current identity
checks remain unchanged. Unknown reservations retain both original bank leases and
source scope/lineage/resource leases through that actual bank. Equal local keys or
bytes do not establish shared physical ownership; collisions and other unresolved
applicable original events are rejected without rewriting either history. Missing
old parameter nodes is verification-incomplete, preserving actual exit/case facts
and cumulative cost instead of manufacturing an assertion failure or success. Isolated capability evidence cannot close the real I-07
broker investigation or manufacture missing original-owner resource facts.

Preparation holds the existing current scope/lineage mutexes and persists a
versioned target-local preparing intent before claiming the original child. A
partial cross-root commit remains blocked; it grants no execution or takeover.
Full original-session identity is distinct from the actual selected unit's
consumer set. Unrelated or corrupt descriptors are considered only when their
existing target/selector/bank association applies. Current reuse explicitly
rechecks the live frozen snapshot; historical live=False verification keeps its
sealed historical semantics. A later context-only event follows ordinary v3
execution and budgets after the original event is reviewed.

Discovering a different failed unit in the same verified original Session also
appends a versioned read-only failure association to that unit's existing local
bank-link stream. It binds the original owner, Session, exact Attempt prefix and
bank; it grants no execution, settlement or recovery authority for that unit.
Its actual original bank remains authoritative. Current run, measurement,
certificate, admission and startup retain this applicable failure, including
parent/child aliases and certificates sealed before discovery. Related unknown
versions reject; independent units continue. Historical live=False reads remain
available. This association survives corruption of the selected bridge index,
and review of the selected unit cannot resolve another unit's original failure.


### Native bridge bounded review-loop corrections (2026-11-12)

The maintainer-authorized review-loop iteration 1 of the same native-bridge spec
retains every previous history and permission boundary. The existing exclusive
lease owner now creates a random acquisition identity in skill-unit-lease.v2;
versioned native request receipts bind that exact acquisition, owner, key and
Attempt nonce. Only the same retained acquisition may use its native terminal
proof for independent exclusion. Reacquisition and legacy v1 leases without that
fact remain unknown for exclusion; historical readers remain available. This
adds no credential framework, PID inference, takeover or current parallel gate.

The first target-local bridge-intent.v2 publication records the entire verified
affected scope before individual read-only failure links are appended. Partial
publication blocks those scopes at dispatch and every live proof consumer;
independent targets continue. Filename, row ID and selector associations share
one reader, and distinct physical owners never collapse into one logical key.
Explicit FROZEN preparation rechecks the full current candidate and input
reference while held immediately before publication. LOCAL applicability keeps
its existing per-unit contract.

The native owner seals a versioned full-context end-boundary fact for FROZEN
execution. Observed drift permanently prevents that Attempt's current success,
even after inputs are restored. Raw exit, phases, failures and charges remain
unchanged; old originals without the new fact retain historical authenticity
but cannot supply the missing current boundary. The immutable legacy v2 review
is retained separately when a later ordinary event closes under its existing
v1 review. Neither review grants budget reset or resolves another event.


### Native bridge local blocking and unavailable end accounting (2026-11-12)

The maintainer-authorized iteration 2 of the same native-bridge specification
retains every original history, ownership and permission boundary. Bridge
preparation/version/lineage/owner blockers apply to their proven groups and
obligations inside one requested plan; independent groups continue. The existing
planner records a versioned local blocker rather than globally aborting during
equivalence lookup. Required current coverage still fails closed. After actual
original-bank acquisition, LOCAL execution repeats its existing catalog/input
checks before reservation/start without a full-candidate equality gate. Malformed
scope hints and unreadable/empty link streams retain only known filename,
catalog and valid row associations.

The native owner records an explicitly unavailable negative full-context end
fact in execution-stability.v2 if its sealed context cannot be read after known
exit and resource observation. The exact context path/raw hash is retained;
unavailable digests are null, stable is false and actual cost/observed assertion
outcomes settle once. Known cleanup/reader facts are not relabelled unknown.
Context authenticity is still required and restoring original bytes cannot make
this negative end fact passed. Historical v1 and absent-boundary evidence keep
their prior historical semantics; stable=true with an error is contradictory.
End evidence precedes clearing its reservation; end/ledger persistence failure
retains accounting constraints and cannot claim completion or release authority.

No real K185/j6 write, settlement, takeover or replay is authorized. Cross-root
physical sharing of external resource names remains high-unverified deferred
work, not a disproven race; no mapping framework or blanket lock is introduced.
Full regression, production admission, fingerprint publication and S2 remain
outside this increment.


### Native bridge unauthenticated end observations (2026-11-12)

The maintainer-authorized iteration 3 of the same native-bridge specification
preserves catalog-proven filename and valid explicit selector associations when
a descriptor or lineage is malformed. Unrelated known scopes remain independent;
malformed hints confer no authority and associated corruption still fails closed.

An observed native exit with an unavailable negative end-context fact may retain
its immutable Attempt and artifacts in an explicitly versioned
native-regression-unverified-observation.v1 record with authorizes=[]. The existing
coordinator appends exactly one incomplete lineage entry referencing both facts.
This records physical execution and cumulative charges, never authenticates the
Attempt, closes a failure/review, grants producer ownership or supplies current
passed evidence. All proof consumers retain the shared verifier. Pending
observations block only their known scope, including resume and subsequent
budget decisions, while independent work continues in the same requested plan.
Restoring original context bytes cannot turn the negative end fact green.

Metrics distinguish observed physical starts/nodes/phases from authenticated
Attempts through versioned non-authorizing observation accounting. They do not
re-authenticate the unavailable context to report execution. Missing cleanup or
reader facts remain unknown. Failed primary or additional budget-end/ledger
publication retains the actual reservation and corresponding leases; it does
not claim settlement, reset allowance or authorize another charge. Successful
stability requires error is None; already-negative stability semantics and
historical receipt compatibility remain unchanged.

No real K185/j6 mutation, recovery or replay, broad receipt/long-path framework,
full regression, production admission, fingerprint publication or S2 work is
authorized. The real owner and broker investigation remain open.


### Native bridge confirmation qualification and context capacity (2026-11-12)

The maintainer-authorized iteration 4 of the same native-bridge specification
requires both legacy-failure confirmations to be authentic distinct v4 Attempts
bound to the same legacy Origin, actual original owner/bank and full unit. The
shared verifier retains every original node, phase, input and budget fact.
Ordinary v3 successes and another Origin's success cannot close that old event.
Current review/live closure additionally requires each FROZEN confirmation's
verified successful execution-end boundary. Historical missing-boundary originals
and sealed historical coverage/certificates retain their original read semantics.
LOCAL requires no FROZEN boundary or full-candidate equality. Already closed
prefixes are judged by their sealed execution facts, not by perpetual equality
to today's source/candidate. Later ordinary v3 events retain their own protocol.
The existing review assessment is an actual nonempty string, not a coerced value.

The typed frozen-current v1 JSON uses a dedicated consistent reader/writer. Its
snapshot retains the existing 64 MiB decoded-context capacity; the fixed v1
wrapper and native newline do not consume that allowance. Original fields,
encoding, path/raw-hash and logs/root boundaries remain bound. Sealed contents
are readable by this same reader before native handoff/reservation, at the end
boundary and in historical/live proof consumers. Generic JSON remains at its
existing 16 MiB limit; no compression, quota, new context version or storage
framework is introduced.

Specific Git subprocess nonzero/timeout errors during end-context recomputation
produce permanent negative stability facts and actual elapsed-cost settlement,
without changing raw assertion/exit or confirmed cleanup/reader observations.
Known malformed intent/descriptor/lineage scope remains local; diagnostics for
unverified observations name authentication accurately and retain actual errors.
After strict historical validation, known current live input/context read errors
are applicability misses through the existing false/incomplete result. A broken
current declaration cannot turn its negative end fact green or cancel an
independent necessary consumer. Historical original checks remain outside that
live error boundary; no generic exception or new proof state is introduced.
No real K185/j6 mutation or recovery, broad receipt/locking rules, full regression,
production admission, fingerprint publication or S2 work is authorized.


### Bounded authenticated fixture broker diagnostics (2026-11-12)

The maintainer-authorized I07 observability increment records best-effort
request-level diagnostics after the existing authenticated accept returns.
Timing v2 uses an explicit monotonic request origin and retains completed or
interrupted stage durations in finally. Its accepted field is null until a
boolean validation decision exists. A guard refusal or exception names its
safe failure stage; send status distinguishes not-attempted, started, failed
and completed. A completed send call does not prove client receipt.

Only enrolled source labels, bounded exception types and the existing safe
refusal codes enter this non-authorizing record. Requests, tickets, keys,
credentials, arbitrary client fields and exception text are excluded. Existing
v1 lines remain readable and are never rewritten. Idle accept timeouts create
no request rows. Logging faults cannot mask the original result or exception,
change a decision or trigger a second send. Abrupt termination can still leave
no final diagnostic; no terminal or cleanup fact is manufactured.

Listener/bind/authentication, OS ancestry, fresh source/permission checks and
the existing five-second server/client windows are unchanged. Attempt, proof,
budget and admission protocols are unchanged. New isolated native interface
passes and explicit slow/send fault fixtures cannot establish the historical
timeout cause, settle original114, confirm the original eleven-node unit or
grant real owner recovery. Historical failures and original owner barriers
remain; full regression, publication and S2 remain outside this increment.


### Bounded workflow budget physical I/O compatibility (2026-11-12)

The maintainer-authorized I07 budget completion increment repairs the observed
263-UTF16-unit event creation failure in the existing workflow_unit_budget
supervisor. Its event append/read, directory creation, ledger existence/read,
checkpoint temporary write/replace and report write use the existing replay
Win32 extended physical spelling. The module remains independently importable;
no reverse Skill dependency or global path framework is introduced.

Logical scope, event environment values, argv, identities, contents, cumulative
costs, original total/idle limits, cancellation and cleanup retain their existing
contracts. Missing owner directories still make a child event append fail; I/O
errors are not discarded or treated as an empty ledger. No system setting,
authentication, listener, protected shared LLM entry or publication changes.
New isolated native interface evidence does not settle original114, confirm the
original eleven-node unit, prove historical timeout cause or grant original
owner recovery. Original failures, budgets and all prior diagnostic evidence
remain; complete regression, production publication and S2 remain outside scope.


### I07 bounded review-loop observation binding (2026-11-12)

The maintainer-authorized review-loop iteration 1 retains the existing I07
budgets, authority and all historical source/evidence. Physical budget spelling
is lexically absolute: it does not resolve the final ledger symlink before
creating the sibling checkpoint and replacing the ledger directory entry.
No new symlink denial, path framework or operating-system setting is introduced.

Broker timing v2 retains its reason semantics and adds an optional bounded
error_code independently, so a guard refusal and send failure remain observable
together. Old v2 rows without that field remain valid. Non-object JSON uses the
existing TypeError refusal path; unknown client labels remain redacted. Listener,
authentication, fresh checks, one-send behavior and five-second windows stay fixed.

The isolated test fixture's best-effort capture preserves the original call
outcome. An incomplete capture cannot supply a complete witness. Its local
manifest binds actual events/report/ledger bytes, logical source and copy paths,
node and Attempt scratch through the existing testcase JUnit user_properties.
The outer reader first verifies the native Attempt, then checks the digest in
that Attempt's sealed junit.xml and rehashes the copies. No collector, Attempt,
proof schema, signature or global fingerprint protocol changes. Copies retain
authorizes=[] and never become budget, owner, pass or recovery authority.
Nested report exits/reasons, finite costs, actual monotonic event order and final
ledger continuity are checked within one observed owner. Intentional cancellation
does not require exit zero. Historical JUnit and copies are never backfilled.
New isolated evidence cannot settle original114 or confirm the original unit.


### Declared target input unavailability (2026-11-16)

The maintainer-authorized `spec-target-input-locality.md` repair keeps the existing
evidence owner and candidate/root identity. Only explicitly declared implementation,
fixture, configuration, data or dynamic-input absence after the ordinary
containment/reparse check, and PackageNotFoundError from one
named distribution lookup, produce a target-local
`toolchain.regression-input-unavailable.v1` diagnostic. It is not an executable
input contract. Every target, obligation, role, required_by edge and exact cause
is retained. Distribution absence is environment-related; file ownership is
component only when explicitly known, otherwise unknown. Unknown schema, global
policy, unsafe/link paths, interpreter failures and unexpected errors retain
their original refusal boundaries.

Unavailable targets are not dispatched or reserved. Independent targets and
their authentic reused proof continue, while a required gap prevents complete
measurement. Explicitly proved unrelated incidental gaps remain reported without
delaying primary measurement or its existing consumers. Fresh broad snapshots
and FROZEN proof cannot excuse concrete absence. Obtainable inputs with unknown
dependency completeness retain the existing genuine fresh execution path.

After a real process finishes, a missing declared input leaves the immutable
Attempt, raw exit/phases, cleanup and actual settled charges intact. Only its
group becomes unstable and its current claim incomplete; restoration cannot
make that negative execution-end fact green. Historical live=False original
verification keeps its sealed meaning. Existing budgets, broker/bridge ownership,
publication and original K185/j6 barriers are unchanged. Verification uses new
isolated fixtures and append-only logs; no full regression, production admission,
fingerprint publication or S2 continuation is authorized by this increment.


### Read-only native v2 success applicability (2026-11-16)

The maintainer-authorized legacy-success-reuse increment consumes completed
native v2 units through an explicitly versioned legacy-success reference. The
reference retains the original Session/candidate/context, physical binding,
producer root, nonce, report, exit, cleanup and budget artifacts. It is not a
v3/v4 Attempt and never claims that a running original Session is terminal or
transfers its owner, reservations or execution rights. Pristine success uses the
direct path. A failure prefix delegates exclusively to the existing original-owner
historical_resolution check for two confirmations and bound review; unknown or
unclosed history refuses locally. A valid success retains prior failure counters
without increment or reset and preserves the reviewed final original bank.
Discovery follows existing
registered origins and exact collected child selectors, never an arbitrary log
scan. Related failures, unsettled banks and held associated owners still refuse.

The evidence owner separates sealed producer provenance from actual target
dependencies at current applicability. Real imports, explicit declarations,
fixtures, configuration and dynamic inputs remain compared; collector execution
rules are independent required inputs. Byte equality or versioned whole-module
AST compatibility binds imports, try/global rules and every result-producing
Collector method. Only the exact approved observation AST is excluded. One
complete hash-bound historical owned adapter has an explicit migration to this
shared result protocol; an arbitrary matching schema/class name is insufficient.
Older class-only projection metadata remains historical, never current authority
for different collector bytes.

New current contracts seal target-input and collector compatibility facts so
historical live=False reads do not reread changed current target source.
Source/body/signature/decorator/semantic identity can retain an empty-to-derived
assertion representation without claiming new behavior; actual helper-byte
changes still invalidate applicability. Existing additive/succession mappings
and archives remain unchanged. Source-audited declarations cover the explicit-tempdir
model_config unit, the Quick Dev and VDD model-routing units, workflow model routing,
artifact-proof compatibility and the temporary-root task ledger. Actual reuse is
established only by each shared-verifier batch result; these declarations do not
claim that all five additional units passed. Other unknown cohorts are not promoted
by static identity. Startup values required by the existing input contract need
hash-bound native runtime observations of the relevant values. Current empty
values cannot reconstruct unknown old values; absent metadata remains a local
applicability gap even when the original success independently authenticates.
All coverage/measurement/admission/startup consumers use the same native-original
and applicability verification. Original failures, costs, K185 owner barriers and
all prior evidence remain; no new execution, publication or recovery is granted.


### Explicit current fresh baseline and Windows status reads (2026-11-16)

A new deterministic run may request --fresh-baseline. It skips historical success
prefill while retaining current-run equivalent physical grouping and every existing
unavailable-input, failure-prefix, original-owner, lease, cumulative-budget, retry,
cleanup and applicability check. Actual fresh claims still require genuine native
Attempts. The default continues to reuse applicable proof.

The mode is recorded in the run and its immutable origin. Resume inherits that
mode and offers only completed proof from the same fresh parent chain to the
shared verifier; pending targets cannot silently consume older historical success.
Existing terminal-owner and current-applicability requirements still apply.

An ordinary Windows JSON reader can transiently deny atomic replacement. The
existing atomic writer retries only Windows errors 5/32, at most five attempts
with 50/100/200/400 ms delays. Persistent failure propagates the original OS error
and preserves the prior record. This changes no ACL, owner, reservation or budget.

### Explicit independent verification cycle (2026-11-16)

The maintainer may explicitly start a new current verification cycle with
--new-cycle NAME on the normal run CLI. This supersedes historical failure
confirmation and cumulative old-cost prerequisites only for that named cycle.
It implies fresh execution and creates a unique immutable manifest, independent
lineages and cycle-prefixed banks, retaining 1800 seconds, two failures and three
attempts per target within the cycle. Prior originals, failure outcomes, costs,
owner records and leases remain unchanged and hash-referenced, never passed by
new success. Default runs retain their existing historical policy.

Resume inherits its cycle and verifies only its own parent-chain completed
proofs. Actual native requests, exit/phase/cleanup records, shared proof readers,
three-worker ceiling and current-root scope/resource ownership remain mandatory.
Different execution roots use private scratch and independent budget domains;
remote old reservations or incomplete old scope metadata alone do not create a
new-cycle gate. An actually held identical declared shared-resource lock still
blocks the related job. This mode grants no historical-owner takeover, old lease
release, admission, publication or business deployment.

### Owned Windows native fixture scratch (2026-11-16)

Current native orchestration uses an exclusively created short directory under
Windows Temp for disposable pytest fixtures. The same sealed owned-scratch value
binds --basetemp, TMP/TEMP/TMPDIR and TestChannel's exact authorization boundary;
the parent directory never becomes an authorized fixture workspace. Native raw
records keep their original logical logs paths. Older bindings without this
optional versioned field retain their exact historical argv geometry.

The owner nonce, execution root and output binding are copied into immutable raw
records. Only a successful exit with confirmed process cleanup, complete reader
and settled budget permits deleting this owner's private tree through the existing
checked cleanup algorithm. Failed/unknown executions retain the short tree and
its logged reference. Changed ownership refuses deletion. This fixes WinError206
without Windows configuration/ACL changes, broader fixture permissions, changed
budgets, altered test outcomes or a new publication right.

A refused disposable-tree cleanup keeps its owner/tree and records the exact
local refusal. It does not weaken ownership/alias guards, pretend the tree was
removed, alter the confirmed process cleanup fact, or cancel independent jobs.

### Typed full-catalog run observation capacity (2026-11-16)

The deterministic orchestration RUN record embeds the full catalog plan. Its
dedicated reader accepts at most 64 MiB of raw UTF-8 JSON, including framing and
newline, and requires the existing RUN schema and logs/root path boundary.
Status, observer and control share that reader; fresh resume reads its parent
RUN references through it while preserving exact raw SHA and reference-shape
validation. This is a typed run contract, separate from the existing decoded
frozen-context capacity. Generic JSON remains limited to 16 MiB.

This fixes observer failure on the existing 45,536,138-byte full-run record.
Historical error arrays and originals remain immutable; readback never creates
an old observation. Notification identity/dedup, pause/cancel behavior, scheduler
error reporting, execution/budget/owner rules and publication remain unchanged.
No payload cache, compression, global fingerprint or unbounded reader is added.

### Native fixture cache-prefix startup consistency (2026-11-16)

The existing native recipe uses the two-token interpreter option
`-X pycache_prefix=<complete absolute path>`. The OS-owned runner ancestry parser
recognizes at most one such prefix in addition to its existing -B/-u options.
Missing/relative values, duplicate or unknown -X options and attached shorthand
remain unsupported. The original -X utf8 refusal in this cache-only contract is
superseded by the deterministic regression launch prerequisites below.
Interpreter image, Windows venv parent, canonical root/script/action and actual
OS ancestry checks retain their original authority.

The isolated fixture invoke helper forwards only the parent's pycache_prefix
option so its frozen candidate and real child recomputation share that startup
input. Candidate/runtime/xoptions full equality and drift refusal remain intact;
no environment field is deleted, normalized away or synthesized. Except for the
explicit UTF-8 forms below, other -X modes receive no new support. This is
startup-contract compatibility, not an owner,
budget, historical recovery, security-setting or publication exemption.

### Typed regression candidate read capacity (2026-11-16)

The candidate payload used by the authenticated regression test channel can
exceed generic record size because it contains the complete enrolled Skill
inventories. Its dedicated reader accepts at most 64 MiB of raw UTF-8 JSON,
including framing/newline, and requires the existing
`toolchain.skill-baseline-candidate.v1` schema and Skill mapping. Generic JSON
retains its 16 MiB bound. The live channel preserves the existing canonical
candidate SHA comparison with the authenticated context; its OS ancestor,
key/root/entry/fixture and live input checks are unchanged.

The --candidate test input and the existing resource-reentry candidate read use
the same typed decoder, retaining their original complete candidate equality
checks and path authority. This read-capacity correction does not admit a Skill,
revive an old owner, execute a repeated command, publish a fingerprint or weaken
any source, content, runtime or budget check. Malformed, oversized and changed
candidate content continues to refuse.


### Verification-cycle execution-unit cost ownership (2026-11-17)

The maintainer-authorized regression repair clarifies the bounded unit for newly
created verification cycles. A selector with non-equivalent consumer obligations
requires distinct physical executions; these are not retries of one another.
New cycle manifests declare obligation-group.v1. A stable selector plus its
obligation members owns its 1800-second cumulative, 600-second idle, two-failure
and three-attempt allowance. Equivalent obligations still share one execution
and one cost bank. Retries and candidate changes retain unresolved group costs;
merging overlapping members cannot discard their banks or original failures.
All attempts remain in the target lineage and total physical costs stay visible.
Old manifests without this declaration preserve their selector-scoped semantics.
No historical result, budget, admission or verification-cycle record is rewritten.

### Clean regression and independent reuse planning (2026-11-17)

The maintainer-authorized regression interface distinguishes two explicit modes.
Clean measurements execute each consumer's obligations independently and suppress
historical and same-round result sharing. Reuse planning is a separately callable
component using the same catalog, raw Attempt verifier and lineage/budget guards;
consumer order follows actual sharing opportunities with stable ID tie-breaks.
Consumer stages do not overlap, while reviewed safe work inside a stage may overlap.
Reuse is confined to one explicit current verification cycle. A new round uses
--new-cycle; later runs use --cycle and discover only its exact target lineages.
Explicit terminal source runs must belong to that cycle and are discovery inputs,
never trusted success claims. Historical or cross-cycle reuse is refused. Existing
cycle costs, failures and native retry-review authority remain intact. Legacy
resume cannot downgrade a new-mode candidate into an ordinary ready measurement.
A complete compatible source may project to an equivalent consumer obligation;
the derived claim records the original source obligation without rewriting native
membership. Unknown inputs and unsupported contexts remain local misses/blockers.

New mode execution requires the exact target Git root, an existing HEAD commit,
a completely clean tracked/untracked worktree and an explicit bounded new or
existing current cycle. Clean mode always starts an explicitly authorized new cycle.
Read-only planning reports dirty state. The owner never cleans, stages, stashes or
commits the checkout. Result paths default from the root, explicit cycle, mode and fresh run nonce;
all child result/budget paths derive from the same owner. Windows owned scratch v2
keeps an explicit compilation cache beside its short private temporary tree, avoiding
nested producer/log/source path multiplication. Historical v1 owner argv and all
original evidence retain their exact read semantics. Extended physical I/O spelling
also preserves all predecessor fixture bytes when copying long source paths.

Initially new-mode terminal results are review-required candidates. A recorded LLM
review binds the concrete plan/result, Git HEAD and exact obligation set. The code
rechecks raw proof and current inputs; a review cannot override native failure,
unknown cleanup, scope, isolation, resource or finite budget constraints. This mode
does not publish a measurement/admission or replace the existing publisher. Future
rules-only adoption requires an explicit source policy change; no heuristic stability
threshold or automatic waiver is introduced. The first scoped commit precedes real
activation. Targeted clean Git fixtures do not authorize another full regression.

Failure diagnostics distinguish process execution, exit/timeout/cleanup, collected
nodes, missing call phases and failed setup/call/teardown phases. Shared or unknown
failure scope remains unassigned; it is neither an unexecuted test nor proof that a
particular consumer Skill caused the failure. Historical reports remain immutable.


The source-owned isolation field fixture_location=repository is registered only
for the two actual VDD CLI integration targets requiring both repository-contained
workflow outputs and candidate-channel scratch containment. Their Windows owner
creates a private tree under root/logs/.native-scratch. Other targets retain the
short external owned tree. Both existing guards remain mandatory; neither an
arbitrary logs directory nor a model-selected path satisfies scratch authority.
Test children preserve the already supported Python cache-prefix startup context,
and fixture markers are read through sealed native_scratch bindings. Termination
fixtures verify all three budget, scope and lineage lease families, not just three
budget leases. Local transport mocks use extended physical I/O for long outputs.


### Applicable historical reuse and independent clean owner (2026-11-17)

This maintainer-authorized correction supersedes the same-cycle source restriction
and all-mode dirty-worktree prerequisite in the preceding clean/reuse section.
The independent reuse component discovers registered historical target lineages,
known cycle manifests and registered legacy successes, plus explicit terminal run
sources. Source cycles are evidence provenance, not applicability gates. Complete
relevant input, environment, coverage, isolation and raw native proof contracts
permit reuse across cycles and unrelated whole-candidate changes. Unknown or
changed related contracts remain misses; no static unknown is promoted.

Related original-owner histories remain authoritative across all source cycles.
Original budget chains/current settlements, reservations, scope and lineage
ownership, later failures and required confirmations/reviews cannot be discarded.
The existing verifier supplies these checks. A new reuse destination cost domain
cannot reset an unresolved related original failure. Confirmation execution stays
in that original domain; retained source banks and proofs are never rewritten.

Reuse plan and run refuse dirty Git state before discovery/output. Clean plan and
run call the native owner through shared execution contracts without loading the
reuse component, accept existing dirty state without cleanup, and share neither
historical nor same-round proofs between consumers. Existing raw current-input,
finite-budget and process/cleanup boundaries still apply. Review records bind the
actual mode; relabeling a reuse result as clean cannot change its prerequisite.
No historical result is retroactively labeled as validation of this source revision.
Targeted fixtures do not authorize a third full run, admission, push or merge.


### Read-only original regression evidence roots (2026-11-17)

A clean target may use explicit original repository roots for read-only reuse
planning. Original native references, producer roots, cycle and budget ownership,
failure confirmations and raw receipt hashes remain authoritative at their source.
The planner compares freshly computed target contracts against those sealed facts;
another root's frozen-current observation cannot complete unknown target inputs.
This extends source selection, not execution or admission authority. External roots
are plan-only and cannot enter clean measurement, execution or candidate review.
Source dirt is reported without mutation. Target Git cleanliness and all existing
native proof, owner and failure checks remain required. Counts distinguish reusable,
complete-contract misses and pending input/provenance blockers per consumer.


### Controlled hard-interruption quarantine (2026-11-17)

The maintainer authorizes a narrow recovery entry after a regression coordinator
is hard-killed before its finalizers. The ordinary resume, owner-only lease
release and unknown-cleanup rejection remain unchanged. The new `recover --run`
entry verifies the original root, native candidate/runtime bindings, post-Job
process-start receipt, exact frozen command, reservation, scratch owner and channel.
The existing Windows recipe is supported for both `clean` and `fresh-shared`
origins. The original continuation, process launcher and Job implementation must
match their native frozen runtime bindings and the current containment semantics.

This private Job is unnamed and non-inheritable, is assigned while the collector
is suspended, disallows breakaway and sets KILL_ON_JOB_CLOSE. Its sole owner
handle is destroyed when the original coordinator terminates. The kernel contract
terminates all associated processes on that last close. Recovery additionally
pins terminated owner/collector identities or requires the kernel no-such-process
result, and exclusively reserves the original loopback channel port during
verification. Live, inaccessible, unsupported or inconsistent resources block.
PID disappearance alone never authorizes recovery. No historical Job handle or
normal drain receipt is claimed to have been recovered. See the primary Win32
contract: https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects.

Recovery appends one operational quarantine receipt. Original run state, exits,
case reports, scratch, leases, reservations, completed results and failure history
remain byte-for-byte intact. Missing exits remain missing and the interrupted
result remains incomplete and nonreusable. Actual interrupted cost is explicitly
unknown; the full reserved remainder is charged in the quarantine accounting,
leaving zero allowance in the original domain. This is conservative accounting,
not a claim of measured elapsed time or a renewed native budget. Original native
reservations continue to block reuse.

An explicitly requested independent clean verification may consume that receipt
once through `orchestrate-run --mode clean --interruption-recovery`. The owner
revalidates original evidence and stopped resources before exclusively claiming
the successor. It requires a separate nonnested root with no prior runtime budget,
cycle or lineage domain, the same explicit selectors and consumers, and a distinct
named clean cycle. It uses ordinary finite per-consumer native banks and imports
no test results. A consumed claim cannot silently retry. Reuse mode, in-place
continuation, deletion of old leases, synthetic successful termination and
admission remain outside this recovery authority.

When a cleanly isolated target already has independent applicable native proof,
reuse may consult a distinct discovery root without importing its quarantined
`fresh-shared` result. It revalidates the quarantine, retained acquisition,
stopped resources, exact cleanup-only selector, original reservation, settled
sibling budgets, and the absence of other overlap in that cycle. The abandoned
attempt remains incomplete and supplies no passing proof. This exception does
not authorize new execution against the old scope or bypass an active or
unknown owner, a genuine failure, or another unsettled lineage.

The successor freshness check covers this owner's skill-baseline budget namespace,
regression cycles and lineages. Other committed historical workflow budget domains
are retained candidate bytes and are not imported as regression test evidence.

### Frozen budget links in reuse planning (2026-11-17)

Registered frozen-owner links predate the v3 convenience failure/owner flags.
Their actual current budget and budget lease remain authoritative during reuse
planning. A missing bank, active reservation, held lease or unresolved failure
blocks the related selector even when those convenience flags are absent.
Only the existing original owner's authenticated confirmations and review may
resolve that failure. Planning never changes these original records or costs.

### Original-root evidence in bounded reuse execution (2026-11-17)

The maintainer-authorized independent reuse repair extends original-root inputs
from planning to explicitly scoped reuse execution and its existing LLM review.
This supersedes the plan-only restriction above. A derived external reference
contains the canonical original repository root and unchanged native reference;
it is provenance, not a new test result or relocated receipt. Complete current
target contracts and the ordinary original native proof/lineage verifier decide
applicability. Unknown contracts execute independently when otherwise eligible.

The native owner rechecks every selected original root's related failure,
reservation and owner domains before consuming work, including roots whose green
proof was not selected. Candidate review repeats these checks and raw proof
verification. A newly held reservation or failure cannot be waived by a saved
plan or LLM record. Original costs and memberships remain at their original root;
only genuinely new execution costs belong to the explicit destination cycle.
Unrelated selectors remain independent. No original evidence is copied, rewritten
or appended, and no result becomes admission. Clean mode rejects external sources
and continues to invoke its native owner without loading the reuse component.


### Verified controlled environment root projection (2026-11-18)

Controlled-pytest.v2 derives PYTHONPATH from the selected repository root and
installed distribution roots. Different original and target repository paths
therefore produce different sealed environment digests even with identical
execution inputs. Applicability may compare those derived paths only when both
complete native contracts have the same controlled profile, interpreter bytes,
distribution bytes, startup flags and remaining environment fields. Using the
authenticated original producer root and actual target root, the verifier must
reproduce each sealed digest independently from the current selected environment.
PATH, declared variables and startup values remain part of both exact digests;
no historical variable is inferred from a missing receipt or normalized away.
This applies to plan, native reuse execution and candidate review. Unknown
contracts, changed namespaces, unsettled original owners, budgets and failures
retain their existing blockers. Original proofs are never edited or relocated.


### Native startup path observations (2026-11-18)

The ordinary source-owned startup observer records PATH, PYTHONPATH and
PYTHONHOME with its existing fixed runtime fields. These three path values are
already selected by every input contract and required by the legacy parent/child
launch-context comparison. Their absence previously made authentic legacy
results remain environment-insufficient; test-only observer expansion did not
establish production behavior. Fixtures now use unmodified production sources.
No arbitrary profile variable, authenticated channel ticket or credential is
added to the recorded field set. Existing original receipts remain unchanged;
missing historical observations are not retroactively filled or treated as empty.
New fields describe new actual executions and grant no admission or owner reset.

The predicted startup binding and actual native launcher use one environment
constructor. It applies the existing executable/scripts path prefixes and typed
profile in the same order before capturing the fixed startup fields. Channel
credentials and temporary-directory bindings remain outside that observation.


### Read-only Git discovery state (2026-11-18)

Regression Git state queries use --no-optional-locks for both the target and
original evidence roots. Git status otherwise refreshes the original index stat
cache despite unchanged worktree bytes. Discovery must not write that cache or
contend on an optional index lock with a running original owner. Actual tracked
and untracked dirt still refuses the target; source dirt remains diagnostic.
This changes no evidence, input, budget, failure or cleanup applicability rule.


### Deterministic regression launch prerequisites (2026-11-18)

Maintainer-authorized repair distinguishes source-owned launch prerequisites from
complete reusable-input contracts. The fixed owner checks the selected scope
before native costs: actual UTF-8 interpreter startup, declared distributions
and imports in the real native environment, executable availability and bounded
version probes, and required Git subtrees from existing validator constants.
The child/grandchild probe exercises default file reads and text decoding. An
already UTF-8 parent propagates PYTHONUTF8=1 through the shared native environment
constructor; conflicting child I/O configuration is rejected, not hidden. Merely
setting an environment variable after interpreter startup is insufficient.
The OS-owned ancestry parser accepts one separated `-X utf8` or `-X utf8=1`
alongside at most one complete absolute cache prefix. Duplicate UTF-8 options,
`utf8=0`, attached shorthand and other interpreter modes remain unsupported.
Tests preserve the prior negative contract as an immutable source archive,
replace the obsolete UTF-8 refusal with an unsupported-mode refusal, and freeze
the positive candidate through the same actual UTF-8 CLI that executes it.
This succession changes no root, executable, ancestry, nonce, budget or publisher
authority and creates no admission from a test-only measurement.

Declarations live on catalog environment profiles and bind their source inputs,
resolved executable bytes and required Git subtrees into the existing target
input contract. No machine path is guessed and no unknown dependency contract
becomes complete. Fresh clean and mixed reuse execution validate before creating
cycles, budgets or native test processes. Pure authenticated reuse launches no
native test and retains the original measured runtime facts without inventing
new UTF-8 observations. Old evidence applicability and failure/owner guards remain.

The explicit preflight preparation option may atomically create only missing
required Git refs in an independent clean clone using already present history
objects from an explicitly supplied source. Each source subtree must match the
validator-owned constants. Shared Git storage and nested roots refuse. Existing
refs are never reset; HEAD and worktree bytes remain unchanged. Ordinary preflight
is read-only except private bounded probe scratch. No fetch, merge, automatic
install, global environment change, source receipt rewrite or admission is granted.

### Bounded historical applicability and explicit decisions (2026-11-18)

The maintainer authorized semantic reuse repair after an independent inspection
of the original full runs. Source prose and whole-candidate identity do not
replace actual test input applicability. Original records remain byte-bound and
unchanged; comparison views may omit explanation text from execution identity.

Source-owned catalog applicability profiles are limited to individually reviewed
read paths: explicit UTF-8/binary or generated ASCII, no ambient application input
or service, and sealed local imports. They preserve source and case identity,
interpreter/distribution bytes and actual pytest startup controls.
Selected runtime distributions include their active transitive requirements;
missing historical dependency identities remain explicit gaps, even if matching
package files happen to exist today. Such gaps can be closed by a separately
authorized current targeted native measurement, not by inventing old metadata.
Original source-backed collector observations can supply startup facts omitted from an
old profile binding. Current values never fill missing historical observations.
An encoding/path projection requires those authentic controls and a reviewed
nondependence on default decoding or ambient tools/configuration. Other units
retain strict comparisons. Nonrecursive Python namespace changes may project
only names that cannot shadow sealed source or installed plugin modules; arbitrary
dynamic imports and recursive content namespaces retain their existing boundary.

Typed file observations distinguish content reads from `is_file`. The latter can
derive original existence from a sealed file identity, but never derives a new
old content digest. A newly reviewed local closure can supplement required file
identities only from its authenticated original candidate. It records that the
original declaration was incomplete and refuses a missing or changed required
byte. This does not register unknown isolation as safe or add parallelism.

Every reuse-plan obligation reports a deterministic decision and reason together
with separate input, compatible-original and per-root history/resource status.
Pending audit notes cannot authorize reuse. A compatible original can coexist
with blocked adoption; original failures, leases, reservations and budgets remain
authoritative, and are neither erased nor declared settled by this comparison.
The first adoption still requires the bound LLM review, and grants no admission.

An unselected discovery root's process lease is not the selected original's
owner. Only for a complete source-reviewed contract with no service, dynamic
input, shared resource or execution context, and complete local state isolation,
its independent unselected owner lease can remain recorded without vetoing
another source's proof. The selected producer and destination retain strict
owner checks. Every source still checks actual active reservations, applicable
failures, missing/changed banks and original settlement evidence. Planning, native
execution and candidate review apply the same distinction; no PID-based cleanup,
lease deletion, invented terminal result or cost reset is allowed.

Source selection continues past a compatible original whose own history is
blocked, retaining that comparison and denial while considering later registered
originals. For a proven independent unselected root, an older frozen session's
global running state does not by itself decide a related completed unit. The
existing legacy verifier must authenticate that unit's original candidate,
context, physical membership, attempts and finite budget receipts. All related
physical executions sharing a bank fold in the original event order from its
original base; every prior must equal the preceding settlement, and the final
fold must equal the live bank. Missing, duplicate or reordered events refuse.
An explicitly pending unit with no attempts or events is retained as unexecuted,
not certified as passed; it cannot veto another independent source when the
shared bank is exactly reconciled and has no active reservation. Unknown states
or any recorded event without its attempt still refuse.
Missing proofs, failures without original resolution and active reservations
still block. This scoped check neither adopts that session's proof nor changes
its terminal state, leases or costs. Selected producers and destinations retain
their strict whole-owner checks.

For an unselected, disjoint discovery root, a stopped coordinator's retained
lineage lease may be reported as closed for a self-contained selector. The
verifier binds the lease and coordinator lease to the original run, checks
Windows process state, and requires every related request and bank to match a
registered, authenticated attempt with a complete exit and confirmed cleanup.
Applicable failures, unknown requests and unsettled banks still block. This
read-only check leaves all old leases, runs and budgets intact. The selected
producer and destination keep their normal owner checks. New native requests
include the actual coordinator, module and lineage acquisitions for their
physical groups alongside the worker's own budget and resource acquisitions.
Older requests can still be checked using their original run and bank bindings.

Within one obligation's planning pass, a source's observed blocked history skips
repeated authentication of its later references. Those references are explicitly
not evaluated, never marked compatible or passed. This is not a persistent trust
cache: the final all-root resource pass and execution/review rechecks remain live.

### Fresh staged sharing for an explicitly authorized round

The canonical owner accepts `fresh-shared` as a distinct mode. It plans
separate first and second consumer groups, uses a new finite cycle and rejects
prior run, prior cycle, legacy and external evidence sources. Reviewed complete
same-selector groups without external services, dynamic inputs or shared
mutable resources may nominate the first consumer as a same-run producer.
Stages drain in their deterministic order. Only an authenticated, passing
native attempt from this exact run, candidate and plan may satisfy the next
consumer. A failed or unavailable transfer leaves the second physical job
eligible for dispatch under its original independent group budget. The proof
retains the original consumer membership, identifies the equivalent receiving
obligation and counts same-run reuse independently of historical adoption.
The existing clean and historical reuse modes retain their own boundaries.

### Explicit reviewed measurement materialization (2026-11-18)

`orchestrate-materialize --result <result> --review <review> --out <new-output>`
is an explicit evidence-only bridge from a completed clean/reuse candidate to the
existing v2 measurement contract. Ordinary execution and `orchestrate-review`
remain non-publishing; their automatic-measurement boundary stays in place.
The bridge reuses the current candidate review, complete required-consumer
coverage, native attempt, lineage, predecessor, transition and derived-publication
checks. It cannot concatenate arbitrary run claims, waive unknown dependencies,
promote failures, change producer membership or grant workflow authority.

The measurement retains hashed result/review/run references and the original
coverage and attempt provenance, including environment facts and failure history.
Native report/request/exit transport copies retain exact source bytes and nonce;
external references resolve through the existing original-root validator. The
existing `admit` entry rechecks reviewed provenance and original native proof.
Output must be a new directory under `logs`; prior output is never overwritten.
First admission requires explicit `--bootstrap` and the existing empty-store,
all-subject and source-history checks. Existing predecessors retain normal
transition checks. Materialization grants no admission or component qualification.
Publication remains a separate explicit operation with all existing validations.

### Collecting evidence for a later composition (2026-11-18)

Clean `orchestrate-plan` and `orchestrate-run` accept the optional
`--require-composable-inputs` switch. This checks that each scoped obligation has
a complete input contract and a supported execution context before the owner
creates a cycle or starts a test. A successful scoped run still binds its own
original facts, and the reuse owner must independently recheck applicability,
original ownership and settlement. Ordinary clean execution retains its existing
ability to measure obligations with as yet undeclared input boundaries.
