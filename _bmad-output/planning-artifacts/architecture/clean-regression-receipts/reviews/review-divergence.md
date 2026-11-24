# Adversarial divergence review, revision 2

Frozen SHA-256 `5431ab97e079c5a088f7a55e937ba1b4ab887951c321aa8554b1e940fc61cd88`.

**Verdict — pass.** Both binding gaps identified in the preceding revision are closed. The implementation and its runtime evidence are still pending.

- Under AD-3 and AD-4, a genuine failed assertion with verified execution, cleanup and settlement opens the relevant failed lineage. A missing or unauthenticated due result stops new dispatch. A running attempt or unknown owner keeps its resource claim. The scheduler and verifier now have the same testable distinctions.
- Under AD-1, the CLI resolves the requested run and stored fingerprint, checks subject compatibility, then compares member inputs. A wrong binding rejects the continuation. One missing published fixture blocks its own member and remains in the denominator. An unrelated healthy member can proceed.
- AD-6 also records the recovery order across the local journal and release pointer. A reader verifies the live head and proof kind before granting admission. Interrupting pointer activation or revoking a waiver must be exercised through the actual release entry.

Implementation verification should compare intact failed and corrupt due receipts, a live and a stopped attempt at timeout, and a wrong supplied fingerprint versus a missing single fixture. Review of these decision rules does not establish that a native run or release has executed.
