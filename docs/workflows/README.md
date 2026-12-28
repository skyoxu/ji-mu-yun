# Workflows Documentation Index

This file indexes the current `docs/workflows/` root documents and records how translation files and subdirectories are handled.

## Scope Rules

- The primary document table includes only root-level `docs/workflows/*.md` primary documents.
- Translation and Chinese-specific files (`.cn.md`, `.zh-CN.md`, `-zh.md`) are listed in a separate table.
- Machine-readable config, command whitelist files, and temporary check artifacts are listed as support files.
- `examples/` and `templates/` are summarized by directory responsibility instead of expanded file by file.
- `README.md` is not included in the primary document table.

## Classification Rules

- The unfinished-work column only records explicit planning, evolution, or ongoing governance content.
- Created and modified timestamps come from the current Windows filesystem metadata.
- Rule, SOP, index, reference, and template documents are marked as having no explicit unfinished work unless they state follow-up work.
- Translation files without a matching English primary document are treated as independent Chinese-specific documents.

## Primary Root Documents

| File | Created | Modified | Main Content | Unfinished Work |
| --- | --- | --- | --- | --- |
| [BMAD 7 planning and VDD](bmad7-vdd.md) | `2026-12-27` | `2026-12-27` | User-scoped 7.3.0, worktree checks, PRD, PO SPEC, architecture review and bound VDD inputs. | Business planning and formal tool admission are separate. |
| [BMAD device configuration](bmad-device-configuration.md) | `2026-10-27` | `2026-12-27` | Active workspace configuration and read-only knowledge access. | Preserve publication identity. |
| [Historical BMAD wrappers](bmad-native-wrappers.md) | `2026-10-22` | `2026-12-27` | Isolated 6.12.4 SPEC and architecture replay. | Never overlay the active 7.3.0 installation. |
| `acceptance-check-and-llm-review.md` | `2025-12-20 18:03:39` | `2026-02-22 16:29:51` | Acceptance gate and optional LLM review responsibilities, usage, and stop-loss boundaries. | No explicit unfinished work. |
| `acceptance-semantics-methodology.md` | `2026-01-07 12:12:59` | `2026-02-22 16:29:51` | Acceptance semantics governance: obligations, refs, anchors, evidence chains, and weak-clause rules. | No explicit unfinished work. |
| `build_taskmaster_tasks.md` | `2025-12-20 01:00:55` | `2025-12-20 19:24:44` | Taskmaster task construction, dependency closure, and tag handling. | No explicit unfinished work. |
| `business-repo-upgrade-guide.md` | `2026-03-22 21:37:48` | `2026-05-01 13:53:30` | Business-repo migration guide for recovery, gates, workflow scripts, docs, dependencies, and Chapter 7 profile migration. | Ongoing maintenance required. |
| `chapter-6-t56-optimization-guide.md` | `2026-03-31 22:43:27` | `2026-04-13 00:38:16` | Chapter 6 T56 optimization notes, real log signals, upgrade method, and execution posture. | No explicit unfinished work. |
| `chapter7-profile-guide.md` | `2026-04-30 14:30:26` | `2026-04-30 21:19:28` | Chapter 7 profile load order, field semantics, seed templates, minimal overrides, and validation commands. | Ongoing maintenance required. |
| `cloud-platform-evolution-plan.md` | `2026-04-15 13:40:38` | `2026-04-25 14:47:28` | Roadmap from local harness to cloud control plane, cloud workspace, and Windows execution plane. | Ongoing maintenance required. |
| `cloud-user-telemetry-and-feedback-plan.md` | `2026-04-20 20:53:50` | `2026-04-20 21:50:04` | Future cloud telemetry plan for workflow optimization, replay, stop-loss, and product evolution. | Ongoing maintenance required. |
| `contracts-catalog-guide.md` | `2026-01-14 00:43:59` | `2026-01-14 16:27:43` | Contracts catalog generation, artifact rules, and version-control policy. | No explicit unfinished work. |
| `contracts-template-v1.md` | `2026-02-28 12:07:36` | `2026-02-28 16:29:04` | Contract authoring template, hard rules, workflow, and minimal validation commands. | No explicit unfinished work. |
| `doc-stack-convergence-guide.md` | `2025-12-17 11:58:50` | `2025-12-17 11:58:50` | Documentation convergence workflow for mojibake scans, old terminology, and base/migration consistency. | No explicit unfinished work. |
| `gate-bundle.md` | `2026-03-08 20:35:19` | `2026-05-01 13:53:30` | Gate bundle purpose, command entrypoints, gate groups, CI integration, and Chapter 7 gate coverage. | Ongoing maintenance required. |
| `GM-NG-T2-playable-guide.md` | `2025-12-07 16:47:04` | `2026-01-14 16:27:43` | Guide for driving the first T2 playable slice from GM/NG tasks and PRD/Overlay sources. | No explicit unfinished work. |
| `harness-boundary-matrix.md` | `2026-03-22 21:37:48` | `2026-03-22 21:37:48` | Boundary matrix for stable harness capabilities and business-repo customization zones. | Ongoing maintenance required. |
| `hermes-openai-api-and-orchestration-optimization-plan.md` | `2026-04-13 00:38:17` | `2026-04-13 00:38:17` | Hermes/OpenAI API migration ideas and Chapter 5/6 orchestration optimization plan. | Ongoing maintenance required. |
| `local-hard-checks.md` | `2026-03-22 21:37:48` | `2026-04-13 00:38:17` | Repository-level local hard-check entrypoints, use cases, commands, and result reading. | No explicit unfinished work. |
| `openspec-vs-current-stack.md` | `2026-04-25 22:32:41` | `2026-04-25 22:36:10` | Comparison between OpenSpec and the current stack, with reusable ideas and non-goals. | Ongoing maintenance required. |
| `overlay-generation-quickstart.md` | `2026-03-22 21:37:48` | `2026-03-22 21:37:48` | Quickstart for overlay generation commands and the minimal workflow. | No explicit unfinished work. |
| `overlay-generation-sop.md` | `2026-03-22 21:37:48` | `2026-03-22 21:37:48` | Overlay generation SOP: entry selection, required inputs, page profile, and stop-loss rules. | No explicit unfinished work. |
| `overlays-authoring-guide.md` | `2026-01-13 22:20:06` | `2026-03-22 21:37:48` | Overlay directory structure, front matter, chapter 08 writing boundaries, and maintenance constraints. | No explicit unfinished work. |
| `phase-b-agf-godogen-absorption.md` | `2026-06-24` | `2026-06-24` | Phase B absorption plan for AGF/godogen patterns: readiness catalog, prototype route contracts, route ledger, asset readback, sidecar SSoTs, evidence bundles, asset manifests, redaction validator fixtures, Godot C# diagnostics, and toolchain probes. | Draft; requires schemas, validators, route-ledger implementation, type-kit contract sidecars, redacted readback, and implementation backlog. |
| `phase-b-agf-godogen-implementation-backlog.md` | `2026-06-24` | `2026-06-24` | Implementation backlog for Phase B AGF/godogen absorption, with P0/P1/P2 task slices, outputs, and acceptance standards. | Draft; execute after absorption plan approval. |
| `phase-a-gdd-to-module-source-coverage-map.md` | `2026-07-10` | `2026-07-10` | Durable workflow standard for compact original-source coverage ranges, original-split audit parity, JSON fixture source coverage, and split-added requirement boundary. | Living standard; implemented by `PhaseA.Platform/Workflow/GddToModuleSourceCoverageMap.cs`. |
| `phase-a-gdd-to-module-original-split-audit.md` | `2026-07-10` | `2026-07-10` | Durable workflow standard for original monolithic source coverage, split output inventory, source-history boundary, and no-gap/no-overlap audit validation. | Living standard; implemented by `PhaseA.Platform/Workflow/GddToModuleOriginalSplitAudit.cs`. |
| `phase-a-gdd-to-module-split-added-requirements.md` | `2026-07-10` | `2026-07-10` | Durable workflow standard for split-added hardening requirement ledger coverage, owner-doc refs, phase evidence, and deferral semantics. | Living standard; implemented by `PhaseA.Platform/Workflow/GddToModuleSplitAddedRequirements.cs`. |
| `phase-a-gdd-to-module-global-review-standard.md` | `2026-07-10` | `2026-07-10` | Durable workflow standard for global review authority, review modes, mechanical checks, prior-finding ledger validation, and review output requirements. | Living standard; implemented by `PhaseA.Platform/Workflow/GddToModuleGlobalReviewStandard.cs`. |
| `phase-a-gdd-to-module-first-slice.md` | `2026-07-10` | `2026-07-10` | Durable workflow standard for the GDD-to-module recommended first implementation slice, Phase 0A/0B ordering, full-target capability schedule, source-history gate, and closure ledger schema. | Living standard; implemented by `PhaseA.Platform/Workflow/GddToModuleFirstSlice.cs`. |
| `phase-c-platform-hardening-and-agent-asset-governance.md` | `2026-06-24` | `2026-06-24` | Phase C plan combining deferred Phase A/B platform hardening with selective ECC-style agent asset governance. | Draft; requires implementation backlog and architecture decision follow-up. |
| `phase-c-platform-hardening-and-agent-asset-governance-backlog.md` | `2026-06-24` | `2026-06-24` | Coarse Phase C implementation backlog for production hardening, Windows runner/ACL isolation, account lifecycle closure, agent asset governance, and external action inventory. | Draft skeleton; expand after Phase B backlog execution or freeze. |
| `project-health-dashboard.md` | `2026-03-24 23:17:15` | `2026-04-13 00:38:17` | Project health dashboard commands, outputs, page location, and recommended usage. | Ongoing maintenance required. |
| `prototype-lane-playbook.md` | `2026-04-13 00:38:17` | `2026-04-20 14:00:33` | End-to-end prototype lane playbook from prototype record to red/green/refactor closure. | No explicit unfinished work. |
| `prototype-lane.md` | `2026-03-24 14:08:37` | `2026-04-20 14:00:33` | Prototype lane positioning, differences from EA/formal delivery, relaxed rules, and required artifacts. | Ongoing maintenance required. |
| `prototype-tdd.md` | `2026-04-13 00:38:17` | `2026-04-21 14:14:00` | Prototype TDD entrypoints, stage differences, parameters, and boundary with formal Chapter 6 TDD. | No explicit unfinished work. |
| `run-protocol.md` | `2026-03-22 21:37:48` | `2026-04-13 00:38:17` | Harness run protocol, artifact layout, sidecar contract, recovery consumption order, and consumer duties. | Ongoing maintenance required. |
| `script-entrypoints-index.md` | `2026-03-25 01:58:41` | `2026-04-30 21:32:44` | Index of workflow-facing scripts, parameters, prerequisites, behavior, and excluded one-off utilities. | Ongoing maintenance required. |
| `serena-mcp-command-reference.md` | `2025-12-07 16:47:04` | `2026-01-14 16:27:43` | Serena MCP command reference and context-gathering patterns. | No explicit unfinished work. |
| `stable-public-entrypoints.md` | `2026-03-25 10:59:04` | `2026-04-30 21:32:44` | Stable public workflow entrypoints, usage scenarios, and selection rules. | Ongoing maintenance required. |
| `superclaude-command-reference.md` | `2025-12-07 16:47:04` | `2025-12-17 11:58:50` | SuperClaude command reference, common calls, and task-analysis patterns. | No explicit unfinished work. |
| `superpowers-vs-chapter6-router.md` | `2026-04-25 23:19:25` | `2026-04-25 23:23:49` | Comparison between Superpowers and this repo Chapter 6 router, with useful ideas and non-goals. | Ongoing maintenance required. |
| `task-master-superclaude-integration.md` | `2025-12-07 16:47:04` | `2026-01-14 16:27:43` | Task Master and SuperClaude collaboration model, responsibility split, and task lifecycle. | No explicit unfinished work. |
| `task-semantics-gates-evolution.md` | `2025-12-25 15:28:42` | `2026-02-22 16:29:51` | Task semantics gates, test evidence chain, script index, and current governance posture. | Ongoing maintenance required. |
| `template-bootstrap-checklist.md` | `2026-03-22 21:37:48` | `2026-04-13 00:38:17` | Checklist for turning the template repo into a new project: identity, profiles, security, and task sources. | No explicit unfinished work. |
| `template-upgrade-protocol.md` | `2026-03-24 14:08:37` | `2026-05-01 13:53:30` | Business-repo template upgrade protocol, including Chapter 7 profile bundle migration rules. | Ongoing maintenance required. |
| `workflow-rule-feedback-protocol.md` | `2026-04-19 18:13:55` | `2026-04-19 18:39:15` | Protocol for business-repo workflow feedback, promotion rules, and required evidence. | Ongoing maintenance required. |

