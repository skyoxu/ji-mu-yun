"""Inspect a saved official receipt-repair plan without opening or writing its journal (ADR-0041)."""
import argparse
import json
from collections import Counter
from pathlib import Path


def inspect(plan, run, head, deployment):
    if (plan["status"] != "planned" or plan["run_id"] != run or plan["head"] != head
            or plan["parent_head"] != head or plan["deployment_sha256"] != deployment):
        raise ValueError("unexpected repair plan binding")
    decisions = plan["decisions"]
    retained = set(plan["passes"])
    pending = set(plan["requires_execution"])
    if (plan["unassessed"] or plan["waived"] or plan["native_attempts_added"]
            or plan["required"] != plan["assessed"] or plan["assessed"] != len(decisions)
            or len(retained) != len(plan["passes"]) or len(pending) != len(plan["requires_execution"])
            or set(plan["pending"]) != pending or retained & pending or retained | pending != decisions.keys()):
        raise ValueError("incomplete or overlapping repair scope")
    reasons = Counter()
    consumers = Counter()
    for oid, row in decisions.items():
        if oid in retained:
            proof = row["history"][-1]
            if (row["decision"] != "retained" or proof["outcome"] != "passed"
                    or (row["receipt"], row["attempt"]) != (proof["receipt"], proof["attempt"])
                    or not row["slot"] or not proof["proof"]["sha256"]):
                raise ValueError("retained receipt mismatch: " + oid)
        else:
            if row["decision"] != "requires-execution" or not row["reason"] or not row["target_group"]:
                raise ValueError("unclassified execution: " + oid)
            reasons[row["reason"]] += 1
            consumers[row["consumer"]] += 1
    return {"run_id": run, "parent_head": head, "plan_sha256": plan["plan_sha256"],
            "retained": len(retained), "requires_execution": len(pending), "pending_by_consumer": consumers,
            "reasons": reasons, "pending_catalog_groups": len({decisions[oid]["target_group"] for oid in pending})}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--run", required=True)
    parser.add_argument("--head", required=True, type=int)
    parser.add_argument("--deployment-sha256", required=True)
    args = parser.parse_args()
    try:
        summary = inspect(json.loads(args.plan.read_bytes()), args.run, args.head, args.deployment_sha256)
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        parser.exit(1, f"repair plan rejected: {exc}\n")
    print(json.dumps(summary, sort_keys=True))
