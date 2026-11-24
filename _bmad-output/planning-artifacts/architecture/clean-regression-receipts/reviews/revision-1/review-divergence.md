# Adversarial divergence review

Reviewed revision `a55837807f66960a78ae8e24be2910b090f0d144f492807a1e4eb6cce9e25ee3`. The review compared the frozen design's rules as they would be implemented independently by the native collector, coordinator and official reader.

**Verdict — two binding rules need clarification before implementation.**

## High — authentic failed execution and an overdue missing receipt have different scheduling effects

AD-4 requires successful setup, call and teardown for receipt authentication. AD-5 and AD-3 separately handle a genuine tested failure and an unauthenticated or missing result. A collector can return a fully authenticated exit, failed call, successful cleanup and settled bank. A scheduler following AD-4 can treat this as an unauthenticated returned receipt and stop all further dispatch. A lineage reader following AD-5 can record the verified failure and allow unrelated work. Both can cite the spine.

Bind authentication of the attempt and its physical outcome to one predicate. Apply the all-phases-pass requirement only to a passing consumer claim. A fully authenticated failure opens the applicable member's failed lineage and remains a settled result. An expected result that is due and missing, corrupt, or lacks required custody/settlement facts triggers the dispatch stop. At the official entry, compare a real failed call with intact evidence against the same case with a missing or corrupted receipt. Only the latter should trip the missing-receipt stop.

## High — the version check needs a fixed boundary between run-wide identity and member drift

AD-1 includes relevant inputs in the subject version, seals the input contract, rejects a wrong version/fingerprint across the whole run, and also confines a changed relevant dependency to its member. A resolver can recompute the full frozen fingerprint from the current filesystem and reject a continuation when one fixture disappears. Another resolver can select the same run and leave that member blocked while an independent healthy group progresses. Without a boundary on which data belongs to the run-selection key, the two can disagree even with the same run ID and the same stored head.

Bind version selection to one stable definition of the tested source identity and the stored plan. Distinguish validating the supplied fingerprint against the sealed run from checking each member's present availability and inputs. Preserve any already accepted physical facts when current applicability changes. At the CLI show that an incorrect supplied fingerprint or changed tested source stops the request, while loss of one declared external/published fixture leaves the correct run selectable and the dependent member in the formal denominator.

The exact SQL layout, lock implementation and CLI spellings can remain implementation choices once these observable boundaries agree.
