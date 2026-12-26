"""Exercise the public CLI entry point with local synthetic data only."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from compile_file import main
from prompt_adapter import compile_prompt


class FileCLI(unittest.TestCase):
    def run_input(self, path):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([str(path)])
        return code, out.getvalue(), err.getvalue()

    def test_wrapper_and_raw(self):
        path = Path(__file__).with_name("fixtures") / "C01.json"
        request = json.loads(path.read_text("utf-8"))["request"]
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw.json"
            raw.write_text(json.dumps(request), encoding="utf-8-sig")
            for candidate in (path, raw):
                code, text, _ = self.run_input(candidate)
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(text), compile_prompt(request))

    def test_blocked_and_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.json"
            path.write_text("{}", encoding="utf-8")
            code, text, _ = self.run_input(path)
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(text)["state"], "blocked")
            for candidate in (path, path.with_suffix(".missing")):
                path.write_text("{", encoding="utf-8")
                code, text, err = self.run_input(candidate)
                self.assertEqual((code, text), (2, ""))
                self.assertTrue(err)
