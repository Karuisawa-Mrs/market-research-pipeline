from __future__ import annotations

import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mrp import __version__
from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import doctor
from mrp.resources import resource_inventory


def _available_checks() -> dict[str, dict]:
    return {
        "check_python": {
            "ok": True,
            "version": "3.14.0",
            "executable": "python",
            "minimum": "3.11",
            "failures": [],
        },
        "check_core_dependencies": {
            "ok": True,
            "packages": {
                "jsonschema": {"module": "jsonschema", "available": True, "version": "4.0"}
            },
            "failures": [],
        },
        "check_pandoc": {"ok": True, "path": "pandoc", "version": "3.10", "failures": []},
        "check_libreoffice": {"ok": True, "path": "soffice", "version": None, "failures": []},
        "check_pymupdf": {"ok": True, "module": "fitz", "version": "1.0", "failures": []},
        "check_pyreadstat": {
            "ok": True,
            "available": True,
            "version": "1.0",
            "warnings": [],
            "failures": [],
        },
        "check_write_permission": {
            "ok": True,
            "path": "target",
            "checked_path": "target",
            "writable": True,
            "failures": [],
        },
        "check_resources": {
            "ok": True,
            "package": "mrp.resources",
            "count": 19,
            "sha256": "4105e64aaf369403d2ac2b9c613f217f66a619cb4620d6305376a16813b6f7df",
            "categories": ["schemas", "assets", "templates"],
            "failures": [],
        },
    }


@contextmanager
def _patched_checks(**overrides: dict):
    values = {**_available_checks(), **overrides}
    patches = {
        name: mock.Mock(return_value=value)
        for name, value in values.items()
    }
    with mock.patch.multiple(doctor, **patches):
        yield


def _missing_pandoc() -> dict:
    with mock.patch.dict(os.environ, {"MRP_PANDOC": ""}):
        return doctor.check_pandoc(which=lambda name: None)


def _missing_libreoffice() -> dict:
    with (
        mock.patch.dict(os.environ, {"MRP_SOFFICE": ""}),
        mock.patch.object(doctor, "_libreoffice_candidates", return_value=[]),
    ):
        return doctor.check_libreoffice(which=lambda name: None)


def _missing_pymupdf() -> dict:
    with (
        mock.patch.object(doctor, "_module_available", return_value=False),
        mock.patch.object(doctor, "_metadata_version", return_value=None),
    ):
        return doctor.check_pymupdf()


