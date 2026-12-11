import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from biodataledger import pilot, pilot_report


class PilotReviewTests(unittest.TestCase):
    def test_offline_report_keeps_open_tickets_and_does_not_replace_files(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            root = Path(folder)
            opened, closed = root / "a.json", root / "b.json"
            pilot.main(["start", "--path", str(opened), "--ticket", "<open>"])
            pilot.main(["start", "--path", str(closed), "--ticket", "completed"])
            pilot.main(["deliver", "--path", str(closed), "--evidence", "sensitive-path"])
            pilot.main(["accept", "--path", str(closed), "--decision", "accepted"])
            dest = root / "review.html"
            pilot_report.main([str(opened), str(closed), "--out", str(dest)])
            page = dest.read_text()
            self.assertIn("&lt;open&gt;", page)
            self.assertIn("completed", page)
            self.assertIn("accepted", page)
            self.assertNotIn("sensitive-path", page)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                pilot_report.main([str(closed), "--out", str(dest)])
            self.assertEqual(dest.read_text(), page)

    def test_paired_comparison_shows_net_agent_change(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            root = Path(folder)
            reading = {"agent_seconds": 200, "prompts": 1, "model_responses": 4,
                       "tokens": {"input_tokens": 900, "output_tokens": 100},
                       "tool_calls": {"search": 8, "read": 2}, "tool_output_chars": {}}
            for arm, scale in (("baseline", 1), ("bdl", 0.5)):
                path = root / f"{arm}.json"
                pilot.main(["start", "--path", str(path), "--ticket", arm, "--arm", arm, "--pair", "redraw"])
                pilot.main(["deliver", "--path", str(path)])
                pilot._mutate(path, lambda t: t["events"].append(pilot._event("agent_log", **dict(
                    reading, agent_seconds=200 * scale, tool_calls={"search": 8 * scale, "bdl": 1}))))
            page = pilot_report.render([root / "baseline.json", root / "bdl.json"])
            idle = root / "idle.json"
            pilot.main(["start", "--path", str(idle), "--ticket", "idle"])
            pilot._mutate(idle, lambda t: t["events"].append(pilot._event(
                "agent_log", **dict(reading, tokens={}, tool_calls={}))))
            self.assertIn("<td>idle</td>", pilot_report.render([idle]))
            self.assertIn("<td>redraw</td><td>Agent time</td><td>3m 20s</td><td>1m 40s</td><td>-50%</td>", page)
            self.assertIn("<td>Tokens in + out</td><td>1,000</td><td>1,000</td><td>+0%</td>", page)
