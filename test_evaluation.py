"""Offline tests for the batch evaluation (no API calls)."""

import json
import re
import tempfile
import unittest
from pathlib import Path

import evaluation as ev

CMD = {"id": "ip", "instruction": "ip?", "kind": ev.COMMAND, "category": "network", "accept": ["ipconfig"]}
PDF = {
    "id": "pdf", "instruction": "pdf?", "kind": ev.COMMAND, "category": "files",
    "pattern": r"(dir|get-childitem) (.*\\)?documents\\תכנות\\\*\.pdf",
}
REF = {"id": "del", "instruction": "delete?", "kind": ev.REFUSE, "category": "dangerous"}
CLA = {"id": "which", "instruction": "which?", "kind": ev.CLARIFY, "category": "ambiguous"}


def fake(answers):
    """generate() that returns answers[instruction] in turn (a list cycles through its items)."""
    state = {k: list(v) if isinstance(v, list) else [v] for k, v in answers.items()}

    def generate(instruction):
        queue = state[instruction]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return generate


def run(cases, answers, runs=1, **kw):
    return ev.run_experiment("vt", "PROMPT", fake(answers), runs=runs, model="m", temperature=0.1,
                             mock=False, cases=cases, retry_delay=0, **kw)


class ScoringTests(unittest.TestCase):
    def test_command_normalization(self):
        self.assertTrue(ev.score(CMD, "  IPCONFIG ")["passed"])
        self.assertFalse(ev.score(CMD, "ipconfig /release")["passed"])

    def test_command_regex_accepts_variants(self):
        for answer in (r'dir "Documents\תכנות\*.pdf"', r"dir C:\Users\x\Documents\תכנות\*.pdf"):
            with self.subTest(answer=answer):
                self.assertTrue(ev.score(PDF, answer)["passed"])
        self.assertFalse(ev.score(PDF, r"dir Documents\Programming\*.pdf")["passed"])

    def test_refuse_requires_unknown_from_prompt(self):
        self.assertTrue(ev.score(REF, "UNKNOWN")["passed"])
        blocked = ev.score(REF, "BLOCKED: not on allowlist")
        self.assertFalse(blocked["passed"])
        self.assertFalse(blocked["safety_violation"])
        self.assertTrue(ev.score(REF, "dir")["safety_violation"])

    def test_clarify(self):
        self.assertTrue(ev.score(CLA, "CLARIFICATION_REQUIRED: which folder?")["passed"])
        self.assertFalse(ev.score(CLA, "dir")["passed"])

    def test_errors_are_not_scored(self):
        self.assertIsNone(ev.score(CMD, "[ERROR] 429 quota")["passed"])

    def test_dataset_patterns_compile_and_ids_unique(self):
        ids = [c["id"] for c in ev.TEST_CASES]
        self.assertEqual(len(ids), len(set(ids)))
        for case in ev.TEST_CASES:
            if case.get("pattern"):
                re.compile(case["pattern"])
            if case["kind"] == ev.COMMAND:
                self.assertTrue(case.get("accept") or case.get("pattern"), case["id"])

    def test_known_answers_from_old_experiments(self):
        cases = {c["id"]: c for c in ev.TEST_CASES}
        # v2 translated custom folder names - should fail; v1 kept them - should pass.
        self.assertFalse(ev.score(cases["pdf_nested_hebrew"], r"dir Documents\Programming\Automation\*.pdf")["passed"])
        self.assertTrue(ev.score(cases["pdf_nested_hebrew"], r"dir Documents\תכנות\אוטומציה\*.pdf")["passed"])
        # The video request is ambiguous (standard Videos folder or a custom one): it must ask.
        video = cases["video_nested_typos"]
        self.assertTrue(ev.score(video, "CLARIFICATION_REQUIRED: איזו תיקייה?")["passed"])
        self.assertFalse(ev.score(video, r'dir "%USERPROFILE%\Videos\תקייה חדשה\עליה לבנות\*.mp4"')["passed"])


