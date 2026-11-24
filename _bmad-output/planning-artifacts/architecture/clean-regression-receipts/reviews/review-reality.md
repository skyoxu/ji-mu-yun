# BMAD architecture review, technology and existing integration

Frozen SHA-256 `5431ab97e079c5a088f7a55e937ba1b4ab887951c321aa8554b1e940fc61cd88`

**Verdict.** Pass the architecture technology gate. Revised AD-6 resolves the earlier cross-store activation finding. It identifies which certificate becomes durable first, the shared activation lock, the live-head check before retry and the ordinary released reader's obligation to reject a stale decision. The full-run ID, version, head and proof kind bind every member decision. This lens has no unresolved integration rule.

**Existing seams.** The rule fits the public released reader and approved-record lookup at `scripts/skill_admission_release.py:33` and `scripts/skill_baseline.py:1211`, the publication lock at `scripts/skill_baseline.py:2231` and the pointer replacement at line 2300. The new certificate needs a distinct witness branch because the current reader at lines 1138 through 1170 expects a native report for each required target. The revised rules distinguish physical pass, authenticated failure and authorized waiver.

**Implementation checks.** Exercise both sides of activation interruption and a concurrent revocation through the public release reader. Verify reserved versus launch-marked recovery with the native supervisor and budget. Count deep reads at the verifier across process restart. Preserve the root recorded by original native execution when resolving a portable run identity. These checks remain pending implementation.

The review confirmed the revised hash and compared the rules with the repository seams inspected in the initial pass. The supplied local SQLite 3.49.1 lock measurement and its transaction scope are compatible with AD-2 and AD-6. No tests or publications were performed during review. [SQLite transaction documentation](https://sqlite.org/lang_transaction.html)
