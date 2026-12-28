# BMAD 7.3.0 for Ji Mu Yun

The supported planning path uses one user-scoped BMAD installation and
a separate runtime in every active checkout. ADR-0041, ADR-0048 and ADR-0062
govern the delivery, knowledge and adapter boundaries. Use a separate
historical checkout for explicit [6.12.4 replay](bmad-native-wrappers.md).
Keep the old selection records, package hashes and native receipts there.

## Start a worktree

On Windows, some archived acceptance paths exceed the default Git path
limit. Use a short checkout root and enable long paths in the new clone
before checkout. Keep source bytes unchanged for the handoff check.

```powershell
git clone -c core.longpaths=true -c core.autocrlf=false $repository $destination
```

On the Aliyun device open a new Codex session in the actual worktree.
The Administrator account owns the pinned Core Tools, Method and Toolsmith
modules under `$HOME/.agents/skills`. Toolsmith supplies `bmad-eval` and
`bmad-toolsmith`. The project keeps its own custom skills. The device entry
point also works on a compatible checkout predating the repository CLI.

```powershell
$bridge = Join-Path $HOME '.local/share/jimuyun/bmad7/bmad7.py'
py -3 -B $bridge init
py -3 -B $bridge doctor
```

Use the checkout root as the working directory. In a checkout containing
this change, `py -3 -B -m scripts.toolchain.bmad7` accepts the same arguments.
The official main worktree family and the migration clone have scoped Git
post-checkout hooks. A new linked worktree gets its runtime on initial
checkout. Hooks are machine-local and do not propagate by cloning. Run
`init` at the first planning session in a separate clone. The user-level
Codex guidance also calls for this. A fresh shell picks up the uv path.
In an older shell use `py -3 -m uv` in place of the uv executable.

The read-only `doctor` requires one release, three matching module
manifests, matching file digests and the native project runtime. A local
module that hides the user installation, a conflicting lock, altered script
or existing conflicting override stops initialization. Resolve the difference
in an isolated checkout. Never repair an immutable projection in place.
Initialization runs the vendor setup in staging, then adds only missing
files. The project name is jimuyun, the repository topology is monorepo
and the output folder is `{project-root}/_bmad-output`. Visual guidance
remains empty pending a later decision about local-01. Keep each checkout's
configuration, custom overrides, render cache, output and logs separate.

## Choose the work owner

1. Ask John (`bmad-agent-pm`) for the initiative PRD using the `prd` template.
   Resolve measurable outcomes, scope, shared terms and capability IDs.
2. Ask Sofia (`bmad-agent-po`) for **SPEC**. Select an initiative with explicit
   sources and companions. Stop after reconciling the contract. The native
   document is `_bmad-output/initiative-<slug>/initiative-<slug>.md`.
   Do not request TICKETS or publish work on a tracker. Repository actions
   such as commits, publication and active-initiative changes have their own
   effects. Keep them within the user's authorized scope.
3. Ask Winston (`bmad-agent-architect`) for an architecture spine. The
   `arch-spine` template runs through `bmad-facilitate`. Check the resulting
   contract index, constraints, unresolved questions, ownership and coverage
   of every capability. Retain the required independent review outcomes and
   revalidation after material changes. See the
   [reviewer lifecycle](../../.agents/skills/jimuyun-architecture/references/reviewer-lifecycle.md).
4. For an authorized VDD plan, use the preparation and check commands below.
   VDD owns decomposition and dependency order. Quick Dev TDD owns execution.
   Formal Acceptance remains separate. No standalone epic or story files,
   ticket index, placeholder SPEC.md or v6 selection are created by this adapter.

Use this route when the initiative, accepted companions and architecture
cover the actual requirements and testable acceptance conditions. Reconcile
gaps, unadopted runs, open questions, dependencies and unresolved design
decisions before planning. A capability map inside a PRD is fine. A populated
ticket hierarchy needs its own scope reconciliation. Single-epic inputs,
programs and remote trackers are outside this adapter's contract.

## Bind the actual planning context

Use the real task and current files. The following is a synthetic command
shape for a knowledge contract inspection. Replace the task, query and
inputs for each requested operation. Stages are `prd`, `spec` and
`architecture`. Repeat `--input` for every selected input.

```powershell
py -3 -B $bridge route --stage spec --operation create --task DEMO-01 --input knowledge/contracts/knowledge-locator-request.v1.schema.json --query "BMAD planning knowledge consumer requirements"
```

The route uses the checkout's existing knowledge adapter with consumer
`bmad-planning`. Its output is a context record for the named skill.
Pass the result and direct source references into the native operation.
The agent must check the returned read set and original hashes before
adoption. Reuse the same query within that operation. Each agent's native
override also supplies the direct consumer procedure for standalone use.
A blocked query or integrity failure stops the operation. When
`stale_verified` is reported, inspect current facts before use and keep
the degraded status. Record the consumer, source identity, accepted and
rejected facts, reason and actual use in the native record. Missing inputs
or inaccessible facts stay unresolved. Never publish knowledge implicitly.

## Prepare a bound input

The following paths are illustrative. Use the actual selected files and task.
An initiative carries YAML frontmatter with `type: initiative`, `sources`
including the PRD, and `companions` for every adopted side document.
The body uses a single `## Capabilities` or `## Capabilities Matrix` section
with the native ID-first Markdown table. Retain original IDs and their text.

```markdown
| ID | Capability / Workstream | Owning Children | OKRs Moved |
| --- | --- | --- | --- |
| CAP-2 | Show committed capacity to an authorized caller | | OKR-1 |
| E01 | Reject an unknown measurement | | OKR-1 |
```

Example caller selection in `docs/requirements/demo-01/bmad7.json`

