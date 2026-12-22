from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mrp import __version__
from mrp.cli.main import main
from tests.v2.helpers import SRC, parse_stdout, run_cli, run_python_snippet


class CliEnvelopeSubprocessTests(unittest.TestCase):
    def test_version_subprocess_success_envelope(self) -> None:
        completed = run_cli("--version")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        envelope = parse_stdout(completed)
        self.assertEqual(
            list(envelope),
            ["ok", "command", "project", "state_revision", "result", "warnings", "next_actions"],
        )
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["command"], "version")
        self.assertIsNone(envelope["project"])
        self.assertIsNone(envelope["state_revision"])
        self.assertEqual(envelope["result"], {"version": __version__})
        self.assertEqual(envelope["warnings"], [])
        self.assertEqual(envelope["next_actions"], [])
        self.assertEqual(completed.stderr, "")

    def test_doctor_subprocess_envelope_contract(self) -> None:
        completed = run_cli("doctor")
        envelope = parse_stdout(completed)
        self.assertIn(completed.returncode, (0, 6))
        self.assertNotIn("Traceback", completed.stdout)
        self.assertNotIn("Traceback", completed.stderr)
        if completed.returncode == 0:
            self.assertTrue(envelope["ok"])
            self.assertEqual(envelope["command"], "doctor")
            result = envelope["result"]
            self.assertTrue(result["ok"])
            self.assertTrue(result["release_ready"])
            self.assertEqual(
                result["commands"],
                [
                    "doctor",
                    "init",
                    "resume",
                    "validate",
                    "gate",
                    "unknown",
                    "plan",
                    "mode",
                    "inspect",
                    "track",
                    "quality",
                    "simulate",
                    "analyze",
                    "forecast",
                    "review",
                    "report",
                    "render",
                    "layout-check",
                    "finalize",
                    "fixture",
                ],
            )
            self.assertEqual(result["resources"]["categories"], ["schemas", "assets", "templates"])
            self.assertIn("pandoc", result["dependencies"]["external"])
            self.assertIn("libreoffice", result["dependencies"]["external"])
            self.assertIn("pymupdf", result["dependencies"]["external"])
            self.assertEqual(result["write_permission"]["writable"], True)
        else:
            self.assertFalse(envelope["ok"])
            self.assertEqual(envelope["error"]["code"], "DEPENDENCY_MISSING")
            self.assertTrue(envelope["error"]["fix"])

    def test_doctor_missing_pandoc_exits_6(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env = os.environ.copy()
            env["PATH"] = directory
            env.pop("MRP_PANDOC", None)
            completed = run_cli("doctor", env=env)
        self.assertEqual(completed.returncode, 6, completed.stdout + completed.stderr)
        envelope = parse_stdout(completed)
        self.assertFalse(envelope["ok"])
        error = envelope["error"]
        self.assertEqual(error["code"], "DEPENDENCY_MISSING")
        self.assertIn("pandoc", json.dumps(error, ensure_ascii=False).lower())
        self.assertTrue(error["object"])
        self.assertTrue(error["reason"])
        self.assertTrue(error["fix"])
        self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_invalid_argument_and_missing_command_exit_2(self) -> None:
        bad_flag = run_cli("doctor", "--bogus")
        self.assertEqual(bad_flag.returncode, 2)
        envelope = parse_stdout(bad_flag)
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["error"]["code"], "INVALID_ARGUMENT")
        self.assertEqual(envelope["error"]["object"], "cli")
        self.assertTrue(envelope["error"]["reason"])
        self.assertTrue(envelope["error"]["fix"])
        self.assertNotIn("Traceback", bad_flag.stdout + bad_flag.stderr)

        missing = run_cli()
        self.assertEqual(missing.returncode, 2)
        missing_envelope = parse_stdout(missing)
        self.assertFalse(missing_envelope["ok"])
        self.assertEqual(missing_envelope["error"]["code"], "INVALID_ARGUMENT")
        self.assertEqual(missing_envelope["error"]["object"], "command")
        self.assertNotIn("Traceback", missing.stdout + missing.stderr)

        unknown = run_cli("not-a-command")
        self.assertEqual(unknown.returncode, 2)
        self.assertEqual(parse_stdout(unknown)["error"]["code"], "INVALID_ARGUMENT")

    def test_internal_exception_exits_1_with_log_path(self) -> None:
        code = "\n".join(
            [
                "import sys",
                f"sys.path.insert(0, {str(SRC)!r})",
                "from unittest import mock",
                "from mrp.cli.main import main",
                "import mrp.cli.commands.doctor as doctor_command",
                "",
                "def boom(*args, **kwargs):",
                "    raise RuntimeError('boom')",
                "",
                "with mock.patch.object(doctor_command, 'run_doctor', boom):",
                "    raise SystemExit(main(['doctor']))",
            ]
        )
        completed = run_python_snippet(code)
        self.assertEqual(completed.returncode, 1, completed.stderr)
        envelope = parse_stdout(completed)
        self.assertFalse(envelope["ok"])
        error = envelope["error"]
        self.assertEqual(error["code"], "INTERNAL_ERROR")
        self.assertEqual(error["object"], "cli")
        self.assertNotIn("Traceback", completed.stdout)
        log_path = error["details"]["log_path"]
        self.assertTrue(log_path)
        path = Path(log_path)
        self.assertTrue(path.is_file())
        body = path.read_text(encoding="utf-8")
        self.assertIn("Traceback", body)
        self.assertIn("RuntimeError: boom", body)
        self.assertIn("internal error log", completed.stderr)
        self.assertIn(str(path), completed.stderr)
        self.assertFalse(path.resolve().is_relative_to(Path(__file__).resolve().parents[2]))
        path.unlink(missing_ok=True)

    def test_keyboard_interrupt_exits_130(self) -> None:
        code = "\n".join(
            [
                "import sys",
                f"sys.path.insert(0, {str(SRC)!r})",
                "from unittest import mock",
                "from mrp.cli.main import main",
                "import mrp.cli.commands.doctor as doctor_command",
                "",
                "def interrupt(*args, **kwargs):",
                "    raise KeyboardInterrupt",
                "",
                "with mock.patch.object(doctor_command, 'run_doctor', interrupt):",
                "    raise SystemExit(main(['doctor']))",
            ]
        )
        completed = run_python_snippet(code)
        self.assertEqual(completed.returncode, 130, completed.stderr)
        envelope = parse_stdout(completed)
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["error"]["code"], "INTERRUPTED")
        self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_format_text_keeps_json_stdout_and_exit_code(self) -> None:
        version = run_cli("--format", "text", "--version")
        self.assertEqual(version.returncode, 0)
        self.assertTrue(parse_stdout(version)["ok"])
        self.assertIn("OK version", version.stderr)
        self.assertIn(__version__, version.stderr)

        with tempfile.TemporaryDirectory() as directory:
            env = os.environ.copy()
            env["PATH"] = directory
            env.pop("MRP_PANDOC", None)
            doctor_text = run_cli("doctor", "--format", "text", env=env)
        self.assertEqual(doctor_text.returncode, 6)
        self.assertEqual(parse_stdout(doctor_text)["error"]["code"], "DEPENDENCY_MISSING")
        self.assertIn("ERROR [DEPENDENCY_MISSING]", doctor_text.stderr)

    def test_module_entrypoint_version(self) -> None:
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(SRC) + (os.pathsep + existing if existing else "")
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "mrp", "--version"],
            cwd=str(Path(__file__).resolve().parents[2]),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        envelope = parse_stdout(completed)
        self.assertEqual(envelope["command"], "version")
        self.assertEqual(envelope["result"]["version"], __version__)

    def test_main_in_process_version_and_text_output(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        code = main(["--version"], stdout=out, stderr=err)
        self.assertEqual(code, 0)
        envelope = json.loads(out.getvalue())
        self.assertEqual(envelope["command"], "version")
        self.assertEqual(err.getvalue(), "")

        text_out = io.StringIO()
        text_err = io.StringIO()
        code = main(["--format", "text", "--version"], stdout=text_out, stderr=text_err)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(text_out.getvalue())["ok"])
        self.assertIn("OK version", text_err.getvalue())

    def test_doctor_dir_option_is_reported_in_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            completed = run_cli("doctor", "--dir", directory)
            envelope = parse_stdout(completed)
            if completed.returncode == 0:
                self.assertEqual(envelope["project"], directory)
                permission = envelope["result"]["write_permission"]
                self.assertEqual(Path(permission["path"]), Path(directory).resolve())
            else:
                self.assertEqual(completed.returncode, 6)
                self.assertEqual(envelope["error"]["code"], "DEPENDENCY_MISSING")


if __name__ == "__main__":
    unittest.main()
