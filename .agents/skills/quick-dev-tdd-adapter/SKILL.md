---
name: quick-dev-tdd-adapter
description: Implement or resume an explicit VDD execution plan through real RED, bounded GREEN, REFACTOR, deterministic slice-ready coverage, and whole-plan terminal validation. Chapter 4/5/6 plans use the current staged runtime pipeline; historical implementation-contract.v1 plans are compatibility inputs only.
---

# Repository Maintenance TDD Adapter

Use this Skill only for an explicit plan file or plan directory routed to `strict_tdd_plan`. It is implementation authority for the TDD lifecycle only; it is not review, acceptance, commit, PR, release, or archive authority.

## Read By Operation

Read only the guide selected by the actual input and operation. On a transition from inspection/recovery to execution, load the execution guide before starting a stage.

| Operation | Required guidance |
| --- | --- |
| Current plan preflight, recommendation or execution | [Execution](references/execution-operation.md); recommendation-only remains side-effect free |
| Existing stage, failed attempt or explicit recovery | [Recovery](references/recovery-operation.md), then execution guidance for the selected next stage |
| Historical v1 input or explicitly adopted Skill-input route | [Compatibility](references/compatibility-operation.md); never use legacy evidence as current completion authority |
| Explicit whole-plan preflight and bounded native progression | [Session](references/session-operation.md), then execution/recovery guides at worker handoff |
| Skill maintenance | Affected guides and their existing contract tests; no live run by default |

## Current And Legacy Plan Routes

| Input | Route | Runtime authority |
| --- | --- | --- |
| `vdd.semantic-plan-bundle.v1` / Chapter 4/5/6 current plan | current | stable `scripts/quick_dev/run.py` -> `tools/stable_runner.py`; predicates in `current_router.py`, execution in `stage_pipeline.py`, Q6 regression in `regression_gate.py`, coverage in `coverage_predicates.py` |
| historical `implementation-contract.v1.json` without the current semantic bundle | compatibility | `tools/legacy_compat.py` may inspect/project/route repair only |
| standalone requirements or missing contract | reject | none |

Current plans must never use `loop_plan_directory.py`, `run_slice_lifecycle.py`, `stage_command.py`, plan-local combined writers, `current_lifecycle.py`, `canonical_lifecycle.py`, or `evidence_pipeline.py` as completion authority.

The current stable entry is:

```text
py -3 scripts/quick_dev/run.py --plan <plan-dir> --slice <slice-id> --profile standard
py -3 scripts/quick_dev/run.py --plan <plan-dir> --slice <slice-id> --recommendation-only
```

The stable CLI defaults to deterministic Q1 preflight. `--recommendation-only` is strict Q0 and must not run tests, create a run, call a model, or write state. Advanced deterministic actions are exposed through `--action execute-stage|implementation-handoff|slice-ready|implementation-complete|recover`; model-backed RED authoring and production implementation remain agent/worker actions outside the evidence writers.

## Evidence Ownership

Skill admission binds this package’s own instructions, built-in references, schemas, assets and runtime helpers (excluding test modules). External runners, requirements, task extensions and Knowledge have separate validation and freshness checks; changes to those components never expire this Skill admission or require its fingerprint publication. A component failure blocks the affected execution with its own diagnostic. Repository workflow links describe external interfaces, not additional Skill-owned bytes. Use [baseline maintenance](../../../docs/workflows/toolchain-skill-baseline.md)
to test a candidate; that authenticated fixture-only route cannot authorize a
formal task or bypass RED, Q4, Q7, Q8 or Acceptance.

| Artifact | Sole current writer |
| --- | --- |
| descriptor/run orchestration/recommendation/recovery | Quick Dev stable runner/current router |
| process receipt/stdout/stderr facts | `process_executor_v2.py` |
| observation/classification | `independent_judge_v2.py` |
| Q6 regression receipt | `regression_gate.py` |
| runtime assertion edge | runtime-edge validator |
| slice-ready | Q7 coverage predicate |
| implementation-complete | Q8 terminal predicate |
| acceptance-passed | external Acceptance Skill |

All current evidence writes are immutable create-if-absent and reference explicit predecessors. Never infer current authority from glob, mtime, filename ordering or "latest success" scans.

## Failure And Stop-Loss

Each independent slice execution stage/command defaults to a total budget of
1800 seconds and 600 seconds without real progress. Different Q2/probe/RED/
GREEN/Q6 regression/terminal units do not share an aggregate round deadline.
Retries of the same content-bound unit share one cumulative allowance; a new
worker does not renew it. The public entry accepts `--unit-timeout-seconds` and
`--idle-timeout-seconds`; explicit shorter frozen descriptor limits remain in
force. See execution guidance for progress, cancellation and recovery.

Current classification must distinguish at least: `semantic-contract-gap`, `expected-red`, `unexpected-green`, `task-implementation-failure`, `test-harness-failure`, `target-binding-failure`, `repo-noise`, `timeout-no-observation`, `repeated-deterministic-failure`, and `artifact-integrity`.

A successful lifecycle stage requires real observed execution and nonzero test/case counts. Current case counts come from structured pytest call events, never from a summary or arbitrary SUT markers. Counts alone do not authorize an assertion edge. Timeout, harness, repo-noise, zero-case, wrong target, unexpected-green and artifact-integrity failures cannot satisfy RED or completion. Deterministic failure fingerprints exclude timestamp/run-duration/output-byte noise; the same fingerprint twice routes `repair-vdd` or `stop`. Rerun is legal only after relevant input changes.

## Implementation Backend Boundary

