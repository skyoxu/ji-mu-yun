---
name: vdd-execution-plan
description: Create or repair a complete verification-driven execution-plan directory when the user explicitly requests that outcome. Do not use for direct implementation of one standalone requirements Markdown file.
---

# VDD Execution Plan

Create plans that make observable behavior and current validation decide completion. This repository is maintained by one trusted person and an AI assistant: do not add multi-writer, signer, reviewer-identity, or adversarial-custody controls unless a separate requirement explicitly needs them.

Select the operation before loading detailed guidance. For create or repair, read [the planning guide](references/planning-operation.md), [the solo-maintainer standard](references/solo-maintainer-vdd-standard.md), [clarification rules](references/clarification-gate.md), and [lifecycle rules](references/lifecycle-state-contract.md). In the standard, read Governance Activation and Required Controls for both modes, Freshness And Repair when repairing, and Optional Controls only when that control is selected. For Skill maintenance, inspect the affected operation's references and run the package checks below; do not start a plan compiler merely to edit this Skill.

| Operation | Additional reading |
| --- | --- |
| Create a complete directory | Planning guide and common rules below |
| Repair or resume compilation | Planning guide; preserve the original target and inspect the first failed stage |
| Governance enabled | [Governance operations](references/governance-operation.md), including knowledge and Skill-input gates, before publication |
| Governance disabled | Current sources and planning rules; do not load governance procedures |

## Phase Service State And Governance Mode

Resolve governance from `PHASEA_SERVICE_STATE=development|test|production`;
an unset state is `development`. `auto` disables governance in development
and enables it in test and production. An explicit `--governance-mode
on|off|auto` overrides `JIMUYUN_GOVERNANCE_MODE`, which overrides the phase
state.

With governance disabled, do not create frozen knowledge or Skill-input
attestations, source-freeze/conformance, external review, candidate binding,
maintainer authorization, review lineage, custody, signature, or `95-*.md`
governance artifacts. Inspect the current repository sources directly and keep
the plan compact. This never removes behavior/acceptance coverage, dependency-
scoped implementation slices, one failure intent per active behavior, runnable
targeted commands, RED ownership by Quick Dev, declared write boundaries, or
the terminal full validation command.

## Route Input Before Profile

One standalone requirements Markdown file routes to direct implementation and creates no VDD directory, lifecycle bundle, 95 report, or Bootstrap run. Only an explicit request to create a complete execution-plan directory routes to VDD `create`; only an explicit request to repair a complete existing directory routes to VDD `repair`. Never infer either VDD route from file contents or growing task complexity.

## Canonical Compiler Entry

Skill admission binds this package’s own instructions, built-in references, schemas, assets and runtime helpers (excluding test modules). External runners, requirements, task extensions and Knowledge have separate validation and freshness checks; changes to those components never expire this Skill admission or require its fingerprint publication. A component failure blocks the affected execution with its own diagnostic. Repository workflow links describe external interfaces, not additional Skill-owned bytes. Use [baseline maintenance](../../../docs/workflows/toolchain-skill-baseline.md)
for the controlled fixture-only candidate route; it grants no formal task authority.

For VDD `create` and `repair`, `scripts/vdd/compile_plan.py` is the only public plan compiler entry. Invoke it as a process from the repository root; callers must not import the internal semantic compiler modules directly or hand-author `plan-ready`. The CLI installs the complete repository-owned semantic patch stack and alone may publish current canonical plan artifacts, preserving the repository/plan authority boundary accepted in [ADR-0041](../../../docs/adr/ADR-0041-bootstrap-review-execution-control-plane-ownership.md).

Use the selected profile with the canonical entry:

```text
py -3 scripts/vdd/compile_plan.py --requirements <requirements.md> --out-dir <execution-plans/plan> --profile <standard|resumable|self-hosted>
```

For an existing failed compiler directory, add `--resume-from first-failed-stage`. A nonzero exit remains a VDD repair result; no caller may promote it. The explicit `--stop-after v3` option returns normal `paused` with exit 0 after V3, V3A and execution preflight, before V4. This is not `plan-ready`, publication or implementation permission. `--recommendation-only` performs no plan publication and never represents readiness.

Resume replays validated candidates, not an unchecked program counter. V0 source
preflight and the cheap current V2 structural guard run again. Identical frozen
V1 section content, interpretation context and extraction rules reuse the
content cache; query episode/stage/time and Git-only provenance do not force
new extraction. Changing a real source section or its interpretation context
invalidates that extraction. Full-domain source checks keep their own native
input/partition validation and can be reused when that domain is unchanged.

