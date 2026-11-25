---
title: Current-run receipt accounting
type: feature
created: 2026-11-25
status: done
baseline_commit: 6ed226ff9d1c42ba07ebd05b8af7e3d075ee509c
route: dispatch
review_loop_iteration: 0
context:
  - _bmad-output/specs/spec-clean-regression-receipts/SPEC.md
  - _bmad-output/planning-artifacts/architecture/clean-regression-receipts/ARCHITECTURE-SPINE.md
  - docs/requirements/clean-regression-receipts/regression-matrix.md
---

<frozen-after-approval reason="human-owned intent">

## Intent

Make a fresh regression run independently resumable, auditable and eligible for formal admission through run-skill-regression. Persist genuine per-group outcomes during execution. Explicit skips, authorized exceptions, native failures and admission are separate facts.

## Boundaries and constraints

Use the current Windows source, genuine released inputs, real test channel, owned process tree, accumulator, native verifier and release entry. Original candidate and lane records are diagnostic only. Preserve every required consumer in the catalog. Development execution is bounded to selected examples. The coordinator owns the final full run and remote delivery.

| State | Action | Expected observation |
| --- | --- | --- |
| Two compatible IDs | Resume current | List ambiguity and preserve both heads |
| Reserved, zero dispatch proven | Resume | Retain zero-cost attempt, release verified resources, allocate new attempt |
| Finished, lost acknowledgement | Resume | Authenticate the original results and commit once |
| Unknown child or debt | Retry or waive | Hold conflict scope and show outstanding evidence |
| Clean shared group | Execute | One actual cost, two covered members when all equivalence predicates hold |
| Failed member later green | Publish | Verified two-green review or precise exception required only on the affected lineage |
| One waiver in a shared group | Publish then revoke | Every remaining consumer needs its own pass or waiver, revoke recomputes after later genuine receipts |
| Missing published VDD input | Select healthy member | Healthy member runs, missing member remains in denominator |

</frozen-after-approval>

## Code map

- `scripts/skill_baseline.py` owns CLI, TestChannel, candidate, native launch, check/admit and publishing.lock. Preserve channel ancestry and component checks.
- `scripts/skill_baseline_continuation.py` owns Windows scratch, run_unit, real request/exit/bank endpoints, native attempt assembly and per-lineage validation.
- `scripts/skill_baseline_evidence.py` owns contract, resolution_namespace, plan, project and verify_attempt. A missing declared ancestor currently raises before other selectors can be planned.
- `scripts/skill_baseline_scheduler.py` and `scripts/skill_baseline_recovery.py` own native leases, controller facts and actual process/port observations.
- `scripts/skill_admission_release.py` pins the complete reader dependency set. Existing proof schemas require actual passing cases for each claimed pass.
- `.agents/skills/run-skill-regression/SKILL.md` documents the public owner. The upstream two skill bodies change only after an independently reproducible defect.

## Tasks and acceptance

- [x] `scripts/skill_receipt_plan.py`, `scripts/skill_baseline_evidence.py` — compute stable source version, frozen scope/inputs, exact eligible shared units and local missing-input diagnostics. Preview and execute use the same projection.
- [x] `scripts/skill_receipt_native.py` and existing native owners — supervise one physical attempt, fence pre-spawn, retain actual signed-channel observations, budgets, cleanup, case phases and authenticated reread.
- [x] `scripts/skill_receipt_store.py` — exclusively create one SQLite journal per run. Persist stable member slots, reservations, heads, current resources, single-charge settlements, attempts, protected reviews and exception events under transactions. Enforce scope on every change.
- [x] `scripts/skill_receipt_run.py` and `scripts/skill_baseline.py` — expose explicit create, resume-current and named resume, current status, controls, cancellation, exact-target exception operations and idempotent recovery. Preserve reviewed concurrent eligibility with conflicting-resource locks.
- [x] `scripts/skill_receipt_release.py`, `scripts/skill_baseline.py`, `scripts/skill_admission_release.py` — verify exact coverage through the release reader, stage an immutable certificate, conditionally activate its reference and reject stale heads on formal read.
- [x] `scripts/tests/test_skill_receipt_run.py` and targeted native/release tests — cover the matrix, receipt size, cross-run tampering, failure boundaries, cold/hot read counts, terminal states and actual Windows proof.
- [x] `.agents/skills/run-skill-regression/SKILL.md` — document real options, creator authority, status/readback, required Windows inputs and full-run handoff.