The implementation worker may change only declared production paths after expected RED. It must not modify selector, fixture, Acceptance, plan contract, historical evidence or terminal predicate to manufacture GREEN. Model/backend text is never evidence authority.

## Boundaries

- Use argv arrays with `shell=false`; reject raw shell commands.
- Keep cwd and all paths repository-contained and POSIX-normalized in contracts.
- Preserve same selector semantics through RED -> GREEN -> REFACTOR and bind GREEN/REFACTOR to the frozen RED predecessor.
- Never let SUT/backend/model text write or authorize evidence.
- Never let governance bytes become runtime truth by default.
- Never use artifact existence or plan status strings as completion proof.
- Never invoke Stock BMAD Quick Dev as authoritative fallback after strict routing.


Before any stage reentry, consult the recovery guide. Matching completed evidence is reused, including failures; stale or partial evidence blocks. Preserve explicit failure history: two matching prior failures block a third attempt. Never scan for a latest run.

Completion remains Q7 exact case/assertion coverage plus Q8 whole-plan terminal proof. Hand the native Q8 result and snapshot inputs to Acceptance; only Acceptance may publish `acceptance-passed`.

## Current Runtime Boundaries

Historical v1 plans are read-only compatibility inputs. The legacy combined receipt/observation fields cannot become current completion authority. The historical replay harness never authorizes current evidence. Read the compatibility guide only when handling those inputs.

Q6 uses `tools/regression_gate.py`. `standard` and `self-hosted` must consume the slice `agent-context.validation_commands`; missing context, an empty required command set, timeout, nonzero exit, or zero-case pytest regression blocks publication before REFACTOR runtime edges/stage result. `fast-ship` may omit extra regressions but never the primary selector truth floor. Read the execution guide before running stages.

## Online caller-session route

For an online temporary workspace without authenticated Codex CLI, use the
explicit [caller-session route](../../../docs/workflows/caller-session-execution.md).
It invokes this Skill's existing native entry and retains its gates and lifecycle
ownership. Local Codex CLI defaults remain unchanged; caller text never becomes
execution or acceptance evidence.


## Explicit first-use entry preparation

For a genuinely absent planned production entry, use the deterministic
`prepare-entry` action before Q2, with the hash-bound first-use input described
in [execution guidance](references/execution-operation.md#first-use-entry-preparation).
It can create only missing Python interfaces returning None, empty JSON
interfaces and zero-byte TOML interfaces (exports=[]; no keys or defaults) inside the exact declared new production boundary. It cannot accept
model-authored function bodies or data. It is not implementation, RED or
completion authority. Existing local and online Q2/Q4 routes remain unchanged;
Q2 still cannot write production, and Q4 still requires observed behavioral RED.

## Content-bound shared execution

For maintenance or reuse diagnostics, read [shared execution](references/shared-execution.md).
Successful compatible Python pytest executions are shared by content across
slices, Q6 and terminal. Uses reference immutable originals with zero new
process attempts. Q7/Q8 reread originals and exact case coverage; Git provenance
alone does not invalidate an otherwise identical execution. Legacy receipts
without the shared input/original bindings are not upgraded or relabeled.

## Delivered upstream inputs

Consume delivered BMAD artifacts directly as inputs. Do not determine whether
they need upstream review, require BMAD reviewer reports or approval evidence,
or launch/repeat BMAD generation or review. Keep readability, format/schema,
reference and input-content identity checks, plus this workflow's own contract
and implementation checks. These checks must not become an upstream quality
review gate. Explicit user-requested stage-end external A/B remains separate
and is neither launched nor removed by this rule.

## Package Quality And Routing

Quality metadata is [non-authorizing](skill-quality.v1.json); it preserves every native owner and required child dependency.

| Dependency | Authority/version | Missing or mismatch |
| --- | --- | --- |
| Adopted authoring contract | [Local record](references/package-dependencies.v1.json), standard1.0 | Typed A09 block; no installation or silent skip |

```text
[input] -> [strict]
[input] -> [upgrade]
[input] -> [invalid]
```

The sidecar contains exactly three primary route examples, explicit public-entry setup and typed results. Static pass grants no execution or completion authority.

## Controlled owned-tool fixtures

The RED entry guard supports one bounded Python CLI fixture form: a direct literal `subprocess.run([sys.executable, <declared owner>, <literal options and str(tmp_path / ...) paths>], cwd=".", shell=False, check=False, capture_output=True, text=True)` call in an ordinary pytest test using its built-in fresh `tmp_path`. Freeze the owner and complete supported local import closure. Custom fixture overrides, dynamic loading, escaping/symbolic paths and unsupported bindings reject. Immediately after the call, `if result.returncode not in {0, 1} or result.stderr: raise RuntimeError(...)` separates harness errors from the CLI contract's behavioral 0/1 results. Only contained fixture filenames/data and direct assertions about the current child output may mention plan/status bytes; reading real completion evidence still rejects. CER markers and a real outer product AssertionError remain necessary for RED. Static binding, a child result or fixture status never grants completion; existing Q6/Q7/Q8 and execution-sharing rules retain authority.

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


The literal owned-tool fixture route may coexist with a frozen, bounded
skip-only `conftest.py` collection hook. Every ancestor configuration must be
an explicit snapshot input and its raw bytes become binding inputs. The
recognizer reads syntax without importing configuration: fixture/plugin hooks,
case replacement, xfail and outcome overrides remain unsupported. Local import
shadowing is rejected. A skipped case still cannot supply native successful
execution, outer RED or product acceptance. This does not broaden other
fixture routes or authorize external plugins/environment reuse.