For an interrupted older caller-session run without content-cache metadata,
add `--resume-worker-session <original-session-directory>`. This reads only the
explicit transcript and requires the matching returned request/response, native
cache, output and schema-valid native receipt. A timeout, cancellation, missing
result or unconsumed answer cannot satisfy it. Nothing is injected into old
caches/state and no `plan-ready` witness is invented. The current query/security
gate still runs before replay. Corrupt matching evidence blocks. See the planning
guide for the exact route and limits; resume proceeds through V3/V4/downstream
gates instead of stopping at V3 automatically. To choose a normal V3 boundary,
pass `--stop-after v3`; this option is limited to ordinary create/resume, not
fixture, recommendation or semantic/handoff repair modes. The public compiler
saves a non-authorizing, source/domain/profile/rules-bound native V3 candidate
under `.compiler-work/v3-checkpoints/` only after both V3 preflights pass.
Resume the same output using `--resume-from first-failed-stage`, omitting
`--stop-after` to continue to V4 or retaining it to pause again. Current query,
V0/V2, native V3 candidate gates, normalization and preflights still run. A
matching candidate avoids V3 regeneration; input/rule changes miss that candidate
and use normal dependency-bound caches. Corruption or current contract failure
blocks, never becomes a successful pause. No canonical lifecycle state is
published at this boundary.

For an already reviewed plan whose only defect is the Quick Dev execution
handoff, use `--repair-quick-dev-handoff-from <predecessor-dir>` with the
unchanged requirements and a distinct empty successor `--out-dir` inside the
same repair scope. The predecessor profile is retained. This mode preserves
semantic scope and records V1/V4 reuse; it performs no model calls. Read
[the planning guide](references/planning-operation.md) for its exact limits.

For an existing handoff whose only defect is an absent test already bound by
its snapshot, pytest argv and selector, repeat `--handoff-planned-test <path>`
with `--repair-quick-dev-handoff-from`. This explicit mode changes only the
affected `planned_new_files` and slice identities; it retains every oracle,
owner, command, runtime role and dependency. It creates no file or execution
proof. Existing, tracked-deleted, symlink, forbidden or unbound paths reject.
Do not combine it with role, launcher or test-root repair. The normal handoff
mode is unchanged. See the planning guide for source checks and reuse limits.

For a wrong V3 contract discovered after publication, use
`--repair-published-v3-from <plan-ready-predecessor> --v3-contract-repair <json>`
with the original requirements, predecessor profile, and a distinct empty
sibling successor. The compiler validates the published source/V4 witnesses,
rehydrates unchanged V3 contracts, and requires fresh V4 and downstream gates.
It does not modify the predecessor or import prior execution evidence. See the
planning guide for restrictions.

If independent V4 also proves a genuine source gap in that published repair,
`--published-v1-gap-extension <json>` may append only separately authored,
source-bound obligations with complete inline V3 contracts. The published
predecessor and failed attempt remain untouched; all other V1/V3 contracts are
reused, while V4 and downstream gates run anew. See the planning guide.

When V4 proves that a frozen V1 obligation itself contradicts a normative
transition contract, use the explicit `--published-v1-replacement` input. It
must name the approved source-bound replacements and provide complete V3
contracts for the resulting new obligation IDs; old V1/V3 evidence is not
silently relabeled. V4 and all downstream gates remain mandatory.

## Explicit Phase source scope

