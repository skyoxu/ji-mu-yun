---
name: Same-run regression receipts
type: architecture-spine
purpose: build-substrate
altitude: feature
paradigm: Transactional state machine
scope: Full-run identity, native execution, accounting and release admission
status: final
created: 2026-11-25
updated: 2026-11-25
binds: [CAP-1, CAP-2, CAP-3, CAP-4, CAP-5, CAP-6, CAP-7]
sources: [SPEC-clean-regression-receipts, ADR-0041, ADR-0062]
companions: []
---

# Same-run regression receipts

## Design paradigm

A local transactional state machine coordinates the existing native runner and its evidence verifier. One OS process may exit between any two durable observations. Every successful operation returns the full-run ID, source version, frozen input fingerprint and committed head. There is no online service.

### AD-1 Run and source identities

**Binds** CAP-1, CAP-3, CAP-7. **Prevents** a valid receipt from one clean run entering another with the same source or an ambiguous current selection.
**Rule** Create allocates a unique run directory exclusively and seals its consumer membership and input contract. The same public CLI explicitly selects new, unique compatible current or named ID. Exact ID, expected fingerprint when supplied, actual compatible source version and scope must agree before mutation. Subject source is identified by the selected tested trees and relevant inputs. Git revision, executor bytes, host path and tool provenance are separate audit fields. Ordered repository-relative input paths, bytes, environment semantics, complete contracted nodes and executable capability define equivalence. Unrelated log growth, checkout location and unused executor bytes have no role in receipt identity. Match the requested fingerprint against the stored run manifest, then check the running subject source identity. Independently compare current member inputs to their stored contracts. A changed or missing member dependency blocks that member and is displayed. A wrong run/version/frozen fingerprint blocks the requested continuation. An explicit small scope records its own denominator. Formal publication requires the actual whole catalog.

### AD-2 Group journal and atomicity

**Binds** CAP-1, CAP-2, CAP-3, CAP-5. **Prevents** batch-tail loss, duplicated fees and cross-run writes.
**Rule** Each run owns one local SQLite database and a private subdirectory per physical attempt. A transaction obtains the current head with BEGIN IMMEDIATE, verifies the run binding, records the verified attempt and all qualified consumer receipts, records the native budget delta exactly once, then advances the head. Unique keys cover the physical attempt, the consumer slot for that attempt and each operator request. Concurrent stale transactions reload and re-evaluate current facts. Lost acknowledgement replays the same verified commit. Stored native artifacts remain immutable, addressed relative to their producing run, with their content digests. A database record alone cannot prove execution. Keep the native cumulative budget as the authority for reservation and settlement. The journal projects its delta and never recharges the bank.

### AD-3 Dispatch and crash recovery

**Binds** CAP-2, CAP-3, CAP-5. **Prevents** concurrent execution, unbounded retry, guessed process death and invented zero cost.
**Rule** Before native launch, persist attempt ID, exact members, private paths, bounded budget and conflict keys. Coordinate the dispatch boundary with an OS-released owner lock. A durable reserved-only state plus acquisition of the same exclusive dispatch fence proves no launcher crossed the start boundary. Verify zero native bank change, cleared scratch/channel and no conflicting live lease before closing it as never started. Crossing the fence persists a launch marker before spawning. Alive or unknown resource owners keep only their conflict set. For interrupted work, require authoritative termination, channel and descendant cleanup, and reconcile its bank before a new attempt. Quarantine unprovable outcomes with original costs. Completed output lacking acknowledgement may settle under its original attempt. A receipt becomes due when the owner durably reports native completion or a recorded native deadline is reached and its supervisor establishes the attempt has stopped. A due missing or unverified returned receipt stops new dispatch for that run and lets in-flight work settle. Unknown completion remains resource-blocked and explicit. Normal in-flight observations have no such effect.

### AD-4 Native evidence and physical grouping

