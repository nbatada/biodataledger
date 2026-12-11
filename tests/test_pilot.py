import json
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from biodataledger import pilot


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.path = self.root / "ticket.json"

    def cli(self, *args):
        self.assertEqual(pilot.main(args), 0)

    def test_reviewer_scores_earliest_correct_delivery_without_changing_log(self):
        stamps = [f"2026-11-25T10:00:{second:02d}Z" for second in [0, 5, 10, 25, 50]]
        with patch.object(pilot, "_now", side_effect=stamps):
            self.cli("start", "--path", str(self.path), "--ticket", "lookup")
            self.cli("deliver", "--path", str(self.path), "--evidence", "answer-one")
            self.cli("correct", "--path", str(self.path), "--reason", "missing digest")
            self.cli("deliver", "--path", str(self.path), "--evidence", "answer-two")
            self.cli("accept", "--path", str(self.path), "--decision", "accepted")
        saved = self.path.read_bytes()
        self.assertEqual(pilot.summary(self.path)["time_to_first_correct_answer_seconds"], "unknown")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.cli("summary", "--path", str(self.path), "--first-correct-delivery", "2",
                     "--review-evidence", "review.md#digest")
        score = json.loads(output.getvalue())
        self.assertEqual(score["time_to_first_correct_answer_seconds"], 25)
        self.assertEqual(score["time_to_first_delivery_seconds"], 5)
        self.assertEqual(score["time_to_acceptance_seconds"], 50)
        self.assertEqual(score["answer_review"], {"first_correct_delivery": 2, "evidence": "review.md#digest"})
        unresolved = pilot.summary(self.path, first_correct_delivery="none", review_evidence="failed-check")
        self.assertEqual(unresolved["time_to_first_correct_answer_seconds"], "unknown")
        self.assertEqual(unresolved["answer_review"]["first_correct_delivery"], "none")
        for number, evidence in [(3, "check"), (0, "check"), ("x", "check"), (1, " "), (None, "check")]:
            with self.assertRaises(ValueError):
                pilot.summary(self.path, first_correct_delivery=number, review_evidence=evidence)
        self.assertEqual(self.path.read_bytes(), saved)

    def test_ticket_lifecycle_reports_first_pass_and_explicit_unknowns(self):
        self.cli("start", "--path", str(self.path), "--ticket", "BDL-1", "--usage", "tokens=12")
        self.cli("locate", "--path", str(self.path), "--evidence", "registry:DATA-1")
        self.cli("deliver", "--path", str(self.path), "--evidence", "report.md")
        self.cli("accept", "--path", str(self.path), "--decision", "accepted", "--active-review-seconds", "4", "--cost", "usd=1.5")
        report = pilot.summary(self.path)
        self.assertEqual(report["status"], "accepted")
        self.assertTrue(report["first_pass"])
        self.assertEqual(report["declared_usage_increment_total"], {"tokens": 12.0})
        self.assertEqual(report["declared_cost_increment_total"], {"usd": 1.5})
        self.assertGreaterEqual(report["time_to_lookup_seconds"], 0)
        self.assertGreaterEqual(report["review_waiting_seconds"], 0)

    def test_correction_is_not_first_pass_and_existing_log_is_protected(self):
        self.cli("start", "--path", str(self.path), "--ticket", "BDL-2")
        with self.assertRaises(SystemExit): self.cli("start", "--path", str(self.path), "--ticket", "other")
        self.cli("deliver", "--path", str(self.path)); self.cli("correct", "--path", str(self.path), "--reason", "fix")
        self.cli("deliver", "--path", str(self.path)); self.cli("accept", "--path", str(self.path), "--decision", "accepted")
        self.assertFalse(pilot.summary(self.path)["first_pass"])

    def test_state_transitions_reject_early_correction_acceptance_and_late_lookup(self):
        self.cli("start", "--path", str(self.path), "--ticket", "BDL-transition")
        with self.assertRaises(SystemExit): self.cli("correct", "--path", str(self.path))
        with self.assertRaises(SystemExit): self.cli("accept", "--path", str(self.path), "--decision", "accepted")
        self.cli("deliver", "--path", str(self.path))
        with self.assertRaises(SystemExit): self.cli("locate", "--path", str(self.path), "--evidence", "too-late")

    def test_measure_records_child_metrics_and_failure_exit(self):
        self.cli("start", "--path", str(self.path), "--ticket", "BDL-3")
        code = pilot.main(["measure", "--path", str(self.path), "--", sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertEqual(code, 3)
        event = pilot.summary(self.path)["events"][-1]
        self.assertEqual(event["kind"], "measure"); self.assertEqual(event["exit_code"], 3)
        self.assertIn("elapsed_seconds", event)
        self.assertNotIn("command", event)

    def test_measure_reservation_can_be_explicitly_abandoned(self):
        self.cli("start", "--path", str(self.path), "--ticket", "BDL-reserve")
        pilot._mutate(self.path, lambda ticket: ticket["events"].append(
            pilot._event("measure_started", token="x", owner_pid=os.getpid(), host="other-host")))
        with self.assertRaises(SystemExit):
            self.cli("measure", "--path", str(self.path), "--", sys.executable, "-c", "pass")
        self.cli("abandon-measure", "--path", str(self.path), "--reason", "operator confirmed", "--confirmed-stopped")
        self.cli("deliver", "--path", str(self.path))
        self.assertEqual(pilot.summary(self.path)["events"][-2]["failure"], "abandoned: operator confirmed")

    def test_disk_scope_skips_symlink_and_rejects_log_scope(self):
        scope = self.root / "scope"; scope.mkdir(); (scope / "x").write_bytes(b"abc")
        (scope / "link").symlink_to(scope / "x")
        self.cli("start", "--path", str(self.path), "--ticket", "BDL-4", "--disk", str(scope))
        disk = pilot.summary(self.path)["events"][0]["disk_scope"][0]
        self.assertEqual(disk["bytes"], 3); self.assertEqual(disk["symlinks_skipped"], 1)
        self.assertEqual(pilot._logical_size([str(self.root)], self.path)[0]["status"], "unknown")

    def test_scope_delta_and_sample_do_not_block_acceptance(self):
        scope = self.root / "scope"; scope.mkdir(); (scope / "x").write_bytes(b"a")
        self.cli("start", "--path", str(self.path), "--ticket", "BDL-scope", "--disk", str(scope))
        self.cli("deliver", "--path", str(self.path))
        with patch("biodataledger.pilot.subprocess.check_output", return_value="2\n"):
            self.cli("sample", "--path", str(self.path), "--pid", "9")
        (scope / "x").write_bytes(b"abcd")
        self.cli("accept", "--path", str(self.path), "--decision", "accepted", "--active-review-seconds", "0")
        report = pilot.summary(self.path)
        self.assertEqual(report["active_review_seconds"], 0)
        self.assertEqual(report["disk_scopes"][0]["delta_bytes"], 3)

    def test_sample_records_observation_without_claiming_peak(self):
        self.cli("start", "--path", str(self.path), "--ticket", "BDL-5")
        with patch("biodataledger.pilot.subprocess.check_output", return_value="17\n"):
            self.cli("sample", "--path", str(self.path), "--pid", str(os.getpid()))
        report = pilot.summary(self.path)
        self.assertEqual(report["max_observed_rss_bytes"], 17 * 1024)
        self.assertIn("not a process lifetime", report["rss_note"])

    def test_sample_records_unavailable_as_unknown(self):
        self.cli("start", "--path", str(self.path), "--ticket", "BDL-unknown")
        with patch("biodataledger.pilot.subprocess.check_output", side_effect=OSError("no ps")):
            self.cli("sample", "--path", str(self.path), "--pid", "9")
        event = pilot.summary(self.path)["events"][-1]
        self.assertEqual(event["kind"], "sample")
        self.assertNotIn("rss_bytes", event)
        self.assertIn("reason", event)

    def write_log(self, path, records):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in records))

    def test_agent_log_reads_codex_rollout_and_subagents_without_command_text(self):
        day = self.root / "sessions" / "2026" / "12" / "11"
        start = pilot._stamp("2026-12-11T10:00:00Z").timestamp()
        usage = {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 7, "reasoning_output_tokens": 2}
        call = 'await Promise.allSettled([tools.exec_command({cmd:"cd /p && rg -n secret . | head"}),' \
               'tools.exec_command({cmd:"bdl-resume"}),tools.exec_command({cmd:"Rscript fig.R"})])'
        self.write_log(day / "rollout-root.jsonl", [
            {"timestamp": "2026-12-11T10:00:00.000Z", "type": "session_meta", "payload": {"id": "root"}},
            {"timestamp": "2026-12-11T10:00:00.000Z", "type": "event_msg",
             "payload": {"type": "task_started", "turn_id": "a", "started_at": start}},
            {"timestamp": "2026-12-11T10:00:01.000Z", "type": "token_usage_record", "payload": {"usage": usage}},
            {"timestamp": "2026-12-11T10:00:02.000Z", "type": "response_item",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c1", "input": call}},
            {"timestamp": "2026-12-11T10:00:03.000Z", "type": "response_item",
             "payload": {"type": "custom_tool_call_output", "call_id": "c1", "output": "x" * 50}},
            {"timestamp": "2026-12-11T10:00:03.000Z", "type": "response_item",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c2", "input": "await tools.apply_patch(p)"}},
            {"timestamp": "2026-12-11T10:00:03.000Z", "type": "response_item",
             "payload": {"type": "function_call", "name": "spawn_agent", "call_id": "c3", "arguments": "{}"}},
            {"timestamp": "2026-12-11T10:00:04.000Z", "type": "event_msg",
             "payload": {"type": "task_complete", "turn_id": "a", "completed_at": start + 4}},
            {"timestamp": "2026-12-11T10:29:58.000Z", "type": "event_msg",
             "payload": {"type": "task_started", "turn_id": "b", "started_at": start + 1798}},
            {"timestamp": "2026-12-11T11:00:00.000Z", "type": "token_usage_record", "payload": {"usage": usage}},
            {"timestamp": "2026-12-11T11:00:00.000Z", "type": "event_msg",
             "payload": {"type": "task_complete", "turn_id": "b", "completed_at": start + 3600}}])
        self.write_log(day / "rollout-child.jsonl", [
            {"timestamp": "2026-12-11T10:00:01.000Z", "type": "session_meta", "payload": {"id": "kid", "parent_thread_id": "root"}},
            {"timestamp": "2026-12-11T10:00:02.000Z", "type": "token_usage_record", "payload": {"usage": usage}},
            {"timestamp": "2026-12-11T10:00:02.000Z", "type": "response_item", "payload": {
                "type": "function_call", "name": "exec_command", "call_id": "k1", "arguments": json.dumps({"cmd": "cat a.csv"})}},
            {"timestamp": "2026-12-11T10:00:03.000Z", "type": "event_msg",
             "payload": {"type": "task_complete", "turn_id": "k", "completed_at": start + 3}}])
        reading = pilot.agent_log([str(day / "rollout-root.jsonl")], until="2026-12-11T10:30:00Z")
        self.assertEqual(reading["tokens"], {"input_tokens": 200, "cached_input_tokens": 80,
                                             "output_tokens": 14, "reasoning_output_tokens": 4})
        self.assertEqual(reading["tool_calls"], {"search": 1, "bdl": 1, "run": 1, "read": 1,
                                                 "edit": 1, "agents": 1})
        self.assertEqual(reading["tool_output_chars"], {"bdl": 50})
        self.assertEqual((reading["agent_seconds"], reading["prompts"], reading["model_responses"]), (6, 2, 2))
        for command, kind in [("rg ProjectBundle .", "search"), ("cat /w/biodataledger/README.md", "read"),
                              ("Rscript x.R > /tmp/bdl-out", "run"), ("python -m biodataledger.resume", "bdl"),
                              ("Rscript -e 'library(biodataledger)'", "bdl"), ("cd p && bdl-recipe F1", "bdl")]:
            self.assertEqual(pilot._command_kind(command), kind)
        batch = {"type": "custom_tool_call", "input": 'await tools.exec_command({cmd:"rg x ."}); '
                 'await tools.apply_patch(p); await tools.view_image(i); await tools.exec_command({cmd: c})'}
        self.assertEqual(pilot._codex_calls(dict(batch, name="exec")), ["search", "other", "edit", "read"])
        self.assertEqual(pilot._codex_calls({"type": "custom_tool_call", "name": "exec",
                                             "input": 'await tools.exec_command({cmd: "rg tools.apply_patch ."})'}), ["search"])
        self.assertEqual(pilot._codex_calls({"type": "custom_tool_call", "name": "exec",
                                             "input": 'await tools.exec_command({"cmd": "cat a"})'}), ["read"])
        self.assertEqual(pilot._codex_calls({"type": "custom_tool_call", "name": "apply_patch", "input": "*** cmd: x"}), ["edit"])
        self.assertEqual(pilot._codex_calls({"type": "custom_tool_call", "name": "exec",
                                             "input": r'tools.exec_command({cmd: "printf \x41"})'}), ["other"])
        self.assertNotIn("secret", json.dumps(reading))
        twice = pilot.agent_log([str(day / "rollout-root.jsonl"), str(day / "rollout-child.jsonl")],
                                until="2026-12-11T10:30:00Z")
        (day / "rollout-empty.jsonl").write_text("")
        flipped = pilot.agent_log([str(day / "rollout-child.jsonl"), str(day / "rollout-root.jsonl")],
                                  until="2026-12-11T10:30:00Z")
        self.assertEqual(twice["tokens"], reading["tokens"])
        self.assertEqual({k: flipped[k] for k in ("tokens", "agent_seconds", "prompts")},
                         {k: reading[k] for k in ("tokens", "agent_seconds", "prompts")})
        copy = self.root / "session.jsonl"
        copy.write_text((day / "rollout-root.jsonl").read_text())
        self.write_log(day / "rollout-other.jsonl", [
            {"timestamp": "2026-12-11T10:00:00.000Z", "type": "session_meta", "payload": {"id": "other"}}])
        self.assertEqual(pilot.agent_log([str(copy)])["logs"], [str(copy), str(day / "rollout-child.jsonl")])

    def test_agent_log_reads_claude_code_and_records_into_ticket_window(self):
        log = self.root / "session.jsonl"
        usage = {"input_tokens": 5, "cache_read_input_tokens": 90, "cache_creation_input_tokens": 5, "output_tokens": 3}
        def assistant(stamp, block):
            return {"type": "assistant", "timestamp": stamp,
                    "message": {"id": stamp, "usage": usage, "content": [block]}}
        self.write_log(log, [
            {"type": "user", "timestamp": "2026-11-25T10:00:00Z", "message": {"content": "redraw figure"}},
            assistant("2026-11-25T10:00:02Z", {"type": "tool_use", "id": "t1", "name": "Grep", "input": {}}),
            {"type": "user", "timestamp": "2026-11-25T10:00:03Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "abc"}]}},
            assistant("2026-11-25T10:00:06Z", {"type": "tool_use", "id": "t2", "name": "Bash",
                                               "input": {"command": "python -m biodataledger.resume"}}),
            assistant("2026-11-25T10:00:10Z", {"type": "text", "text": "done"}),
            {"type": "user", "timestamp": "2026-11-25T10:01:00Z", "message": {"content": "thanks"}},
            assistant("2026-11-25T10:01:05Z", {"type": "text", "text": "ok"})])
        stamps = ["2026-11-25T09:59:59Z", "2026-11-25T10:00:30Z", "2026-11-25T10:00:40Z", "2026-11-25T10:02:00Z"]
        with patch.object(pilot, "_now", side_effect=stamps):
            self.cli("start", "--path", str(self.path), "--ticket", "redraw", "--arm", "bdl")
            self.cli("deliver", "--path", str(self.path))
            self.cli("accept", "--path", str(self.path), "--decision", "accepted")
            self.cli("agent-log", "--path", str(self.path), "--log", str(log))
        self.cli("agent-log", "--path", str(self.path), "--log", str(log))
        report = pilot.summary(self.path)
        self.assertEqual(sum(e["kind"] == "agent_log" for e in report["events"]), 1)
        agent = report["agent"]
        self.assertEqual((agent["agent_seconds"], agent["prompts"], agent["model_responses"]), (10, 1, 3))
        self.assertEqual(agent["tokens"], {"input_tokens": 300, "cached_input_tokens": 270, "output_tokens": 9})
        self.assertEqual(agent["tool_calls"], {"search": 1, "bdl": 1})
        self.assertEqual(agent["tool_output_chars"], {"search": 5})
        late = pilot.agent_log([str(log)], since="2026-11-25T10:00:01Z", until="2026-11-25T10:00:30Z")
        self.assertEqual((late["agent_seconds"], late["prompts"]), (9, 1))
        straddle = pilot.agent_log([str(log)], since="2026-11-25T10:00:02.500Z", until="2026-11-25T10:00:04Z")
        self.assertEqual((straddle["tool_calls"], straddle["tool_output_chars"]), ({}, {"search": 5}))


if __name__ == "__main__": unittest.main()