Given an empty independent repository, when two cycles start on one source, then their attempts, budgets, exception journals and heads are distinct. Given a settled same-run group, when a new process resumes, then the prior cost stays fixed and unaffected native evidence is not deeply scanned on the hot path. Given an unsettled group, when an operator requests recovery, then the native evidence determines whether to replay settlement, start a new attempt or preserve the conflict. Given outstanding cleanup, missing coverage or a revoked grant, when the released publisher or either official reader runs, then the exact blocking member or resource remains visible.

## Implementation notes

The project root is C:\jr25\r. Load its AGENTS.md and knowledge/toolchain-workflow-index.md. Use C:\jr25\p\Scripts\python.exe with -X utf8 -B and the private C:\jr25\t TEMP when executing bounded samples. rg.exe lives under C:\Users\Administrator\AppData\Local\Programs\Microsoft VS Code\f6cfa2ea24\resources\app\node_modules\@vscode\ripgrep\bin. The documented entry is Python with scripts/skill_baseline.py orchestrate-run, including all modes. Current main is 8391500b912dcab1ff6ea521a458b01016ec5e12. V1 verified published inputs are safely parked in C:\jr25\env\v1-published, with the offline, exact-byte C:\jr25\handoff\prepare-v1-published-fixture.py. Initially leave them parked for the missing-input test. The published-input catalog and actual A/B findings are in the required matrix.

Code investigation found a clean transfer sample at scripts/sc/tests/test_skill_quality_package_b.py::test_acceptance_examples. It has two required consumers and no dynamic inputs/services. The true negative entry scripts/tests/test_skill_baseline.py::test_actual_public_entries_reject_before_native_import_or_launch has dynamic inputs and must not transfer. test_baseline_result_output.py and test_ch456_public_repeat_guard.py cover each native public CLI. Existing frozen run_unit persists budget-start before start_owned, process.json after startup, budget-end before replacing its bank, and durable scratch cleanup on context exit. TestChannel joins its thread on exit without a verified close receipt. Use actual OS evidence. Existing _cycle_manifest scans archived roots, and member-filtered verify_lineage_claim clears the reviewed prefix. The current release pin hashes the names in READER_FILES and each raw source SHA-256 digest. Include every new official reader dependency and preserve the runtime component gate for exceptions. A/B's requirements, official public entry, no legacy-read migration, no full execution, no remote operations, and zero implicit waivers are binding. An autonomous user authorization covers the entire current feature through bounded verification.

## Spec change log

## Review triage log

