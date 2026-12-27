# Task ledger and explicit extensions

The shared ledger owner reads task data and maintains observations. It neither
executes a plan nor publishes native completion. The VDD and Quick Dev Skills
use the same `scripts/task_ledger.py` commands with an explicit task store; they
contain no task directory names, slice tables, scheduling algorithm or evidence
shortcuts. Task importers, proposal order and demand-specific corrections live
under `scripts/task_extensions/` and `task-data/` outside the core inventory.

## Initialize and read

An authorized task importer can call `task_ledger.initialize(root, directory,
plan, rows, inputs)` after writing its immutable import inputs, or serialize
that same index schema as task data after validating its own import. The
shared `show`/`record` reader still validates the plan, rows, references and
authority fields before use. This data producer is not an execution/result
writer. The directory must be a fresh `logs/` store. Plan and JSONL row identities are exact. Rows
cover every plan slice once, including the exact slice hash, an explicit
proposal rank, source version and rationale. Initialization imports rank; it
does not calculate dependencies, reorder work or formalize a proposal.

The task importer must preserve formal edges from the selected plan, all
historical originals, and missing-source gaps. The ledger index binds the raw
plan, raw rows and import metadata. Changed plan or imported bytes invalidate
that store's current view; create a new import, retain the old store and use
the task's existing formal revision workflow for any plan change.

```text
python -B scripts/task_ledger.py show --ledger logs/<task>/ledger.v1.json
python -B scripts/task_ledger.py show --ledger logs/<task>/ledger.v1.json --slice <slice-id>
```

The result contains imported rows, observations and per-artifact byte freshness.
`same-bytes` proves identity only. Native validity remains
`not-established-by-ledger`. Read original Q7/Q8/terminal/Acceptance receipts
with their native consumer and scope/environment checks before relying on them.
An earlier Q7, shared file or provider candidate does not create a dependency.

## Preview shared inputs before running slices

Use `scripts/slice_impact.py` with the explicit semantic bundle before editing
a shared fixture or starting a batch of Q6 or terminal checks (ADR-0041).
Repeat `--path` for all planned files, including both names of a move.
Alternatively, compare two committed trees. A commit diff excludes uncommitted
work and untracked files. Use exact repository-relative paths with their
declared spelling.

```text
python -B scripts/slice_impact.py --plan execution-plans/<plan>/semantic-plan-bundle.v1.json --path tests/support.py --path src/service.py
python -B scripts/slice_impact.py --plan execution-plans/<plan>/semantic-plan-bundle.v1.json --diff <base-commit> <candidate-commit>
```

- Inspect `matches` to see which slices list the same file as a production
  owner, allowed write, snapshot input or planned new file. Coordinate changes
  to shared files before collecting affected evidence where the plan permits.
  Preserve each slice's required TDD order. A declared path does not prove a write.
- `direct_slices` collects exact matches once. `downstream_review_only` follows
  VDD obligation edges transitively and excludes direct matches. Shared files
  create no edges. Neither list orders work or mandates a rerun.
- Check `unmatched_paths` separately. The preview cannot see undeclared reads,
  runtime-only targets or environment changes. Even an empty report conveys
  no freshness, reuse, execution or completion authority. Quick Dev must still
  check the original evidence, exact execution inputs and applicable gates.

## Maintain observations

Prepare a repository-relative JSON input with exactly `kind`, `summary` and
`evidence`. Kinds are `source-change`, `evidence-located`, `blocker`, `decision`
and `next-action`. Evidence rows contain exactly `path`, `sha256`, `provenance`
and `applicability`. Provenance is `source`, `historical-original`,
`native-original` or `missing-original`. Digests use `sha256:<64 lowercase hex>`.
Only `missing-original` has a null digest and must name an absent contained
file at record time. References cannot escape the repository or name secret
roots. External originals must be preserved in the task evidence area first;
do not substitute a summary for their original bytes.

```json
{"kind":"blocker","summary":"Cloud original not yet available.","evidence":[{"path":"logs/task/originals/cloud.json","sha256":null,"provenance":"missing-original","applicability":"Current environment evidence remains unestablished."}]}
```

```text
python -B scripts/task_ledger.py record --ledger logs/<task>/ledger.v1.json --slice <slice-id> --observation task-data/<task>/observation.json
```

Recording rechecks exact current evidence and slice identity, writes an
immutable event with environment and previous-event reference, and advances
only the ledger's observation pointer. Original events are retained. An
interruption before pointer advancement leaves an unreferenced event, never a
partial native status or completed run. Do not rewrite it; use a fresh store
if repair is needed. A later evidence change is reported as `changed`; a newly
located formerly missing file is `present-unbound` until a separate observation
binds its bytes. Neither condition upgrades earlier claims.

