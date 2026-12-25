"""Shared typed pytest case observation; no consumer-owned imports."""
from __future__ import annotations
import re
import pytest
try:
    from _pytest.subtests import SubtestContext, SubtestReport
except ImportError:
    SubtestContext = SubtestReport = None


class Collector:
    def __init__(self):
        self.collected = {}
        self.selected = []
        self.events = []
        self.errors = []
        self._observations = {}
        self._consumed = set()
        self._subtests = {}
        self._seen_subtests = set()
        self._bad_subtests = set()
        self._setups = set()
        self._calls = set()
        self._finished = False
        self.runtime = {}

    def pytest_configure(self, config):
        self._runtime(config)
        config.addinivalue_line("markers", "cer_assertion(*ids): bind cases to semantic assertions")

    def _runtime(self,config):
        # ADR-0041/0062: observation only; no dependency-completeness assertion.
        import os,sys
        from skill_baseline_evidence import STARTUP_ENVIRONMENT
        self.runtime={'schema':'toolchain.pytest-runtime-observation.v1',
            'executable':sys.executable,'no_user_site':sys.flags.no_user_site,
            'no_site':sys.flags.no_site,'dont_write_bytecode':sys.dont_write_bytecode,'pycache_prefix':sys.pycache_prefix,
            'source_backed':not any(str(getattr(module,'__file__','')).lower().endswith(('.pyc','.pyo')) for module in tuple(sys.modules.values())),
            'startup_environment':{k:os.environ.get(k) for k in STARTUP_ENVIRONMENT},
            'plugin_distributions':sorted([{'name':dist.project_name,'version':dist.version}
                for _,dist in config.pluginmanager.list_plugin_distinfo()],key=lambda d:(d['name'],d['version']))}

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, session, config, items):
        # Snapshot before -k/-m deselection. Missing parameter instances remain visible.
        for item in items:
            if item.nodeid in self.collected:
                self.errors.append("duplicate-case:" + item.nodeid)
            self.collected[item.nodeid] = sorted({
                str(arg) for mark in item.iter_markers("cer_assertion") for arg in mark.args
            })
        yield
        self.selected = [item.nodeid for item in items]

    def pytest_collectreport(self, report):
        if report.failed:
            self.errors.append("collection-error:" + report.nodeid)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        report = outcome.get_result()
        if self._finished:
            self.errors.append("late-case-report:" + report.nodeid)
        assertion_failure = bool(call.excinfo and call.excinfo.errisinstance(AssertionError))
        output = "\n".join(text for name, text in report.sections if name in {"Captured stdout call", "Captured stderr call"})
        event = {
            "node_id": report.nodeid, "phase": report.when, "outcome": report.outcome,
            "xfail": hasattr(report, "wasxfail") or bool(list(item.iter_markers("xfail"))),
            "assertion_failure": assertion_failure,
            "failure_ids": sorted(set(re.findall(r"FAILURE_ID:([A-Z0-9][A-Z0-9._-]*)", output)))
            if report.when == "call" and report.failed and assertion_failure else [],
        }
        # ADR-0041: pytest 9 wraps this ordinary report as SubtestReport only
        # after makereport returns. The integer survives its report copy.
        number = len(self._observations)
        self._observations[number] = event
        report._jmy_case_observation = number

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_logreport(self, report):
        yield
        node, phase = report.nodeid, report.when
        number = getattr(report, "_jmy_case_observation", None)
        original = self._observations.get(number) if type(number) is int else None
        is_subtest = SubtestReport is not None and type(report) is SubtestReport
        if type(report) is not pytest.TestReport and not is_subtest:
            self.errors.append("unsupported-case-report:" + node)
            self._bad_subtests.add(node)
            return
        if (original is None or original["node_id"] != node or original["phase"] != phase
                or node not in self.selected or phase not in {"setup", "call", "teardown"}
                or report.outcome not in {"passed", "failed", "skipped"}):
            self.errors.append("unobserved-case-report:" + node)
            self._bad_subtests.add(node)
            return
        # Pytest's built-in status hook downgrades a passing parent after a
        # typed child failed. The aggregate below still cannot authorize RED.
        failed_child_parent = (
            not is_subtest and phase == "call"
            and node not in self._bad_subtests and node not in self._calls
            and original["outcome"] == "passed" and report.outcome == "failed"
            and any(child["outcome"] == "failed" for child in self._subtests.get(node, []))
        )
        if report.outcome != original["outcome"] and not failed_child_parent:
            self.errors.append("case-report-outcome-changed:" + node)
            self._bad_subtests.add(node)
            return
        if number in self._consumed and (is_subtest or number in self._seen_subtests):
            self.errors.append("ambiguous-subtest-report:" + node)
            self._bad_subtests.add(node)
            return
        # Ordinary duplicate phases remain visible to the existing consumers.
        # A child and its parent cannot share one makereport observation.
        self._consumed.add(number)
        event = {**original, "outcome": report.outcome,
                 "xfail": original["xfail"] or hasattr(report, "wasxfail")}
        if is_subtest:
            if (phase != "call" or node not in self._setups or node in self._calls
                    or type(getattr(report, "context", None)) is not SubtestContext
                    or number in self._seen_subtests):
                self.errors.append("ambiguous-subtest-report:" + node)
                self._bad_subtests.add(node)
                return
            self._seen_subtests.add(number)
            self._subtests.setdefault(node, []).append(event)
            return
        if phase == "setup":
            self._setups.add(node)
        elif phase == "call":
            children = self._subtests.pop(node, [])
            self._calls.add(node)
            if children or node in self._bad_subtests:
                # Subtest-bearing cases provide only complete all-pass proof.
                # In particular unittest subtest stdout is not independently
                # captured, so none of its markers can authorize expected RED.
                event.update(assertion_failure=False, failure_ids=[])
                if (node in self._bad_subtests or any(
                        child["outcome"] != "passed" or child["xfail"] for child in children)):
                    event["outcome"] = "failed"
        # Keep ordinary duplicates: existing consumers reject repeated phases.
        self.events.append(event)

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_sessionfinish(self, session, exitstatus):
        yield
        # ADR-0041: log=False must not hide an earlier attempt or child report.
        for number in sorted(self._observations.keys() - self._consumed):
            event = self._observations[number]
            self.errors.append("unlogged-case-report:" + event["node_id"] + ":" + event["phase"])
        for node in self._subtests:
            self.errors.append("subtest-parent-call-missing:" + node)
        self._runtime(session.config)
        self._finished = True
