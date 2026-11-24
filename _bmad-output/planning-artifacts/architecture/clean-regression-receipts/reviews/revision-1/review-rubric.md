# Native architecture rubric review

Reviewed SHA-256 `a55837807f66960a78ae8e24be2910b090f0d144f492807a1e4eb6cce9e25ee3`. The supplied digest matches the independent file read. The review covers the frozen seven decisions, the normative CAP-1 through CAP-7 package and its required acceptance outcomes, and the native good-spine checklist.

**Verdict — revise two semantic boundaries before implementation.** The run-level transaction, native budget ownership and per-consumer exception model cover the requested operational shape. Two independently compliant implementations could still disagree about ordinary failures and the scope of input drift.

## Findings

1. **High, AD-4 and AD-5, CAP-2 and CAP-3.** AD-4 requires successful setup/call/teardown for “receipt authentication.” AD-5 relies on a genuine failed prefix. With an intact report, passing setup/teardown, a failed assertion and genuine exit 1, one verifier could reject authentication altogether and the lineage writer could then treat the execution as an unknown interruption. The brownfield projector accepts a checked exit of 0 or 1 and reports an attributable assertion failure separately from incomplete or unknown scope (`scripts/skill_baseline_evidence.py`, `project`). Specify authentication of observed native facts independently of pass eligibility. Preserve attributable and indeterminate failure scope and charge the verified actual delta once. Require successful phase outcomes for admissible pass. Test failed call, failed setup, incomplete phases and missing cleanup separately.
2. **High, AD-1, CAP-1 and CAP-7.** The rule freezes “input contract,” includes relevant inputs in source identity, blocks a changed dependency at member level and rejects wrong frozen fingerprints globally. A single valid file changing in a member's local published fixture can otherwise change the freshly computed whole-run fingerprint, causing a scheduler and a resolver to disagree about whether unrelated members can proceed. Define the immutable stored run fingerprint, producer/source compatibility boundary and live per-member dependency comparison separately. A caller presenting the wrong expected run fingerprint must be refused before writes. When only one member's declared fixture is missing or has changed, apply the selected per-member applicability rule, retain the same denominator, and show the source of any whole-run rejection. Verify both paths through the official resolver.
3. **Medium, AD-3, CAP-3 and CAP-5.** Define the owner of a receipt’s “due” transition. A coordinator timeout and a definitive native return carry different evidence. Bind the expected slot and the first definitive native return or an explicit overdue boundary to a persisted attempt, then store the run-level pause against that slot. A living unrelated in-flight group remains free to settle. Exercise concurrency at the observation-to-pause boundary.
4. **Editorial, AD-7.** “Physical bakes” has no defined meaning in the repository contract. Use “physical executions” and compare like-for-like inputs, report sizes and cache warmth.

## Rubric disposition

| Check | Disposition |
| --- | --- |
| Cross-unit invariants and enforceable decisions | AD-2, AD-3 and AD-6 give the journal, native bank, launcher and release reader distinct responsibilities. Resolve findings 1 and 2 for unambiguous evidence and identity. |
| Capability preservation | CAP-1 is covered by modes and binding. CAP-2/CAP-3 need the failure/identity clarification. CAP-4 identifies the physical group and per-consumer receipts. CAP-5/CAP-6 require a current head, precise waiver, revocation and formal readback. CAP-7 preserves native environment and separates hot checks from full admission. |
| Brownfield compatibility and operational coverage | The design retains the native test channel, Windows Job, collector, bounded bank, authentic Git inputs and admission reader. The checked-in lineage predicate substantiates AD-5's member-level formal-reader requirement (`scripts/skill_baseline_continuation.py`, `verify_lineage_claim`). One local checkout, process re-entry and operator controls cover the operating envelope. |
| Technology evidence | The parent recorded a local SQLite transaction probe and cited the SQLite transaction documentation. This review assesses the specified transaction semantics. It did not execute a process or benchmark. |
| Authority, ancestry and deferral | No inherited architecture spine appears in the inputs. ADR-0041 and ADR-0062 remain named constraints. No deferred decision changes run, resource or release ownership. No historical receipt enters the design. |

This is an independent design review at the stated revision. It grants no execution or admission result.