## Explicit extension manifests

The bounded `vdd.task-bindings.v1` path-rule input remains supported. For task
code/tool/config/data inputs use `vdd.task-bindings.v2`, with the same fields
and one additional `extension: {path, sha256}` reference. The referenced file
has exactly these fields:

```json
{"schema":"toolchain.task-extension.v1","version":"task-v1","authorizes":[],"runtime_reuse_authority":false,"environment":{},"inputs":[{"path":"scripts/task_extensions/task/helper.py","sha256":"sha256:<actual digest>","kind":"code"}]}
```

Kinds are `code`, `tool`, `config` and `data`. Environment may declare only
`platform` (`sys.platform`), `python_version` and `python_implementation`.
Declared values are checked on load, active use and published Quick Dev
consumption. Unknown environment dimensions reject; bind additional supported
execution inputs through the existing execution owner. No environment secrets
are read by the manifest interface.

VDD freezes the manifest and declared files in the published task binding,
worker/cache identity and every affected execution snapshot. They are read-only
inputs and may not overlap writes or forbidden paths. Quick Dev rechecks their
bytes and declared environment before use. No manifest is imported as Python,
and no hook, permission, role, command or oracle override is supported.

This declaration is not proof of complete transitive runtime closure. Native
execution owners still bind actual imports, binaries, configuration, data and
environment before allowing reuse. Unsupported or unproved closure grants no
reuse. Changing only task data or task helper bytes invalidates the affected
task evidence by actual consumption; it does not itself require a core Skill
release. General checker or orchestration defects retain core maintenance.

Knowledge freshness/binding maintenance remains independently owned by
`scripts/knowledge_binding.py check|update` after authorized native publication.
It verifies native layers, source identity, evaluation, policy and publication
request. It does not publish Knowledge or invoke Skill regression/admission.
Content snapshot/catalog identity changes are data; policy, eligibility or
source-selection changes retain owning review. A task extension or ledger
cannot repair Knowledge corruption by replacing a digest.

Current user holds on regressions or new fingerprints apply to every path.
Writing code, test sources, task manifests or observations supplies no runtime
proof and does not release those holds.

## Select task data through explicit paths

Read the selected task's own operating document or contract for its current
ledger, artifact manifest, bindings and analysis outputs. Pass those paths
explicitly through `--ledger`, `--task-bindings` and the task importer's inputs.
Concrete task versions, active pointers and historical locations belong in
task-owned documents/data outside the shared Skill inventory. Updating such
pointers must not require editing this shared interface document. Preserve old
imports, observations and native originals when selecting a new task version.

## Knowledge binding diagnostics

Independent Knowledge `check` additionally reports `binding_bytes` when native
verification cannot establish freshness: `same-bytes`, `changed`, `unbound` or
`unknown`. Such a result remains `blocked` with `native_publication: unverified`.
Corrupt prior pointer/record bytes stay an integrity error. `update` still uses
full native verification and cannot act on byte diagnostics alone.


## Stable task interfaces and independent Skill identity (2026-11-10)

Requirements paths, slice identifiers and task-specific choices remain explicit
task inputs. VDD task bindings v1/v2 project only frozen source-backed paths;
extensions grant no execution, reuse, safety, evidence or completion authority.
The existing native authorizes-empty, forbidden-path, immutable-input and bundle
snapshot checks remain mandatory. Python task inputs also undergo static local
import-closure checks, including transitive imports and package initializers,
without importing task code. Dynamic reads/resources must still be declared and
frozen explicitly; this check does not claim a runtime dependency auditor.

Quick Dev resolves `<candidate-run-id>` only when a selected registered command
requests it, from the slice's declared implementation-candidate dependencies.
Plan-local validator sibling imports are selected from the actual tools directory.
No task name or slice number is built into those decisions.

An optional slice `terminal_lineage` list adds explicit predecessor-evidence
preconditions. It must name distinct actual declared dependencies. Exact old
contract hashes can use the small non-authorizing task-data registry at
`scripts/task_extensions/terminal-lineage-compatibility.v1.json`; the selected
registry hash is recorded and its path added to execution snapshots. It cannot
change RED/GREEN/REFACTOR, terminal predicates, evidence validation or completion.
Formal contract revisions still use the normal plan workflow; the compatibility
data does not rewrite or approve a plan.

Changing task bindings, extension data, lineage configuration or Knowledge does
not change either owned Skill fingerprint. A stale task closure or unsafe path
fails at the task boundary while unchanged Skill admission stays valid.