| Finding | Verdict | Route and verification |
| --- | --- | --- |
| Blind 01, compatible current IDs | high | Patch. The candidate loop compares stored fingerprints only to caller-supplied values. The two same-scope frozen variants in the reviewer fixture were both returned. Use the existing current projection to disambiguate materially different candidates. Preserve ambiguity for truly equal compatible runs. |
| Blind 02, unreported launch inputs | medium | Patch. The projection reads only the file/distribution unavailable array. Executable and Git faults are in launch reasons. Include their scoped diagnostics in the same public plan. |
| Blind 03, incomplete dependency coverage | high | Patch. The legacy native claim has an exact-current-run candidate fallback. The new verifier lacks its broad input comparison. Retain authentic per-consumer fresh measurements under the existing fallback and explain its scope. An unknown cohort cannot share or inherit evidence. |
| Blind 04, description data file | high | Patch. Recursive key filtering traverses the verified file map. The reported root-level file changes its content digest while its input identity stays fixed. Limit ignored annotations to declared metadata. |
| Blind 05, newly created pytest.ini | high | Patch. The authoritative owner discovers ancestor configuration which the hot watch does not enumerate when absent. The fixture changes the current contract while keeping the recorded hint. Include the existing owner's configuration candidates and collector inputs. |
| Blind 06, wrong captured subject | high | Patch. The attempt references an authenticated candidate and its cases, but its recorded subject ID is copied from the journal. Compare the actual candidate's skill identities against that ID at capture and formal verification. |
| Blind 07, prelaunch PermissionError | high | Patch. After recording native-error.json the launcher transitions to returned without an observed terminal. Preserve the primary phase/error and apply the existing prelaunch/unknown/due rules to actual observations. |
| Blind 08, temporary scratch refusal | high | Patch. A channel close and a retained-cleanup-refused record together trigger the early return in recover_cleanup. Retry only authenticated owned cleanup and retain the original refusal alongside the later result. |
| Blind 09, supervisor/results ordering | high | Patch. A durable supervisor terminal precedes resources.json, which verify requires. Persist the genuine resource sample with the supervisor fact and recover its exact original value at this interruption boundary. |
| Blind 10, waived unreserved lease | high | Patch. Existing resource_issues skips groups with no attempts. The reviewer's live native lease plus two precise grants produced a certificate. Inspect all required run-local bank keys and their leases. |
| Blind 11, changed waived contract | high | Patch. Release checks the live group contract only on a paid pass. Validate the grant's frozen executable scope on the waiver branch while supporting explicit waivers for already declared unavailable slots. |
| Blind 12, receipt-specific waiver | high | Patch. All grants are promoted to instance-wide active pointers. A later failure can therefore receive an earlier receipt's grant. Resolve receipt-scoped grants against the specific outcome they cover. |
| Blind 13, unintended dispatch | high | Patch. With operator fields but no action, handle defaults to execute. Reject incompatible operation-specific options before any mutation or dispatch. |
| Blind 14, shared native attempt cap | medium | Patch the status discrepancy. The physical three-attempt ceiling and paid bank are intentional. When that real allowance is exhausted, do not advertise a dispatchable member or reset the bank. Keep the outstanding review and reason visible. |
| Blind 15, long publication write lock | high | Patch. Both publication verifications own BEGIN IMMEDIATE while opening every proof, and other requests have a 30-second busy timeout. Move expensive verification outside the write reservation and retain short head/resource rechecks at commit and pointer activation. |
| Edge 01, candidate subject mismatch | high | Patch with Blind 06. The origin candidate checksum authenticates the candidate, while the independently claimed subject field still needs comparison. |
| Edge 02, missing launch preflight facts | medium | Patch with Blind 02. The preview's missing array can be empty while input_snapshot reports launch failures. |
| Edge 03, restored immutable Git input | medium | Patch. An availability flag currently changes the frozen group signature even when a declared commit/path and expected content digest establish the same input. Allow exact restoration only when that original identity proves it. Unknown changing inputs still need their own identity. |
| Edge 04, incomplete applicability | high | Patch with Blind 03. The fallback in the preceding native claim binds a fresh origin and current broad input snapshot. The new path can retain a latest pass without that evidence. |
| Edge 05, unverified exclusion | high | Patch. The catalog validator only validates the locator's shape. The preceding planner separately reads the incidental evidence hash, which the new projection omits. Use the existing byte check when creating a denominator and when publishing it. |
| Edge 06, stale concurrent dispatch after failure | high | Patch. A worker plans once and reserve rereads dispatchable state. A just-failed member is dispatchable, allowing a queued earlier request to consume another retry. Compare the planned group attempt generation before reservation. |
| Edge 07, changed parallel policy | high | Patch. The scheduler builds its parallel set from saved group flags. current_group does not compare parallel_targets. Restore the existing live policy check before scheduling and at acquisition. |
| Edge 08, per-selector Git timeout | medium | Patch. TimeoutExpired inherits SubprocessError, outside the worker's current exceptions. The scheduler can treat a scoped probe failure as a batch exception. Preserve its selector and permit disjoint work. |
| Edge 09, error before dispatch | high | Patch with Blind 07. The cleanup path marks returned after a native start error. Some zero-spawn outcomes are authoritative, others remain unknown. Preserve those distinctions. |
| Edge 10, unexpected reservation resource | high | Patch. The reserved branch calls unstarted outside the scoped recovery exception boundary. One changed bank/lease can abort the entire recovery loop. Keep its conflict in that group. |
| Edge 11, failed scratch cleanup | high | Patch with Blind 08. Existing failed cleanup receipts and an already assembled incomplete attempt are observable in the reviewer's reproducer. Preserve originals and produce verified recovery evidence. |
| Edge 12, debt became due while paused | high | Patch. debt updates only when status/reason changes or control is running. A false-to-true due transition can be lost while paused. Store due independently and let continue use the persisted fact. |
| Edge 13, changed file before first stamp | high | Patch. Settlement's first hint is sampled after the end input proof without binding the two observations. Install a hot hint only if it brackets authoritative matching input bytes. |
| Edge 14, configuration/collector changes | high | Patch with Blind 05. The contract includes implicit ancestor configuration and collector semantics. The hint needs the same set of positive and negative sources or conservative rechecking. |
| Edge 15, never-reserved group with a lease | high | Patch with Blind 10. Native bank keys exist independently of journal reservation rows. |
| Edge 16, settled marker retirement | high | Patch. resource_issues omits a run's existing registry markers, yet release.decision checks them. Make execution status and release recognize the same current ownership facts. |
| Edge 17, non-substantive owner review | medium | Patch. The impact validation accepts truthy booleans and whitespace. Require a nonempty textual assessment and properly formed protection references. |
| Edge 18, implicit execution with exception flags | high | Patch with Blind 13. The default action consumes pending work and ignores those fields. |
| Edge 19, scoped run-wide control | high | Patch. Group scope is computed but ignored by cancel/pause/continue. Reject narrowing options for a run-wide state transition before any mutation. |
| Edge 20, missing certificate hides blocker | medium | Patch. Read fails at the missing-head certificate branch before exposing the current pending consumer or debt. Return machine-readable blockers while preserving the refusal and exit status. |
| Edge 21, oversized native artifact hashing | medium | Patch. The bounded typed reader follows unbounded read_bytes in the reference and verification paths. Stream file digests, enforce existing typed size limits at parsing and preserve exact hashes. |
| Edge 22, repeated common candidate reads | high | Patch. Each attempt calls the original candidate reader; its existing optional view still hashes the same bytes every time. Scope a verified immutable candidate view to one formal decision and invalidate if current facts change. |
| Edge 23, settled attempts reported as total launches | medium | Patch. physical_executions currently counts proofs, omitting a witnessed live or interrupted child. Report genuine process-start and authenticated settlement counts distinctly without granting coverage for an unverified start. |
| Edge 24, two-process test | medium | Patch. The existing registry test uses two journals in one process. Verify actual controller contention and stale dispatch with two public processes. |
| Gap 01, equal metadata or post-observation change | high | Patch. Two Windows CLI reproductions return scope-complete while the official reader detects changed bytes. Windows Python creation time is not the filesystem change time. Use reliable change information or conservative verification and exercise both windows. |
| Gap 02, cleanup refused then available | high | Patch with Blind 08 and Edge 11. Existing cut tests observe only successful cleanup before death. Re-enter a real failed owned scratch cleanup, including a negative ownership check. |
| Gap 03, waiver-only real lease | high | Patch with Blind 10 and Edge 15. The existing waiver fixture has a paid sibling. Test the native lock on a zero-attempt group, subsequent legitimate release and both formal entries. |
| Gap 04, live contention and in-flight settle | high | Patch. Exercise competing controllers and an independent in-flight group when another receipt becomes due. Count actual native starts, original attempts and charged bank deltas. |
| Gap 05, retained A plus new B | medium | Patch. The stable all-complete hot measurement lacks new physical work. Compare a paid A before and after a distinct B first settles in the same run and assert old/new deep reads. |
| Verification other 01, hot stale read | high | Patch with Gap 01. The on-machine private fixture changed bytes with identical Python stat values and independently reproduced the initial stamp race. |
| Verification other 02, scratch stall | high | Patch with Gap 02. Native bank end and retained-cleanup-refused survived; a new process still reported due-unverified after the temporary refusal cleared. |
| Verification other 03, waiver-only publication | high | Patch with Gap 03. A legitimate native lease on the targeted scope remained held while the official publisher returned admitted-with-waivers. |

## Verification

Run only targeted unit and entry tests through the isolated Windows Python. Record real case, exit, Job/port/scratch cleanup, native budget, receipt, restart and lookup. Compare like inputs and deep reads. Exercise policy on scoped disposable runs and never activate a development result as the full baseline.

The [verification crosswalk](../../docs/requirements/clean-regression-receipts/verification.md) records the executed Windows cases for R01–R15, the signed native boundaries, and the limits of each observation. The current-run controls, shared group, changed contract, mixed missing input, scoped exceptions, native interruption and both reader paths were exercised. A private two-consumer catalog exercised full-certificate activation and revocation. Project execution remained limited to named selectors.

All three active implementation review layers returned. Concrete repairs and their Windows checks are recorded in the verification crosswalk. No review item was deferred. The project-wide measurement remains assigned to the coordinating session.