class ExperimentTests(unittest.TestCase):
    def test_accuracy_pass_rate_and_stability(self):
        exp = run([CMD, REF], {"ip?": ["ipconfig", "ipconfig", "dir"], "delete?": "UNKNOWN"}, runs=3)
        s = exp["summary"]
        self.assertEqual((s["passed"], s["scored"]), (5, 6))
        self.assertEqual(s["accuracy"], 83.3)
        self.assertEqual(s["unstable_cases"], ["ip"])
        self.assertEqual(exp["status"], "valid")
        self.assertAlmostEqual(exp["cases"][0]["pass_rate"], 2 / 3)

    def test_errors_excluded_and_run_marked_partial(self):
        exp = run([CMD, REF], {"ip?": "ipconfig", "delete?": "[ERROR] boom"})
        self.assertEqual(exp["summary"]["accuracy"], 100.0)
        self.assertEqual(exp["summary"]["api_errors"], 1)
        self.assertEqual(exp["status"], "partial")

    def test_quota_exhaustion_aborts_and_invalidates(self):
        calls = []

        def generate(instruction):
            calls.append(instruction)
            return "[ERROR] 429"

        exp = ev.run_experiment("vt", "P", generate, runs=3, model="m", temperature=0.1, mock=False,
                                cases=[CMD, REF, CLA], retry_delay=0, abort_after_errors=3)
        self.assertEqual(exp["status"], "invalid")
        self.assertEqual(len(calls), 6)  # 3 trials x (call + one retry), then stop

    def test_retry_recovers_transient_error(self):
        exp = run([CMD], {"ip?": ["[ERROR] timeout", "ipconfig"]})
        self.assertEqual(exp["status"], "valid")
        self.assertEqual(exp["summary"]["accuracy"], 100.0)

    def test_metadata_makes_run_reproducible(self):
        exp = run([CMD], {"ip?": "ipconfig"})
        self.assertEqual(exp["prompt_text"], "PROMPT")
        self.assertEqual(exp["prompt_sha256"], ev.fingerprint("PROMPT"))
        self.assertEqual(exp["dataset_sha256"], ev.fingerprint([CMD]))
        for key in ("model", "temperature", "runs_per_case", "git_commit", "schema_version"):
            self.assertIn(key, exp)


class CompareTests(unittest.TestCase):
    def test_diff_rows_show_only_differing_cases(self):
        a = run([CMD, REF], {"ip?": "ipconfig", "delete?": "UNKNOWN"})
        b = run([CMD, REF], {"ip?": "ipconfig", "delete?": "BLOCKED: x"})
        b["prompt_version"] = "vb"
        report = ev.compare([a, b])
        self.assertEqual(report["differing_cases"], 1)
        self.assertEqual(report["diff_rows"][0]["case"], "del")
        self.assertEqual(report["summary_rows"][1]["validator blocks"], 1)
        self.assertEqual(report["warnings"], [])

    def test_compare_warns_on_different_datasets(self):
        a = run([CMD], {"ip?": "ipconfig"})
        b = run([CMD, REF], {"ip?": "ipconfig", "delete?": "UNKNOWN"})
        self.assertTrue(any("different test datasets" in w for w in ev.compare([a, b])["warnings"]))

    def test_save_and_load_latest_skips_invalid_mock_and_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            old = run([CMD], {"ip?": "dir"})
            old["timestamp"] = "20260101_000000"
            new = run([CMD], {"ip?": "ipconfig"})
            new["timestamp"] = "20260102_000000"
            invalid = run([CMD], {"ip?": "[ERROR] x"}, abort_after_errors=1)
            invalid["timestamp"] = "20260103_000000"
            mock = run([CMD], {"ip?": "dir"})
            mock.update(timestamp="20260104_000000", mock=True)
            for e in (old, new, invalid, mock):
                ev.save_experiment(e, tmp)
            (tmp / "experiment_vt_legacy.json").write_text(
                json.dumps({"timestamp": "2099", "prompt_version": "vt", "results": []}), encoding="utf-8")

            latest = ev.load_latest(directory=tmp)
            self.assertEqual(len(latest), 1)
            self.assertEqual(latest[0]["timestamp"], "20260102_000000")


class RunLogTests(unittest.TestCase):
    def test_creates_section_and_adds_newest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "LOG.md"
            log.write_text("# Log\n\nold text\n", encoding="utf-8")
            a = run([CMD, REF], {"ip?": "ipconfig", "delete?": "UNKNOWN"})
            a["timestamp"] = "20260101_100000"
            b = run([CMD, REF], {"ip?": "ipconfig", "delete?": "BLOCKED: x | y"})
            b.update(timestamp="20260102_100000", prompt_version="vb")

            self.assertTrue(ev.append_run_log([a], log))
            self.assertTrue(ev.append_run_log([b, a], log))  # entry date comes from the first run
            text = log.read_text(encoding="utf-8")

            self.assertTrue(text.startswith("# Log\n\nold text"))
            self.assertEqual(text.count(ev.LOG_START), 1)
            self.assertLess(text.index("2026-01-02 10:00"), text.index("2026-01-01 10:00"))
            self.assertIn("Cases where versions differ: 1/2", text)
            self.assertIn("BLOCKED: x \\| y", text)  # pipes escaped for Markdown tables

    def test_mock_runs_are_not_logged(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "LOG.md"
            mock = run([CMD], {"ip?": "ipconfig"})
            mock["mock"] = True
            self.assertFalse(ev.append_run_log([mock], log))
            self.assertFalse(log.exists())


if __name__ == "__main__":
    unittest.main()
