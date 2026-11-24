# BMAD architecture review, technology and existing integration

Frozen spine SHA-256 `a55837807f66960a78ae8e24be2910b090f0d144f492807a1e4eb6cce9e25ee3`

**Verdict.** The local transaction model and Windows execution boundary are feasible. One release-integration decision needs tightening before the build. Two items can be checked during implementation.

## High — make the official activation boundary explicit

AD-6 says the accepted head must still be current at use. The current release consists of two durable stores. `publish_admission` takes an exclusive publication lock and replaces a filesystem `current.json` at `scripts/skill_baseline.py:2231` and `:2300`. Public consumers enter through `skill_admission_release.selected_reader`, then `approved` and its admission proof verification. The present proof reader requires a compressed native report for every target, and rejects missing results at `scripts/skill_baseline.py:1138` and `:1169`. A SQLite transaction cannot commit that independent file replacement. A decision shown by the orchestration CLI alone would therefore have no effect on the release consumer.

Pin the authoritative handoff between the ledger and the ordinary release reader. A viable contract is an immutable certificate that binds run, version, ledger head and exact per-member witness class. Activate its reference through the existing publication lock and have the release reader validate the bound head and policy at use. A crash on either side of activation or a revocation concurrent with it must leave an identifiable unpublished decision or force an explicit re-evaluation before use. Give actual-pass and authorized-exception witnesses distinct verification branches. Keep trusted reader release selection for any new verifier modules. Exercise the public release read after a regular and a waived decision, then after revocation and after interruption at activation. The stem of this rule is already in AD-6.

## Medium — preserve the evidence basis for execution recovery

`scripts/skill_baseline_scheduler.py:59` retains native leases while a bank has an active attempt. It does not infer process death from an absent PID. The current cycle reader also compares an absolute root at `scripts/skill_regression_modes.py:48`. AD-1 and AD-3 call for a distinct logical run identity and same-fence zero-dispatch proof. Implement them at the dispatch owner and preserve the raw native contract used during the attempt. Changing a logical path for readback must not rewrite the recorded owner or make a still-active bank transferable. Exercise the gap after the launch marker but before creation of a process separately from the pre-marker zero-dispatch case.

## Medium — measure actual deep verification

`scripts/skill_baseline_evidence.py:985` loads the referenced JSON and then reads all referenced artifacts for hashing. `skill_baseline_continuation.verify_lineage_claim` checks prior budget rows. A compact ledger lookup alone cannot establish the hot path's cost. Place deep-read counters at the actual verifier or native file-read boundary and check a fresh process against the same settled originals, with final full verification measured separately.

## Technology checks and scope

The caller supplied a Windows Python 3.12.10 two-connection measurement against SQLite 3.49.1 that observed a real writer conflict and a committed readback. SQLite's documented transaction boundary is consistent with that observation. Its commit guarantee applies to changes in its database transaction. [SQLite transaction semantics](https://sqlite.org/lang_transaction.html) [SQLite atomic commit](https://sqlite.org/atomiccommit.html)

This review verified the frozen bytes and inspected repository source. The runtime measurement is attributed to the caller. The review produced no candidate receipt or test execution.
