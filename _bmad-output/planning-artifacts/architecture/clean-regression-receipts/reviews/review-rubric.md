# Native architecture rubric recheck

The SHA-256 of the frozen spine matched `5431ab97e079c5a088f7a55e937ba1b4ab887951c321aa8554b1e940fc61cd88`. This review covers all seven decisions and all seven capabilities.

**Verdict: pass.** Both high findings from the first revision and its two smaller findings are closed. No outstanding architecture decision prevents implementation.

| Rubric item | Recheck |
| --- | --- |
| Membership and identity | AD-1 compares a requested fingerprint with the stored run manifest, checks subject source compatibility, then checks live per-member inputs independently. A missing fixture leaves that member in the denominator with zero dispatch. A wrong run binding stops continuation. |
| Authentic failures and acceptance | AD-4 retains failed and interrupted physical observations, their actual phases, resource facts and costs. A pass requires complete successful execution. AD-5 binds closure to the failed consumer, two later valid confirmations and a verified owner review. |
| Concurrency and recovery | AD-2 gives the bank ownership of native cost and the transaction ownership of the recorded delta and logical receipts. AD-3 makes the receipt due on durable native completion or on a recorded deadline with supervisor-confirmed termination. Reserved-only, live, unknown and completed-with-lost-confirmation cases now have explicit results. |
| Shared consumers and waivers | AD-4 checks equivalence at both boundaries. AD-6 binds operator actions to an exact run and slot. Certificate activation and formal readback recheck the run head and proof kind. Subsequent revocation invalidates a previous grant. |
| Brownfield and operational envelope | Existing candidate channel, collector, Windows Job, Git objects and budget remain independent native authorities. AD-7 specifies same-input comparison, incremental deep reads and full final validation. Local deployment and operation after coordinator loss are covered. The technology evidence from the initial review still applies. |
| Conflicts and deferral | CAP-1 through CAP-7 map to explicit decisions. No inherited higher-level spine appears in the inputs. No deferred choice changes ownership or admission semantics. |

Implementation evidence remains pending for dispatch-fence crashes, member-specific failure closure, cross-run rejection, dependency drift, lost publication acknowledgement and revocation readback through the released reader. The selective native sample, actual Windows cleanup and matched cold/hot counters belong to the implementation handoff. This design review did not run tests.
