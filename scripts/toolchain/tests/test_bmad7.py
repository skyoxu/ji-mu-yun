"""Targeted BMAD 7 projection tests. ADR-0041 / ADR-0062. No worker, approval or test replay."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from scripts.toolchain import bmad7 as bridge


PO = "_bmad-output/initiative-sample/initiative-sample.md"
PRD = "_bmad-output/prd-sample/prd.md"
ARCH = "_bmad-output/initiative-sample/arch-spine-sample/ARCHITECTURE-SPINE.md"
REQUEST = "docs/requirements/sample/request.json"
OUT = "docs/requirements/sample/r01"
DOC = """---
type: initiative
title: Single-node example
sources: [""" + PRD + """]
companions: []
---
# Resource signals
## Outcome
Expose a capacity read without allocating a slot.
## Capabilities
| ID | Capability / Workstream | Owning Children | OKRs Moved |
| --- | --- | --- | --- |
| CAP-2 | Reject an unknown sample | | OKR-1 |
| CAP-9 | Read the current value | | OKR-1 |
## Invariants
- INV-1 Unknown capacity never admits work.
## Done when
Both behaviors are observable to the caller.
"""


def save(root, rel, contents):
    dest = root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(contents, encoding="utf-8", newline="\n")
    return dest


def example(root):
    payload = dict(task="DEMO-01", initiative=PO, prd=PRD, architecture=ARCH,
                   sources=[], normative=[], adopted=[])
    save(root, PO, DOC)
    save(root, PRD, "# Read-only sample\nTwo public outcomes.\n")
    save(root, ARCH, "# Architecture\nRead the last committed measurement.\n")
    save(root, REQUEST, json.dumps(payload))
    return payload


class ProjectionTest(unittest.TestCase):
    def setUp(self):
        evidence = bridge.ROOT / "logs" / "bmad7-adapter-tests"
        evidence.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=evidence)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        if not (bridge.ROOT / "_bmad/method/scripts/tickets.py").is_file():
            # Clean CI checkouts omit project-local BMAD modules. Only the
            # projection tests run there. An installed checkout uses real PO.
            stub = mock.patch.object(bridge, "verify_initiative", return_value=None)
            stub.start()
            self.addCleanup(stub.stop)
        self.payload = example(self.root)

    def run_stage(self, check=False):
        return bridge.handoff(self.root, REQUEST, OUT, check=check)

    def test_real_source_preflight_without_epics_or_stories(self):
        status = self.run_stage()
        self.assertEqual(status["anchors"], ["FR-2", "FR-9", "SM-INITIATIVE", "SM-ARCHITECTURE"])
        self.assertEqual(status["authorizes"], [])
        self.assertEqual(status, self.run_stage(check=True))
        self.assertFalse(any(self.root.rglob("tickets*")))
        self.assertFalse(any(self.root.rglob("SPEC.md")))
        self.assertEqual((self.root / PO).read_text(encoding="utf-8"), DOC)
        text = (self.root / OUT / "vdd-input.md").read_text(encoding="utf-8")
        self.assertIn("INV-1 Unknown capacity", text)
        self.assertIn("Read the last committed measurement.", text)
        self.assertIn("CAP-9 | Read the current value", text)
        self.assertNotIn("Two public outcomes.", text)

    def test_upstream_e_ids_do_not_trigger_vdd_behavior_table_mode(self):
        save(self.root, PO, DOC.replace("CAP-2", "E01"))
        result = self.run_stage()
        self.assertEqual(result["anchors"], ["SM-E01", "FR-9", "SM-INITIATIVE", "SM-ARCHITECTURE"])
        self.assertIn("| E01 | Reject", (self.root / result["requirements"]).read_text("utf-8"))

    def test_extra_contract_has_an_independent_anchor(self):
        doc = "docs/requirements/sample/rules.md"
        save(self.root, doc, "# Data boundary\nKeep the previous value.")
        save(self.root, PO, DOC.replace("companions: []", f"companions: [{doc}]"))
        self.payload["normative"] = [doc]
        save(self.root, REQUEST, json.dumps(self.payload))
        self.assertIn("SM-NORMATIVE-1", self.run_stage()["anchors"])

    def test_provenance_only_change_also_invalidates(self):
        self.run_stage()
        save(self.root, PRD, "A different product intent")
        with self.assertRaisesRegex(ValueError, "identities changed"):
            self.run_stage(check=True)

    def test_architecture_drift(self):
        self.run_stage()
        save(self.root, ARCH, "Second revision")
        with self.assertRaises(ValueError):
            self.run_stage(check=True)

    def test_duplicate_key_or_capability_and_unadopted_input(self):
        for doc in [DOC.replace("CAP-9", "CAP-2"), DOC.replace("type:", "type: story\ntype:"),
                    DOC.replace("companions: []", "companions: [docs/undeclared.md]"),
                    DOC.replace("type: initiative", "type: story"),
                    DOC.replace("type: initiative", "type: initiative\nrefined: false")]:
            with self.subTest(doc=doc[:60]):
                save(self.root, PO, doc)
                with self.assertRaises(ValueError):
                    self.run_stage()

    def test_missing_architecture_is_not_success(self):
        self.payload["architecture"] = "docs/requirements/absent.md"
        save(self.root, REQUEST, json.dumps(self.payload))
        with self.assertRaises(FileNotFoundError):
            self.run_stage()

    def test_paths_and_output_are_bounded(self):
        for v in ["../a", "docs/../../a", "docs/a:meta", "/outside", "docs/a./b", "C:\\work\\a"]:
            with self.subTest(name=v), self.assertRaises(ValueError):
                bridge.local(self.root, v)
        with self.assertRaises(ValueError):
            bridge.handoff(self.root, REQUEST, ".agents/skills/new", check=False)

    def test_existing_result_and_legacy_pointer_stay_intact(self):
        old = save(self.root, "_bmad-output/specs/canonical-spec-package-selections/current/old.json", "{}")
        self.run_stage()
        with self.assertRaises(FileExistsError):
            self.run_stage()
        self.assertEqual(old.read_bytes(), b"{}")
        save(self.root, OUT + "/bindings.json", "{}")
        with self.assertRaises(ValueError):
            self.run_stage(check=True)

    def test_embedded_anchors_must_not_silently_change_scope(self):
        save(self.root, ARCH, "## FR-4: Unexpected extra requirement")
        with self.assertRaisesRegex(ValueError, "shadowed"):
            self.run_stage()
        self.assertFalse((self.root / OUT).exists())

    @unittest.skipUnless((bridge.ROOT / "_bmad/method/scripts/tickets.py").is_file(),
                         "requires the project-local PO runtime")
    def test_real_po_detects_nonempty_tree(self):
        self.assertTrue(bridge.verify_initiative(self.root, PO)["has_spec"])
        save(self.root, "_bmad-output/initiative-sample/tickets/tickets.toml",
             '[[entry]]\nid = 1\ntype = "story"\ntitle = "First action"\n'
             'description = "Read the last measurement."\nverify = "Check the response."\n'
             'covers = ["CAP-9"]\nafter = []\n')
        with self.assertRaisesRegex(ValueError, "populated ticket tree"):
            self.run_stage()
        self.assertFalse((self.root / OUT).exists())

    def test_phase_scope_uses_exact_authority_fragment(self):
        # Entirely synthetic task and scope, isolated from actual Phase work.
        adr = "docs/adr/ADR-0000-synthetic.md"
        fragment = "## DEMO-01 authority\nRead the last committed measurement.\n"
        save(self.root, adr, "# Synthetic\n- Status: Accepted\n" + fragment)
        save(self.root, ARCH, "# Architecture\n" + adr + "\n" + fragment)
        auth = "docs/requirements/sample/fixture.json"
        save(self.root, auth, json.dumps(dict(user_request="DEMO-01 fixture", workspace=str(self.root),
                                              authorized_stages=["VDD", "Quick Dev TDD"])))
        req = self.run_stage()["requirements"]

        def binding(name):
            return {"path": name, "sha256": bridge.sha((self.root / name).read_bytes())}

        scope = dict(schema="vdd.phase-source-scope.v1", task_id="DEMO-01", requirements=binding(req),
                     adr=dict(**binding(adr), section="## DEMO-01 authority"),
                     authorization=binding(auth), write_paths=["PhaseA.Platform/Fixture.cs"],
                     read_paths=[], support_paths=[], authorizes=[])
        path = save(self.root, "docs/requirements/sample/scope.json", json.dumps(scope))
        with mock.patch.object(sys, "path", [str(bridge.VDD), *sys.path]):
            import semantic_phase_source_scope
            parsed = semantic_phase_source_scope.load(self.root, self.root / req, path)
            self.assertEqual(parsed.task_id, "DEMO-01")
            save(self.root, adr, "# Synthetic\n- Status: Accepted\n" + fragment + "Changed.\n")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                semantic_phase_source_scope.load(self.root, self.root / req, path)


    def test_review_requires_each_distinct_terminal_lens_and_revision(self):
        plan = {"task": "DEMO-01", "architecture": {"sha256": "a" * 64},
                "lenses": list(bridge.LENSES), "authorizes": []}
        rows = {}
        for lens in plan["lenses"]:
            rel = f"logs/demo/{lens}.txt"
            file = save(self.root, rel, "Synthetic unit fixture " + lens)
            rows[lens] = {"agent": "fixture-" + lens, "revision": "a" * 64, "status": "completed",
                          "path": rel, "sha256": bridge.sha(file.read_bytes())}
        name = "logs/demo/index.json"

        def check():
            save(self.root, name, json.dumps({"plan": plan, "reviews": rows}))
            return bridge.review_check(self.root, plan, name)

        self.assertEqual(check()["authorizes"], [])
        with self.assertRaises(ValueError):
            bridge.review_check(self.root, {**plan, "binding": "new"}, name)
        key = plan["lenses"][0]
        for change in [{"agent": rows[plan["lenses"][1]]["agent"]}, {"status": "waiting"},
                       {"revision": "b" * 64}, {"sha256": "0" * 64}]:
            with mock.patch.dict(rows[key], change), self.assertRaises(ValueError):
                check()
        del rows[key]
        with self.assertRaisesRegex(ValueError, "lens"):
            check()

    def test_blocked_knowledge_never_becomes_context(self):
        refused = {"status": "blocked", "authorizes": [], "query_result": {
            "outcome": "blocked", "reason_code": "integrity_failed"}}
        with mock.patch.object(bridge.subprocess, "run", return_value=mock.Mock(
                returncode=2, stdout=json.dumps(refused).encode())):
            with self.assertRaisesRegex(ValueError, "integrity_failed"):
                bridge.route(self.root, "spec", "DEMO-01", "create", [PRD], "demo")

    def test_old_installer_cannot_overwrite_current_runtime(self):
        from scripts.toolchain.bmad_native.install import install
        p = save(self.root, "_bmad/method/scripts/tickets.py", "# current runtime\n")
        with self.assertRaisesRegex(ValueError, "BMAD7_ACTIVE"):
            install(self.root, self.root / "old-source", replace=True)
        self.assertEqual(p.read_bytes(), b"# current runtime\n")

    @unittest.skipUnless((bridge.runtime.GLOBAL / "bmad/scripts/setup.py").is_file(),
                         "requires pinned user-scoped modules")
    def test_real_global_setup_is_idempotent_and_refuses_shadowing_or_drift(self):
        for f in ["AGENTS.md", "scripts/toolchain/knowledge_query/adapter.py",
                  ".agents/skills/vdd-execution-plan/SKILL.md"]:
            save(self.root, f, "# Synthetic checkout\n")
        status = bridge.runtime.ensure(self.root, init=True)
        self.assertEqual(status["scope"], "global")
        self.assertEqual(status["runtime_files"], 14)
        self.assertEqual(bridge.runtime.ensure(self.root, init=True)["created"], [])
        self.assertFalse((self.root / ".agents/skills/bmad").exists())
        legacy = save(self.root, ".agents/skills/bmad/SKILL.md", "duplicate")
        with self.assertRaisesRegex(ValueError, "shadows"):
            bridge.runtime.ensure(self.root)
        legacy.unlink()
        legacy.parent.rmdir()
        altered = save(self.root, "_bmad/scripts/bmod_utils.py", "# changed")
        with self.assertRaisesRegex(ValueError, "Unrecognized"):
            bridge.runtime.ensure(self.root, init=True)
        self.assertEqual(altered.read_bytes(), b"# changed")

if __name__ == "__main__":
    unittest.main()