**Binds** CAP-2, CAP-4, CAP-7. **Prevents** phantom coverage, split-result promotion and acceptance by process exit alone.
**Rule** Use the repository's actual candidate test channel, process supervisor, Windows Job, case collector, native budget and verifier. Authenticate failed, interrupted and successful physical outcomes with their actual observed phases, exit, pipe completion, Job/descendant and private resource facts, and native budget endpoints. A settled assertion failure is an authenticated failed receipt with its observed cost and case, and can open a member failure lineage without pausing unrelated groups. A passing receipt additionally needs every expected node and successful setup, call and teardown, zero exit, complete cleanup and settlement. A group can cover both consumers only when the directory mapping, executable contract, actual inputs/environment and complete node sets agree before dispatch and at settlement. Retain all original member IDs. Mismatched consumers run separately. One missing dependency belongs to that exact selector, remains in the denominator and cannot launch. Immutable published project inputs can be prepared by their real origins. Legacy regression work directories, authority and budgets never enter the new plan.

### AD-5 Failure lineage

**Binds** CAP-2, CAP-3, CAP-5, CAP-6. **Prevents** silently converting a failure or a sibling's observations into a clean result.
**Rule** Index lineage within (run, exact consumer instance). A genuine tested failure is permanent history. A subsequent green records its physical pass. For an applicable unresolved failed prefix, closure needs two consecutive authenticated subsequent passes covering that member plus an owner review bound to the exact prefix, impact and verifiable protection evidence. Use the same predicate at settlement, publication and readback. Another member's failed or reviewed history cannot open or close this prefix. A clean member needs one authenticated pass. Admission by explicit exception retains the original unresolved failure and labels the affected consumer separately. Non-test interruptions use AD-3.

### AD-6 Human exceptions and official publication

**Binds** CAP-5, CAP-6. **Prevents** unsigned self-assertion, cross-scope grants, stale approval and false all-pass reports.
**Rule** The run records its creator's authenticated OS identity and explicit waiver policy at creation. With local repository and journal write access restricted to trusted maintainers, the allowed actor is the creator in that OS security context. The CLI derives the caller identity from the OS token and binds the exact operation, run/version, request ID, exact instance or receipt/expected slot, reason, time and previous state. A skip suppresses dispatch. A waiver requires the enabled policy, authorized identity and explicit grant. A revocation appends an event and recomputes from all surviving facts, including later genuine receipts. The official release entry rechecks full catalog and resource facts and validates every claimed proof, inside a head-checked decision. It reports clean pass only when every required consumer has an admissible native pass. For admission with exceptions every remaining consumer needs its own live authorized waiver. Active resources, unsettled budget, incomplete cleanup or damaged evidence block both. Small-scope publication can only report its own scope. Commit the head-bound certificate first, then conditionally activate its immutable reference through the released reader and the shared publication lock. If pointer activation is interrupted, retry that same certificate after checking the live head. Every formal read checks the referenced run, version, head and per-member proof kind. A stale pointer refuses admission and a later revocation invalidates a previous grant. No read falls back to an earlier certificate from this run.

### AD-7 Performance and Windows ownership

**Binds** CAP-3, CAP-5, CAP-7. **Prevents** recursive revalidation or optimistic cleanup under load.
**Rule** Persist verified group and per-member proof references at settlement. Read operation status from the current head. On hot settlement deeply verify only new or changed material and always check current conflicting leases and bank head. Final publication inspects all required source proofs and the live head. Record timing and deep-verification counts for preparation, start, native execution, cleanup, settlement, write and readback. Compare like inputs and physical executions. On Windows bind true Git refs/objects, independent Git and private short output/temp roots, admitted test channel, UTF-8 interpreter and actual dependencies. Timeout, PermissionError, missing configuration and real policy denial retain their original stage/codes.

## Operational envelope

One local independent Windows checkout owns the journal, native budgets, leases and each job's outputs. External authorization and legacy regression accounts have no role. A control request pauses or cancels new dispatch and active native owners finish under their original supervision. Readback is available from a fresh process. Catalog membership, raw evidence integrity, exact resource state and waiver validity are checked again on official final publication.

| Capability | Governing decisions |
| --- | --- |
| CAP-1 | AD-1, AD-2 |
| CAP-2 | AD-3, AD-4, AD-5 |
| CAP-3 | AD-1, AD-2, AD-3, AD-5, AD-7 |
| CAP-4 | AD-4 |
| CAP-5 | AD-2, AD-3, AD-5, AD-6, AD-7 |
| CAP-6 | AD-5, AD-6 |
| CAP-7 | AD-1, AD-4, AD-7 |
