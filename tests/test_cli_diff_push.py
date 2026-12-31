import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from route_check.cli import main
from route_check.client import check_api_url, push_records
from route_check.core import ManifestError, validate_file
from route_check.diffing import diff_results

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "sample"
VALID = str(SAMPLE / "manifest-valid.csv")
ERRORS = str(SAMPLE / "manifest-with-errors.csv")
CUT_A = str(SAMPLE / "manifest-cut-a.csv")
CUT_B = str(SAMPLE / "manifest-cut-b.csv")


def run_cli(argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env or {}, clear=False):
        # Sin API_URL/API_TOKEN salvo que la prueba los pase a propósito.
        if not env or "API_URL" not in env:
            os.environ.pop("API_URL", None)
        if not env or "API_TOKEN" not in env:
            os.environ.pop("API_TOKEN", None)
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
    return code, out.getvalue(), err.getvalue()


class CliExitCodeTests(unittest.TestCase):
    def test_validate_ok_exit_0(self):
        code, out, _ = run_cli(["validate", VALID])
        self.assertEqual(code, 0)
        self.assertIn("Válidas: 4", out)

    def test_validate_rejected_exit_1(self):
        code, out, _ = run_cli(["validate", ERRORS])
        self.assertEqual(code, 1)
        self.assertIn("Rechazadas: 6", out)

    def test_validate_missing_file_exit_2(self):
        code, _, err = run_cli(["validate", str(SAMPLE / "no.csv")])
        self.assertEqual(code, 2)
        self.assertIn("Error:", err)

    def test_validate_json(self):
        code, out, _ = run_cli(["validate", ERRORS, "--json"])
        payload = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(payload["valid_count"], 1)
        self.assertEqual(payload["rejected_count"], 6)
        self.assertTrue(payload["issues"])

    def test_validate_report_csv_neutralizes_formulas(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "rechazadas.csv"
            code, _, _ = run_cli(
                ["validate", ERRORS, "--report-csv", str(report)])
            self.assertEqual(code, 1)
            text = report.read_text(encoding="utf-8")
            self.assertIn("'=2+2", text)
            self.assertIn("'=HYPERLINK", text)
            self.assertNotIn(",=2+2", text)


class DiffTests(unittest.TestCase):
    def test_diff_samples(self):
        diff = diff_results(validate_file(CUT_A), validate_file(CUT_B))
        self.assertEqual([r["order_id"] for r in diff.added], ["PED-1004"])
        self.assertEqual([r["order_id"] for r in diff.removed], ["PED-1003"])
        self.assertEqual([c["order_id"] for c in diff.changed], ["PED-1002"])
        self.assertEqual(diff.unchanged_count, 1)
        changes = diff.changed[0]["changes"]
        self.assertEqual(changes["window_start"],
                         {"old": "10:00", "new": "10:30"})

    def test_diff_cli_exit_1_with_differences_0_without(self):
        code, out, _ = run_cli(["diff", CUT_A, CUT_B])
        self.assertEqual(code, 1)
        self.assertIn("Añadidas: 1", out)
        code, _, _ = run_cli(["diff", CUT_A, CUT_A])
        self.assertEqual(code, 0)

    def test_diff_json(self):
        code, out, _ = run_cli(["diff", CUT_A, CUT_B, "--json"])
        payload = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(payload["unchanged_count"], 1)


class FakeResponse:
    status = 201

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=-1):
        return json.dumps({"accepted": 4}).encode()


class PushTests(unittest.TestCase):
    def test_push_json_reports_without_sending_or_env(self):
        with mock.patch("route_check.cli.push_records") as sender:
            code, out, _ = run_cli(["push", VALID, "--json"])
        self.assertEqual(code, 0)
        sender.assert_not_called()
        payload = json.loads(out)
        self.assertFalse(payload["sent"])
        self.assertEqual(len(payload["records"]), 4)

    def test_push_dry_run_sends_nothing(self):
        with mock.patch("route_check.cli.push_records") as sender:
            code, out, _ = run_cli(["push", VALID, "--dry-run"])
        self.assertEqual(code, 0)
        sender.assert_not_called()
        self.assertIn("dry-run", out)

    def test_push_without_env_exit_2(self):
        code, _, err = run_cli(["push", VALID])
        self.assertEqual(code, 2)
        self.assertIn("API_URL", err)

    def test_push_sends_only_clean_records_exit_1_if_rejected(self):
        with mock.patch("route_check.cli.push_records",
                        return_value={"status": 201, "sent_count": 1}) as sender:
            code, out, _ = run_cli(
                ["push", ERRORS],
                env={"API_URL": "https://dispatch.example.com/import",
                     "API_TOKEN": "token-de-prueba"})
        self.assertEqual(code, 1)  # hubo rechazadas aunque el envío fue bien
        sent_records = sender.call_args.args[2]
        self.assertEqual([r["order_id"] for r in sent_records], ["PED-2001"])
        self.assertNotIn("token-de-prueba", out)

    def test_push_records_http_shape_and_bearer(self):
        captured = {}

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["auth"] = request.get_header("Authorization")
            captured["body"] = json.loads(request.data)
            captured["timeout"] = timeout
            return FakeResponse()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            summary = push_records("https://dispatch.example.com/import",
                                   "secreto", [{"order_id": "PED-1"}])
        self.assertEqual(summary["status"], 201)
        self.assertEqual(captured["auth"], "Bearer secreto")
        self.assertEqual(captured["body"]["records"][0]["order_id"], "PED-1")

    def test_api_url_guards(self):
        self.assertEqual(check_api_url("http://localhost:8000/import"),
                         "http://localhost:8000/import")
        for bad in ("http://dispatch.example.com/import",  # http remoto
                    "ftp://dispatch.example.com/import",
                    "https://user:pass@dispatch.example.com/import",
                    "dispatch.example.com/import"):
            with self.assertRaises(ManifestError, msg=bad):
                check_api_url(bad)


if __name__ == "__main__":
    unittest.main()