## Support Files

| File | Created | Modified | Purpose | Included In Primary Table |
| --- | --- | --- | --- | --- |
| `_tmp_utf8_test.txt` | `2026-04-28 17:56:30` | `2026-04-28 17:56:30` | Temporary UTF-8 test artifact. | No. Temporary file; keep untracked or remove. |
| `native-test-windows-py312.txt` | `2026-12-27` | `2026-12-27` | Hashed dependencies for [three local regression suites](#run-the-three-native-regression-suites-during-development) on Windows x64. | No |
| `chapter7-profile.json` | `2026-04-30 14:06:44` | `2026-04-30 14:40:02` | Repo-local Chapter 7 UI wiring profile override consumed by scripts. | No. Machine-readable configuration. |
| `unified-pipeline-command-whitelist.txt` | `2026-03-08 20:35:19` | `2026-04-13 00:38:17` | Unified pipeline command whitelist format reference for CI or pre-run checks. | No. Non-Markdown support file. |

## Translation And Chinese Files

| File | Primary Document | Created | Modified | Type | Maintenance Rule |
| --- | --- | --- | --- | --- | --- |
| `cloud-platform-evolution-plan.cn.md` | `cloud-platform-evolution-plan.md` | `2026-04-28 16:57:48` | `2026-04-28 17:04:51` | Chinese translation | Sync after substantive primary-document updates. |
| `cloud-user-telemetry-and-feedback-plan.cn.md` | `cloud-user-telemetry-and-feedback-plan.md` | `2026-04-28 17:23:27` | `2026-04-28 17:23:27` | Chinese translation | Sync after substantive primary-document updates. |
| `phase-a-iteration-plan-mode.cn.md` | No matching English primary document | `2026-05-17 00:00:00` | `2026-05-17 00:00:00` | Chinese-specific document | Maintain as an independent Chinese-specific document until a matching primary document exists. |
| `prototype-7day-playable-godot-zh.md` | No matching English primary document | `2026-04-15 14:31:27` | `2026-04-21 18:47:54` | Chinese-specific document | Maintain as an independent Chinese-specific document until a matching primary document exists. |
| `prototype-workflow-zh.md` | No matching English primary document | `2026-04-15 13:48:15` | `2026-05-01 13:52:55` | Chinese-specific document | Maintain as an independent Chinese-specific document until a matching primary document exists. |

## Subdirectory Decision

| Subdirectory | Current Content | Expanded In This Index | Maintenance Rule |
| --- | --- | --- | --- |
| `examples/` | Example JSON/HTML/MD outputs, 35 files total, 4 Markdown files. | No. Maintain by directory responsibility. | Update `examples/README.md` and affected examples when output schemas, fields, or recovery reading rules change. |
| `templates/` | Workflow, contract, and Chapter 7 profile templates, 6 files total, 4 Markdown files. | No. Maintain by template family. | Sync templates and referencing docs when contract templates, workflow feedback templates, or Chapter 7 profile fields change. |

## Suggested Reading Order

1. `stable-public-entrypoints.md`
2. `script-entrypoints-index.md`
3. `run-protocol.md`
4. `local-hard-checks.md`
5. `project-health-dashboard.md`
6. `chapter7-profile-guide.md` when working on Chapter 7 UI wiring or profile overrides
7. `prototype-lane.md` / `prototype-tdd.md` / `prototype-lane-playbook.md`
8. `template-upgrade-protocol.md` / `business-repo-upgrade-guide.md`
9. `cloud-platform-evolution-plan.md` / `cloud-user-telemetry-and-feedback-plan.md` / `hermes-openai-api-and-orchestration-optimization-plan.md` when planning platform evolution

## Run the three native regression suites during development

For local feedback on Windows x64, use a dedicated CPython 3.12.10 environment
for `test_skill_baseline_physical_native.py`, `test_i07_native_bridge.py` and
`test_skill_baseline.py` under `scripts/tests/` (ADR-0041). Clear any
`PYTEST_ADDOPTS` first. The nested fixture commands fingerprint
every installed distribution. Keeping unrelated host packages out of the test
environment reduces that work without caching file contents. The lock includes
the AnyIO pytest plugin and transitive dependencies.

From the repository root in PowerShell, create a new environment once. The
Python 3.12 installation needs pip with `--python` support. Keep the printed
path as `$testPython` for later sessions. Create a new environment when the
lock or Python build changes.

```powershell
$testRoot = Join-Path $env:LOCALAPPDATA ("jmy-tests-" + [guid]::NewGuid().ToString("N"))
$testPython = Join-Path $testRoot 'Scripts\python.exe'
py -3.12 -m venv --without-pip $testRoot
if ($LASTEXITCODE) { throw "Test environment creation failed" }
py -3.12 -m pip --isolated --python $testPython install --only-binary=:all: --require-hashes --no-compile -r docs/workflows/native-test-windows-py312.txt
if ($LASTEXITCODE) { throw "Test dependency installation failed" }
py -3.12 -m pip --isolated --python $testPython check
if ($LASTEXITCODE) { throw "Test dependencies are incomplete" }
Write-Output $testPython
```

Set `$referencePython` to the qualified Python executable. The startup control
needs its ordinary user-site behavior. A private venv suppresses the positive
probe even when the process deliberately clears `PYTHONNOUSERSITE`.

```powershell
& $referencePython -B scripts/toolchain/run_native_dev_tests.py --test-python $testPython
if ($LASTEXITCODE) { throw "Native development tests failed" }
```

Use a short checkout path. For a long checkout, pass a short, writable
`--logs` directory such as `C:\jt\logs` to leave room for the long-path
fixture. The runner compares both collections, runs the user-site control
with the reference interpreter and runs every remaining case with the
development interpreter. It checks both JUnit reports against the collected
IDs and rejects skips, failures and omissions. Each run has its own directory.

Inspect collection, skips and failures before interpreting timings. This
environment is confined to development. Keep the qualified interpreter,
consumer isolation, admission probes and original receipt rules for formal
runs. Local JUnit output never grants admission or cross-consumer reuse.

## Check a merge candidate

Before merging a reviewed change, check the clean proposed head in the
qualified Windows 3.12 environment. Use the latest target SHA returned by
`git ls-remote origin refs/heads/main` and the independently reviewed PR
head, both full commit IDs. Run the checker from a trusted checkout. It
executes both public entry points in the candidate, so review code first.

```powershell
python -B scripts/toolchain/check_merge_candidate.py --candidate $candidate --base $base --head $head --toolchain-only
```

For a delivery with a Q8 or Acceptance handoff, **replace** `--toolchain-only`
with `--source $proofCheckout --input $plan --input $bindings --input $dependencies`.
List the complete repository-relative source inputs from the native proof,
including predecessor plans and test witnesses. Repeat `--input` for each
file or dedicated input directory. Use forward slashes. Directory comparison
includes untracked and ignored source files. Select only inputs, excluding
run outputs, credentials and local installations. The checker cannot infer
undeclared dependencies. It compares exact bytes and requires Git membership.

Retain JSON under the operator's logs. Stop on a nonzero exit, a changed
target or PR head, or a different merge tree. Recheck the updated candidate
before merging. A consistent result only covers the specified inputs and
current public release. It grants no approval, receipt transfer, test skip,
runtime qualification, Q8 or Acceptance (ADR-0041, ADR-0042).

## Preview shared inputs before running slices

Before Quick Dev Q1, run one read-only preview per frozen VDD bundle (ADR-0041).
Pass the result with the bundle. Quick Dev checks `plan_sha256` against the
exact bundle bytes and regenerates a missing or stale preview. Use `--slice`
only to focus on one slice while keeping all peers in view.

```text
python -B scripts/toolchain/slice_impact.py --plan execution-plans/<plan>/semantic-plan-bundle.v1.json --handoff
python -B scripts/toolchain/slice_impact.py --plan execution-plans/<plan>/semantic-plan-bundle.v1.json --handoff --slice <slice-id>
```

`shared_inputs` groups files by the same `declared_slices` and `write_scopes`.
Only `allowed_write_paths` contributes to the latter. Review possible writes
first. Where dependencies and TDD permit, finish a shared change before
collecting evidence from its readers. Do not widen a slice's scope or
reorder required steps. An error leaves the impact unknown.

For changes to signed guides, check both public entries in the qualified
runtime before delivery. On Windows use UTF-8 mode (`PYTHONUTF8=1`).
These probes inspect existing admission without running a new admission suite.

```text
python -B scripts/vdd/compile_plan.py --admission-receipt
python -B scripts/quick_dev/run.py --admission-receipt
```

Use `scripts/toolchain/slice_impact.py` with the explicit semantic bundle before editing
a shared fixture or starting a batch of Q6 or terminal checks (ADR-0041).
Repeat `--path` for all planned files, including both names of a move.
Alternatively, compare two committed trees. A commit diff excludes uncommitted
work and untracked files. Use exact repository-relative paths with their
declared spelling.

```text
python -B scripts/toolchain/slice_impact.py --plan execution-plans/<plan>/semantic-plan-bundle.v1.json --path tests/support.py --path src/service.py
python -B scripts/toolchain/slice_impact.py --plan execution-plans/<plan>/semantic-plan-bundle.v1.json --diff <base-commit> <candidate-commit>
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

## Task Triplet Generation

Use these scripts when replacing Taskmaster MCP generation with deterministic task triplet generation:

- `scripts/python/extract_requirement_anchors.py` - extracts requirement anchors from configurable PRD/GDD/epics/stories/overlay/ADR sources using `--prd-path`, `--gdd-path`, `--epics-path`, `--stories-path`, and `--source-glob`.
- `scripts/python/generate_task_candidates_from_sources.py` - creates normalized task candidates from requirement anchors.
- `scripts/python/enrich_task_candidates.py` - enriches candidates with repository ADR, overlay, contract-event, test, existing-task, owner/layer, acceptance, evidence-ref, and duplicate-candidate evidence.
- `scripts/python/audit_task_candidate_coverage.py` - blocks P0/P1 omissions before triplet compilation.
- `scripts/python/compile_task_triplet.py` - writes a task-triplet patch, or updates task view files with `--write`.

The final `tasks.json` remains generated by `scripts/python/build_taskmaster_tasks.py` from `tasks_back.json` and `tasks_gameplay.json`.

| `phase-a-gdd-to-module-implementation-phases.md` | `2026-07-10` | `2026-07-10` | Phase A GDD-to-module implementation phase prerequisites, route dependency matrix, and phase exit review evidence schema. | Living workflow standard. |

| `phase-a-gdd-to-module-risk-dod-open-questions.md` | `2026-07-10` | `2026-07-10` | Phase A GDD-to-module risk register, DoD layering, ADR/decision evidence, open questions, and Phase 1 defaults. | Living workflow standard. |
