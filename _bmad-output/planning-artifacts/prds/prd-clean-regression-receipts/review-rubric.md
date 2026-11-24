# PRD Quality Review — Clean regression receipts

## Overall verdict

The draft defines a usable operator workflow and preserves the distinction between physical evidence, a consumer receipt and final admission. Two high findings affect recovery or dispatch decisions. Resolve these before the SPEC consumes FR-06 and FR-07.

Reviewed PRD SHA-256 `5ffe96e3062b07c11c2443075200680547714bfd9fa98878d4ed34eb728b8fb1`. The source worksheet was `d79e6d412db6dd62e8c700c05cdac3ba234f6a446c27402b52a966f3980e0c98`. This is a document review. It makes no claim of runtime verification.

## Decision-readiness — adequate

FR-01 and FR-07 resolve the old ownership dispute by starting a new cost domain and retaining real attempts within it. FR-05 gives an operator a concrete reason to refuse a receipt when pytest succeeded but Job cleanup remains unknown.

## Substance over theater — strong

FR-03 distinguishes 196 observed selectors from 268 consumer memberships. FR-08 requires actual applicability evidence before sharing a physical result. The completion criteria use the observed workload and original stage measurements without inventing a speed target.

## Strategic coherence — strong

The objective, identity boundaries, interrupted work and reporting all serve the same decision about which members have trustworthy, paid-for coverage. Counting physical work separately from credited members prevents a superficially faster result from concealing weaker evidence.

## Done-ness clarity — thin

- **High. Persistent dispatch stop (FR-06).** “首个预期回执” can mean only the first group in a run. The maintainer also requires stopping on the first missing receipt encountered after earlier successes. Specify that the first missing or invalid expected receipt at any group freezes new dispatch, permits in-flight settlement, identifies the affected group and survives a coordinator restart.
- **High. Recoverable settlement versus a genuinely interrupted execution (FR-06/07).** “新的 attempt 重跑未完成组” may cause an extra process after native completion when only budget publication, membership publication or acknowledgement was interrupted. Require one settlement and one publication for the existing attempt when all original facts and costs can be proved. Preserve partial physical evidence. Require a fresh attempt, reconciled ownership and sufficient remaining budget when the physical execution cannot qualify.
- **Medium. Full baseline acceptance (FR-12).** A failed test also has a terminal state. Name the positive predicate for every required member, verified passing evidence under its actual contract, complete current coverage, settled costs, confirmed cleanup and zero unresolved gaps. A targeted successful run remains targeted.

## Scope honesty — strong

The introduction, FR-01 and FR-12 identify exactly where a new baseline can originate. The source worksheet distinguishes independent runs, historical reports and direct observations of the preview command.

## Downstream usability — adequate

- **Medium. Denial propagation (FR-11).** “成功/拒绝保护” leaves two different denial codes ambiguous. Keep expected, observed and missing-configuration codes distinct by operation and backend in the regression companion. An unexpected denial is a contract discrepancy until its expected mapping is established from the owning source.

## Shape fit — strong

A single maintainer operates a machine-driven CLI with persistent run state. A capability-oriented PRD serves that audience. Its separate acceptance section specifies a genuine native sample and reserves the independent final run for the coordinator.

## Mechanical notes

FR-01 through FR-12 are contiguous and unique. Name the requirements source path in the closing paragraph so future readers find the historical examples. “热路径” would make FR-10's “热线” unambiguous.

## Subsequent scope received after review

The coordinator subsequently delivered explicit human skip and waiver authority, conditional admission, the three CLI start/continue intents, independent same-SHA cycles and evidence-gated consumer fixes. The FR-12 finding on this reviewed revision applies to a clean all-pass baseline. Review the new conditional-waiver outcome separately against the revised PRD.

## Recheck of the revised draft

Reviewed the persisted revision `e507c76198332daa0472b8bb1860644cf39c46dc2b25f007c9d0f11904df8bc3`, revised source `37ddf93f9ea310d2b5e47a3f70024231c2ebe1bb854c88f4c6adb4c6fd864f8e` and the maintainer's additional instruction `Sentinel_c87c39ea4a7481919d38557da7dfbf07`.

**Verdict. Ready for SPEC.** The two high findings are resolved. FR-06 now stops new dispatch when any expected receipt is first missing or invalid. FR-07 uses the existing attempt when all native evidence supports idempotent publication, retains unprovable attempts and requires a new attempt for incomplete physical work. FR-10 limits conservative settlement to the group's remaining allowance. FR-12 explicitly defines all-pass completion and separates authorized conditional admission.

FR-13 contains all three CLI intents, unique current binding, explicit run identity and independently accounted runs of the same commit. FR-14 records actor or verifiable authorization, time, reason, original state, affected member or receipt slot, run and version. It requires revocation and an append-only audit and leaves resource and evidence integrity checks active. FR-15 authorizes limited, reproduced fixes in the two consumer Skills and the regression Skill.

The SPEC can now state two execution details with concrete tests. When an operator omits the optional expected fingerprint, validate the stored run binding and the actual affected inputs before dispatch. Reload the audit in a new process after a waiver and a revocation and verify the restored eligibility, original failure and conditional-admission result. Preserve the observed and expected query refusal codes independently in the regression matrix. These are downstream verification conditions. They require no new operator decision.

Final dimension assessment: decision-readiness and done-ness clarity are adequate; substance, strategic coherence, scope honesty and shape fit are strong; downstream usability is adequate. No critical or high issue remains on the reviewed revision.