```json
{
  "task": "DEMO-01",
  "initiative": "_bmad-output/initiative-demo-01/initiative-demo-01.md",
  "prd": "_bmad-output/prd-demo-01/prd.md",
  "architecture": "_bmad-output/initiative-demo-01/arch-spine-demo-01/ARCHITECTURE-SPINE.md",
  "sources": [],
  "normative": [],
  "adopted": []
}
```

Use repository-relative paths with forward slashes. The request's `sources`
are extra provenance beyond the PRD. Together they match the initiative's
sources. The `normative` and `adopted` selections account for its companions.
An architecture delivered later can be selected independently or appear
once in the native sources or companions. Keep each file in one request role.
The PRD and extra provenance contribute to the digest. Requirements must
be reconciled into SPEC or explicitly declared companion content. Private
memlogs stay outside the inputs.

```powershell
py -3 -B $bridge doctor
py -3 -B $bridge prepare --request docs/requirements/demo-01/bmad7.json --out docs/requirements/demo-01/bmad7/r01
py -3 -B $bridge check --request docs/requirements/demo-01/bmad7.json --out docs/requirements/demo-01/bmad7/r01
```

Run from the selected checkout root. Review each result before proceeding. The
adapter checks module files, shared runtime, PO status and VDD's actual
source parser. It maps CAP-N to FR-N, carries other supported IDs under SM-,
and retains initiative context, architecture and selected companions.
The VDD reader interprets a bare E01 table row as a behavior test. Block
quoting that table preserves its row and keeps the other requirements visible.
Ambiguous anchors fail before writing. `bindings.json` captures source roles,
original file digests, release lock, adapter identity, request and source index.
Use a new revision after any change. `check` recomputes both output files and
must succeed on the selected working copy immediately before consumption.

Select the resulting `vdd-input.md` as `--requirements` for the existing
`scripts/vdd/compile_plan.py` route only when explicitly asked to plan.
For Phase, the authorized `--source-scope` must bind those exact bytes,
the Accepted ADR and its matching task section, the existing user authorization
and exact paths. Include the ADR path and the exact section in the reviewed
source material. Keep task bindings, independent V4, knowledge integrity,
review gates and evidence requirements intact. The adapter does not create
the scope, a task binding or a review decision. Existing VDD commands do not
automatically re-check the BMAD originals. Repeat `check` after relocation or
before reuse. A successful source preflight grants no execution rights.
This is the Markdown handoff path. The legacy canonical SPEC
publisher and its source-freeze records stay on their original replay path.

## Keep independent review evidence

Run the commands below with the same request after the architecture is
frozen. `review-plan` returns the exact source binding, policy and rubric
digests, plus the resolved reviewer set. Use Thorough depth. Before actual
dispatch, read the repository's reviewer lifecycle. Run the native rubric,
fresh reader, technology currency and cross-unit compatibility lenses,
all configured reviewers and any additional required domain specialists.
Record each real lifecycle result separately. No edits during review.
Run the complete set again after material changes.

```powershell
py -3 -B $bridge review-plan --request docs/requirements/demo-01/bmad7.json
py -3 -B $bridge review-check --request docs/requirements/demo-01/bmad7.json --reviews logs/demo-01/review-index.json
```

The UTF-8 index contains `plan`, the unchanged JSON from the first command,
and `reviews`, a map keyed by the required lens IDs. For each lens retain
the real unique `agent`, terminal `status` of `completed`, `revision` equal
to the architecture SHA-256, a repository-relative `path` under logs, and
the evidence file's `sha256`. Retain additional specialist evidence with
the run. Verify actual dispatch, reviewer independence, findings and their
resolution against the originals. The consistency check alone cannot
authenticate a reviewer or approve a design. A successful Markdown preflight
also conveys no review or implementation authority.

## Rebuild the user installation on a clean device

Use Python 3.12 with PyYAML 6.0.x, uv and the Codex system skill installer.
The immutable [7.3.0 release](https://github.com/bmad-code-org/BMAD-METHOD/releases/tag/v7.3.0)
is pinned in [the repository lock](../../scripts/toolchain/bmad7.lock.json).
Keep the three bundles at the same scope. Do not overwrite existing user
packages or use a floating update command. For a clean user account with
the repository CLI present, install the pinned folders once.

```powershell
$pin = Get-Content -LiteralPath scripts/toolchain/bmad7.lock.json -Raw | ConvertFrom-Json
$paths = foreach ($module in $pin.modules.PSObject.Properties) {
    foreach ($folder in $module.Value.folders) { "skills/$($module.Name)/$folder" }
}
$helper = Join-Path $HOME '.codex/skills/.system/skill-installer/scripts/install-skill-from-github.py'
$root = Join-Path $HOME '.agents/skills'
py -3 -B $helper --repo bmad-code-org/BMAD-METHOD --ref $pin.commit --method download --dest $root --path $paths
if ($LASTEXITCODE) { throw 'Module installation failed' }
py -3 -B -m scripts.toolchain.bmad7 init
if ($LASTEXITCODE) { throw 'Workspace initialization failed' }
py -3 -B -m scripts.toolchain.bmad7 doctor
py -3 -B -m unittest -v scripts.toolchain.tests.test_bmad7
```

For worktrees without the new CLI use the already verified device copy of
`bmad7.py`, `bmad7_runtime.py` and `bmad7.lock.json` together. Always verify
that the worktree reports global scope and the expected release. Machine
hooks invoke the isolated user runtime, never checkout-supplied Python.
Keep install diagnostics separate from product evidence. Live BMAD Eval
needs a selected execution harness, permitted cases, isolation and budget.
Toolsmith diagnostics and statistical self-tests alone supply no quality
score. No skill installation or planning action grants formal admission.