class DoctorCheckTests(unittest.TestCase):
    def test_check_pandoc_parses_version_and_reports_failures(self) -> None:
        ok = doctor.check_pandoc(
            which=lambda name: "C:/tools/pandoc.exe",
            runner=lambda *args, **kwargs: SimpleNamespace(
                returncode=0, stdout="pandoc 3.10\nFeatures: +server\n", stderr=""
            ),
        )
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["path"], "C:/tools/pandoc.exe")
        self.assertEqual(ok["version"], "3.10")
        self.assertEqual(ok["failures"], [])

        with mock.patch.dict(os.environ, {"MRP_PANDOC": ""}):
            missing = doctor.check_pandoc(which=lambda name: None)
        self.assertFalse(missing["ok"])
        failure = missing["failures"][0]
        self.assertEqual(failure["name"], "pandoc")
        self.assertEqual(failure["object"], "dependency:pandoc")
        self.assertEqual(failure["error_code"], "DEPENDENCY_MISSING")
        self.assertTrue(failure["fix"])

        old = doctor.check_pandoc(
            which=lambda name: "pandoc",
            runner=lambda *args, **kwargs: SimpleNamespace(
                returncode=0, stdout="pandoc 2.19.2\n", stderr=""
            ),
        )
        self.assertFalse(old["ok"])
        self.assertIn(">= 3.1", old["failures"][0]["reason"])

        failed = doctor.check_pandoc(
            which=lambda name: "pandoc",
            runner=lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="boom"),
        )
        self.assertFalse(failed["ok"])
        self.assertIn("boom", failed["failures"][0]["reason"])

        def raise_oserror(*args, **kwargs):
            raise OSError("no exec")

        raised = doctor.check_pandoc(which=lambda name: "pandoc", runner=raise_oserror)
        self.assertFalse(raised["ok"])
        self.assertIn("执行 Pandoc 版本检查失败", raised["failures"][0]["reason"])

    def test_check_libreoffice_and_pymupdf_availability(self) -> None:
        with mock.patch.dict(os.environ, {"MRP_SOFFICE": ""}):
            available = doctor.check_libreoffice(
                which=lambda name: "soffice" if name == "soffice" else None
            )
        self.assertTrue(available["ok"])
        self.assertEqual(available["path"], "soffice")
        missing_lo = _missing_libreoffice()
        self.assertFalse(missing_lo["ok"])
        self.assertEqual(missing_lo["failures"][0]["object"], "dependency:libreoffice")
        self.assertIn("可生成草稿，layout-check/finalize 不可用", missing_lo["failures"][0]["reason"])

        with mock.patch.object(doctor, "_module_available", return_value=True):
            pymupdf = doctor.check_pymupdf()
        self.assertTrue(pymupdf["ok"])
        self.assertEqual(pymupdf["module"], "fitz")
        missing_pdf = _missing_pymupdf()
        self.assertFalse(missing_pdf["ok"])
        self.assertEqual(missing_pdf["failures"][0]["object"], "dependency:pymupdf")

    def test_check_write_permission_probe_and_failures(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            ok = doctor.check_write_permission(tmp)
            self.assertTrue(ok["ok"])
            self.assertTrue(ok["writable"])
            self.assertEqual(Path(ok["checked_path"]), tmp.resolve())
            self.assertEqual(list(tmp.glob(".mrp-doctor-*")), [])

            nested = tmp / "new" / "nested"
            pending = doctor.check_write_permission(nested)
            self.assertTrue(pending["ok"])
            self.assertEqual(Path(pending["path"]), nested.resolve())
            self.assertFalse(nested.exists())

            with mock.patch.object(doctor, "_probe_write", side_effect=PermissionError("denied")):
                denied = doctor.check_write_permission(tmp)
            self.assertFalse(denied["ok"])
            self.assertFalse(denied["writable"])
            self.assertEqual(denied["failures"][0]["error_code"], "PERMISSION_DENIED")
            self.assertTrue(denied["failures"][0]["object"].startswith("path:"))

            target_file = tmp / "not-a-dir.txt"
            target_file.write_text("x", encoding="utf-8")
            not_dir = doctor.check_write_permission(target_file)
            self.assertFalse(not_dir["ok"])
            self.assertEqual(not_dir["failures"][0]["error_code"], "INVALID_ARGUMENT")

    def test_check_resources_reports_package_inventory(self) -> None:
        inventory = resource_inventory()
        result = doctor.check_resources()
        self.assertTrue(result["ok"])
        self.assertEqual(result["package"], "mrp.resources")
        self.assertEqual(result["count"], 19)
        self.assertEqual(result["count"], inventory["count"])
        self.assertEqual(result["sha256"], inventory["sha256"])
        self.assertEqual(result["categories"], ["schemas", "assets", "templates"])
        self.assertEqual(
            {entry["path"].split("/", 1)[0] for entry in inventory["entries"]},
            set(result["categories"]),
        )
        error = MrpError(
            ErrorCode.RESOURCE_MISSING,
            object="mrp.resources/schemas",
            reason="资源损坏",
            fix=["重新安装"],
        )
        with mock.patch.object(doctor, "resource_inventory", side_effect=error):
            broken = doctor.check_resources()
        self.assertFalse(broken["ok"])
        self.assertEqual(broken["failures"][0]["error_code"], "RESOURCE_MISSING")
        self.assertEqual(broken["failures"][0]["object"], "mrp.resources/schemas")

    def test_python_and_core_dependencies_are_reported(self) -> None:
        python_check = doctor.check_python()
        self.assertIn("version", python_check)
        self.assertEqual(python_check["ok"], sys.version_info >= (3, 11))
        core = doctor.check_core_dependencies()
        self.assertEqual(
            set(core["packages"]),
            {distribution for distribution, _ in doctor.CORE_DEPENDENCIES},
        )
        self.assertIn("seaborn", core["packages"])
        for package in core["packages"].values():
            self.assertIn("available", package)
        self.assertEqual(core["ok"], all(item["available"] for item in core["packages"].values()))
        self.assertEqual(doctor._version_tuple("pandoc 3.10"), (3, 10))
        self.assertEqual(doctor._version_tuple("3.1.2"), (3, 1, 2))
        self.assertIsNone(doctor._version_tuple("no version"))


class DoctorReportTests(unittest.TestCase):
    def test_collect_doctor_report_success(self) -> None:
        with _patched_checks():
            report = doctor.collect_doctor_report(commands=["doctor"])
            self.assertTrue(report["ok"])
            self.assertTrue(report["release_ready"])
            self.assertTrue(report["draft_ready"])
            self.assertEqual(report["runtime_version"], __version__)
            self.assertEqual(report["commands"], ["doctor"])
            self.assertEqual(report["failures"], [])
            self.assertEqual(report["warnings"], [])
            self.assertEqual(report["notes"], [])
            self.assertIn("core", report["dependencies"])
            self.assertIn("pandoc", report["dependencies"]["external"])
            self.assertEqual(report["resources"]["count"], 19)
            returned = doctor.run_doctor(commands=["doctor"])
            self.assertTrue(returned["ok"])

    def test_missing_pandoc_raises_dependency_error_exit_6(self) -> None:
        pandoc_missing = _missing_pandoc()
        with _patched_checks(check_pandoc=pandoc_missing):
            report = doctor.collect_doctor_report()
            self.assertFalse(report["ok"])
            self.assertFalse(report["release_ready"])
            self.assertFalse(report["draft_ready"])
            self.assertEqual(report["failures"][0]["name"], "pandoc")
            with self.assertRaises(MrpError) as raised:
                doctor.run_doctor()
        error = raised.exception
        self.assertEqual(error.code, "DEPENDENCY_MISSING")
        self.assertEqual(error.exit_code, 6)
        self.assertEqual(error.object, "dependency:pandoc")
        self.assertIn("Pandoc", error.reason)
        self.assertTrue(error.fix)
        self.assertEqual(error.next_command, "mrp doctor")
        self.assertEqual(error.details["failures"][0]["name"], "pandoc")

    def test_missing_release_only_dependencies_keep_draft_ready(self) -> None:
        libreoffice_missing = _missing_libreoffice()
        pymupdf_missing = _missing_pymupdf()
        with _patched_checks(
            check_libreoffice=libreoffice_missing,
            check_pymupdf=pymupdf_missing,
        ):
            report = doctor.collect_doctor_report()
            self.assertFalse(report["ok"])
            self.assertFalse(report["release_ready"])
            self.assertTrue(report["draft_ready"])
            self.assertIn("可生成草稿，layout-check/finalize 不可用", report["notes"][0])
            self.assertEqual(
                {failure["name"] for failure in report["failures"]},
                {"libreoffice", "pymupdf"},
            )
            with self.assertRaises(MrpError) as raised:
                doctor.run_doctor()
        error = raised.exception
        self.assertEqual(error.code, "DEPENDENCY_MISSING")
        self.assertEqual(error.exit_code, 6)
        self.assertEqual(error.object, "doctor")
        self.assertIn("可生成草稿，layout-check/finalize 不可用", error.reason)

    def test_optional_pyreadstat_is_warning_not_failure(self) -> None:
        pyreadstat_missing = {
            "ok": False,
            "available": False,
            "version": None,
            "warnings": ["未安装可选依赖 pyreadstat：读取 SPSS/SAV 文件时不可用"],
            "failures": [],
        }
        with _patched_checks(check_pyreadstat=pyreadstat_missing):
            report = doctor.collect_doctor_report(commands=["doctor"])
            self.assertTrue(report["ok"])
            self.assertEqual(report["failures"], [])
            self.assertEqual(report["warnings"], pyreadstat_missing["warnings"])
            self.assertTrue(doctor.run_doctor()["ok"])

    def test_write_permission_failure_uses_permission_denied(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(
                doctor, "_probe_write", side_effect=PermissionError("denied")
            ):
                write_failure = doctor.check_write_permission(Path(directory))
        with _patched_checks(check_write_permission=write_failure):
            report = doctor.collect_doctor_report()
            self.assertFalse(report["ok"])
            self.assertFalse(report["draft_ready"])
            self.assertEqual(report["failures"][0]["error_code"], "PERMISSION_DENIED")
            with self.assertRaises(MrpError) as raised:
                doctor.run_doctor()
        error = raised.exception
        self.assertEqual(error.code, "PERMISSION_DENIED")
        self.assertEqual(error.exit_code, 6)
        self.assertTrue(error.object.startswith("path:"))

    def test_resources_failure_raises_resource_missing(self) -> None:
        failure = doctor._failure(
            "resources",
            "mrp.resources/schemas",
            "资源损坏",
            ["重新安装"],
            error_code="RESOURCE_MISSING",
        )
        resources_failure = {
            "ok": False,
            "package": "mrp.resources",
            "count": None,
            "sha256": None,
            "categories": ["schemas", "assets", "templates"],
            "failures": [failure],
        }
        with _patched_checks(check_resources=resources_failure):
            report = doctor.collect_doctor_report()
            self.assertFalse(report["ok"])
            with self.assertRaises(MrpError) as raised:
                doctor.run_doctor()
        self.assertEqual(raised.exception.code, "RESOURCE_MISSING")
        self.assertEqual(raised.exception.exit_code, 6)


if __name__ == "__main__":
    unittest.main()