The default V3 route retains its Phase/runtime exclusions. For an already
authorized Phase task, the public compiler accepts `--source-scope <json>`;
see [the planning guide](references/planning-operation.md#explicit-phase-source-scope).
The caller input binds current requirements, an Accepted ADR fragment, the
existing task authorization record and exact source/test/document paths.
It is not protected-write approval or execution permission. Worker-supplied
scope claims cannot select it; missing, invalid or changed inputs fail closed.
Runtime writes remain excluded and explicit forbidden paths take precedence.
The scope inputs remain frozen execution dependencies and bind V3 candidates.

## Execution budgets

The public compiler supervises independent work units with a default 1800-second
total and 600 seconds without real progress. Before V6 there are no execution
slices: V1 extraction/source-check calls and V3 contract batches are units.
Container stages exclude time spent in independent child units; a long healthy
sequence is not killed because its round total exceeds 1800 seconds. Repeated
attempts of the same content-bound unit share the cumulative allowance, including
explicit resumes. Real subprocess bytes and completed native sub-units count as
progress; polling, file touches and artificial heartbeats do not.

`--unit-timeout-seconds` and `--idle-timeout-seconds` select finite execution
limits at the public entry. Native worker defaults are 1800 seconds; an explicit
shorter transport/descriptor limit still applies. Caller-session requests use
the same default total; do not pass the old 600-second host *total* when the
intention is a 600-second *inactivity* limit. Timeout/cancel terminates the owned
process tree, retains caches and appends non-authorizing diagnostics under
`logs/workflow-unit-budgets/`. The budget ledger is cost history, not successful
execution or cache authority. Cache/recovery validation still owns reuse.

Do not wrap normal compilation in an aggregate 1800-second watchdog. Old
per-run supervisors remain historical and must not be reused. The separate
real-worker quality evaluation harness has its own explicit aggregate benchmark
cap; it is not the production recovery route. Inspect
`plan/.compiler-work/compiler-progress.jsonl` for stage/worker start and return
events; an unmatched start locates the last observed wait, not its cause.
Timeout is never acceptance evidence. Existing caches and worker outputs remain
available for offline diagnosis; late responses do not resume a killed parent.

Before V4 Acceptance alignment, the compiler checks the projected execution
contract and reports bounded diagnostics. Transport failures do not enter schema
repair; absent planned production owners produce a Quick Dev first-use warning.
Follow [classified repair guidance](references/planning-operation.md#execution-preflight-and-classified-repair-2026-10-20), preserve unaffected contracts,
and never treat a diagnostic as plan or implementation authority.

## Choose The Profile First

Choose the least complex profile that serves a real consumer. Record the selected profile and reason in the plan.

| Profile | Use when | Required additions |
| --- | --- | --- |
| `standard` | Ordinary feature, fix, documentation change, or bounded refactor | One compact plan document, lifecycle state, Git baseline/current scope, implementation slice(s), declared failure intent and acceptance targets, targeted commands, and one terminal full validation command. |
| `resumable` | Work crosses sessions, has dependent slices, or can leave partial state | `standard` plus compact resume state, dependency-scoped slice status, recovery instructions, and an indexed append-only `95-*.md` report. |
| `self-hosted` | The work changes VDD, Quick Dev, acceptance/review routing, or a controlling validator | `resumable` plus only the protocol fixtures and migration checks consumed by the changed workflow. Stabilize the changed layer with targeted checks before one end-to-end replay. |

Do not create fixed `00-08`/`96-99` books, custom schemas, a custom validator, mutation fixtures, a 95 report, Bootstrap Review, trust roots, attempt ledgers, or effect-fold records for a `standard` plan unless a concrete consumer cannot use an existing repository command or contract. One owner artifact may map requirements, sources, acceptance, and coverage.

## Clarify Only Material Boundaries

Inspect repository authority, current state, relevant callers, protected paths, and existing tests before asking. Ask only when an answer changes scope, compatibility, destructive behavior, protected-path approval, or acceptance. Zero questions is valid.

An initial explicit write authorization is enough to begin writing when no material blocker remains. Persist a minimized clarification/resume record only when an unresolved decision must survive a session boundary; do not create an active-run registry, cross-process lock, or identity attestation by default. `clarification_state.py` is an optional single-writer resume helper, not a default plan artifact. Its current state uses typed, acyclic CQ dependencies and explicit invalidate/reopen; legacy state is hash-bound and read-only, and sensitive current state terminates in a sanitized quarantine envelope.

## Lifecycle And Implementation

Use the static transition contract in [references/lifecycle-state-contract.json](references/lifecycle-state-contract.json):

`draft -> plan-ready -> implementation-authorized -> implementation-complete -> acceptance-passed -> archived`

VDD owns `draft` and `plan-ready`. With governance enabled, the maintainer
may explicitly publish `implementation-authorized` without Bootstrap evidence;
Bootstrap Review is optional supplemental evidence and never publishes a
lifecycle state. With governance disabled, `plan-ready` routes directly to
Quick Dev and no authorization receipt is created. Quick Dev may publish only
`implementation-complete`; acceptance and archive are separately owned. New
plans emit no old state names; repair plans may read them only through the
documented compatibility adapter.

For each slice, name its intended behavior, failure intent (the test selector and
expected observable failure before the change), GREEN/acceptance target,
declared downstream dependents, and recovery action. VDD owns none of the RED
execution: it must not emit a RED command descriptor, mode, run ID, receipt,
hash, predecessor, or imported historical evidence. Quick Dev resolves the
declared selector after freezing its current candidate, runs the RED command,
and owns the resulting observation under its current run directory. A VDD plan
that finds the behavior already present removes it from implementation scope and
keeps it only as current regression/terminal coverage; it must not use a
legacy path to manufacture a missing RED. Legacy RED import remains a
read-only compatibility path for already-versioned historical plans, never an
artifact that a newly created or repaired VDD plan may publish.

During repair, first stabilize the smallest affected layer. A slice-local change invalidates that slice and its declared downstream dependents only. A shared lifecycle contract, global validator semantic, baseline content identity, or dependency used by every slice requires one terminal full replay after targeted stabilization. Targeted validation never authorizes completion. Before publishing `implementation-complete`, run one current terminal full validation.

## Candidate, Review, And Reports

Use current scoped Git identity for provenance and content-bound execution inputs for TDD freshness; preserve invalidated evidence as historical. Only when governance is enabled, read [governance operations](references/governance-operation.md) before freezing inputs or preparing review/report artifacts. That guide preserves a stable `lineageFamilyId` derived from the original plan target. A successor does not reset that budget; require a hash-bound `inspect-lineage` projection even when it reports zero rounds and a root-cause callsite inventory before review re-entry.

Bootstrap history indexes, cost-calibration candidates, and synthetic shadow
corpora are non-authorizing operational inputs. VDD may use their cost signal
when presenting an optional review, but it never treats a historical finding,
similar sample, or prior clean run as current plan readiness. Exact finalized-
envelope reuse belongs to the consuming acceptance workflow and requires a
fresh Bootstrap validation plus byte-identical current candidate binding; VDD
does not select or import that envelope.

## Completion

Do not claim completion until the selected profile's required artifacts exist, each active requirement has an observable acceptance path, the declared RED/negative or legacy path is recorded, targeted repairs are stable, and the current terminal full validation passed. `plan-ready`, `implementation-authorized`, `implementation-complete`, `acceptance-passed`, and `archived` remain distinct.
## Repository-Owned Package Validation

Use this repository-owned command for Skill package validation:

```text
py -3 -B .agents/skills/vdd-execution-plan/scripts/validate_skill_contract.py --skill-root .agents/skills/vdd-execution-plan
```


For Skill maintenance also run `py -3 -B -m unittest discover -s .agents/skills/vdd-execution-plan/scripts/tests -p test_validate_skill_contract.py`.

An explicit `--runtime-red-intent <failure-intent-id>` on handoff repair binds
a reviewed executable assertion to an expected-red role without changing its
requirement category or existing diagnostic family. This is not automatic
Governance conversion. See the planning guide and ADR-0041; approval decisions
can never become runtime implementation authority through this option.

## Online caller-session route

For an online temporary workspace without authenticated Codex CLI, use the
explicit [caller-session route](../../../docs/workflows/caller-session-execution.md).
It invokes this Skill's existing native entry and retains its gates and lifecycle
ownership. Local Codex CLI defaults remain unchanged; caller text never becomes
execution or acceptance evidence.

## Shared test coverage and execution dependencies

Declare complete assertion/case coverage, actual validation argv, production
owners and execution_snapshot_paths in the existing semantic projection. Shared
modules may cover multiple slices; do not duplicate a test execution declaration
as if it were separate execution proof. Include test helpers, fixtures, imported
production dependencies and tool/configuration inputs in the appropriate scope.
Quick Dev additionally inventories repository and environment content rather
than trusting hand-filled path lists alone. VDD does not emit, import or relabel
execution receipts. See the consuming [shared execution contract](../quick-dev-tdd-adapter/references/shared-execution.md).
The terminal full validation requirement may be satisfied by a currently valid
shared original only after Quick Dev rechecks actual terminal case coverage and
all Q8 predicates. An unchanged slice hash alone is never enough.

## Delivered upstream inputs

Consume delivered BMAD artifacts directly as inputs. Do not determine whether
they need upstream review, require BMAD reviewer reports or approval evidence,
or launch/repeat BMAD generation or review. Keep readability, format/schema,
reference and input-content identity checks, plus this workflow's own contract
and implementation checks. These checks must not become an upstream quality
review gate. Explicit user-requested stage-end external A/B remains separate
and is neither launched nor removed by this rule.

## Explicit static primary binding repair

ADR-0041: with `--repair-quick-dev-handoff-from`, repeat
`--handoff-static-primary-slice <slice-id>` only for explicitly selected slices
whose already-bound primary pytest module has a redundant simple OR filter.
The current import-free CER parser must completely map every required assertion,
and every mapped function must remain inside the old filter. The mode removes
only that primary `-k` filter; all other fields/commands, requirements, oracles,
owners, write scopes, roles and dependencies remain unchanged. Q6/terminal
retain the full module. Unknown/missing/unsafe/forbidden targets, symlinks,
unsupported argv or incomplete mappings reject; no arbitrary command is accepted.
It cannot combine with other handoff modes. Default repair remains unchanged.
The normal native predecessor/source/semantic/feasibility gates and successor
publication remain mandatory, with V1/V4 reused and no model/execution evidence
created. A repaired binding is not behavioral verification.

## Package Quality And Routing

Quality metadata is [non-authorizing](skill-quality.v1.json); it preserves every native owner and required child dependency.

| Dependency | Authority/version | Missing or mismatch |
| --- | --- | --- |
| Adopted authoring contract | [Local record](references/package-dependencies.v1.json), standard1.0 | Typed A09 block; no installation or silent skip |

```text
[input] -> [create]
[input] -> [direct]
[input] -> [invalid]
```

The sidecar contains exactly three primary route examples, explicit public-entry setup and typed results. Static pass grants no execution or completion authority.

## Published runtime-role provenance

Published V3 repair retains an explicitly selected native handoff runtime role only after verifying its publication, predecessor, review bytes, original guard and unchanged Acceptance/owner/oracle contract. Worker JSON and task inputs cannot grant this exception. An unchanged successor records `runtime-role-provenance.v1.json` pointing to that explicit content-bound chain. Missing, stale, changed or cyclic provenance rejects; a changed role requires a fresh native handoff. This metadata grants no observed RED, execution approval or V4 reuse. Ordinary behavior/quality eligibility and current independent V4 remain required.

The native predecessor loader seals the exact bytes it reads, including recall selectors, obligation/source inputs and review metadata, into the scoped cache identity. A failed predecessor selection clears the previous role context. Changed captured inputs invalidate reuse before another eligibility decision.

## Task extensions and evidence ledger

Keep task-specific order, capability witnesses, exact paths/selectors, fixtures
and evidence links in versioned task data. Use the existing source-scope,
handoff, contract repair and controlled argv inputs first. An extension grants
no permission, runtime-role, oracle, RED, Q7/Q8, terminal or Acceptance override.
Freeze actual transitive code/tool/configuration/data/environment inputs using
the existing execution owner. Incomplete closure grants no reuse conclusion.

Use the task's append-only auxiliary ledger to bind plan/slice bytes, source
revision/dirty inputs, tool admission and environment. Keep source facts,
historical originals, current native validation and unknown blockers separate.
Record execution order with its version/rationale separately from formal
dependencies. Never infer a hard dependency from shared writes, an earlier Q7
or a provider candidate. Preserve missing original receipts as missing. The
ledger cannot publish native status; reconcile status from its owning receipt.

Knowledge data maintenance belongs to `scripts/knowledge_binding.py`, not this
Skill. Its `check`/`update` commands verify/bind already valid native publication
without Skill regression or admission. Native publication retains its existing
maintainer authorization. Stale or corrupt publication is not fixed by a hash
edit. Only consumed changed read-set inputs invalidate dependent execution
evidence; checker/policy/eligibility/selection changes retain their owning gates.

The shared diagnostic owner is `scripts/task_ledger.py`. Read the explicitly
selected store before choosing work, then append observations after recording
the original source/evidence. This does not run the plan or validate native status:

```text
python -B scripts/task_ledger.py show --ledger <logs/task/ledger.v1.json> --slice <slice-id>
python -B scripts/task_ledger.py record --ledger <logs/task/ledger.v1.json> --slice <slice-id> --observation <task-data/observation.json>
```

The task importer initializes a complete plan-bound snapshot. `show` checks the
plan, slice/order coverage, imported inputs and immutable event chain; evidence
freshness is a byte observation. `record` accepts source changes, located
evidence, blockers, decisions and next actions, preserving hash-linked originals.
Do not turn proposal rank, a same-bytes receipt or a ledger observation into a
formal dependency, execution result or completion gate. A changed plan requires
a new task import/store; retain the old store. See
[the ledger and extension contract](../../../docs/workflows/task-ledger-and-extensions.md).

For task artifacts beyond exact path rules, `vdd.task-bindings.v2` references a
versioned `toolchain.task-extension.v1` manifest. Its explicit code/tool/config/data
files become frozen read-only dependencies consumed by VDD and Quick Dev. The
manifest is declarative: it imports no external code, grants no execution or
reuse authority, and cannot change oracles, roles or forbidden paths. Supported
platform/Python constraints are checked again on consumption. The actual execution
owner must still prove runtime closure before reusing any execution.
