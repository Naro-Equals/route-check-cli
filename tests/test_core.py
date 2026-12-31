import csv
import tempfile
import unittest
from pathlib import Path

from route_check.core import (
    ManifestError,
    sanitize_cell,
    validate_file,
    write_csv_report,
)

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "sample"
HEADER = "order_id,route_id,latitude,longitude,window_start,window_end\n"
GOOD_ROW = "PED-1,RUTA-A,19.43,-99.13,09:00,11:00\n"


def write_tmp(test: unittest.TestCase, name: str, content: str) -> Path:
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    path = Path(tmp.name) / name
    path.write_text(content, encoding="utf-8")
    return path


class ValidateSampleTests(unittest.TestCase):
    def test_valid_csv_sample(self):
        result = validate_file(SAMPLE / "manifest-valid.csv")
        self.assertTrue(result.ok)
        self.assertEqual(result.valid_count, 4)
        self.assertEqual(result.valid_records[0]["order_id"], "PED-1001")
        self.assertEqual(result.valid_records[0]["latitude"], 19.4326)

    def test_valid_xlsx_sample(self):
        result = validate_file(SAMPLE / "manifest-valid.xlsx")
        self.assertTrue(result.ok)
        self.assertEqual(result.valid_count, 4)

    def test_error_sample_detects_each_problem(self):
        result = validate_file(SAMPLE / "manifest-with-errors.csv")
        self.assertFalse(result.ok)
        self.assertEqual(result.valid_count, 1)
        codes = {issue.code for issue in result.issues}
        self.assertTrue(
            {"duplicate", "out_of_range", "impossible_window", "null_island",
             "window_too_short", "window_too_long", "duplicate_stop",
             "missing"} <= codes,
            codes,
        )


class ValidationRuleTests(unittest.TestCase):
    def validate(self, body: str):
        return validate_file(write_tmp(self, "m.csv", HEADER + body))

    def test_duplicate_order_id_rejects_second_only(self):
        result = self.validate(GOOD_ROW + GOOD_ROW)
        self.assertEqual((result.valid_count, result.rejected_count), (1, 1))
        self.assertEqual(result.issues[0].code, "duplicate")

    def test_invalid_coordinates(self):
        result = self.validate("PED-1,RUTA-A,91,-181,09:00,11:00\n")
        self.assertEqual(result.rejected_count, 1)
        self.assertEqual({i.field for i in result.issues},
                         {"latitude", "longitude"})

    def test_non_numeric_coordinate_and_bool_like_text(self):
        result = self.validate("PED-1,RUTA-A,norte,-99.13,09:00,11:00\n")
        self.assertEqual(result.issues[0].code, "invalid_number")

    def test_impossible_and_short_and_long_windows(self):
        inverted = self.validate("PED-1,RUTA-A,19.4,-99.1,11:00,09:00\n")
        self.assertEqual(inverted.issues[0].code, "impossible_window")
        short = self.validate("PED-1,RUTA-A,19.4,-99.1,09:00,09:05\n")
        self.assertEqual(short.issues[0].code, "window_too_short")
        long = self.validate("PED-1,RUTA-A,19.4,-99.1,06:00,20:00\n")
        self.assertEqual(long.issues[0].code, "window_too_long")

    def test_iso_datetime_window_ok(self):
        result = self.validate(
            "PED-1,RUTA-A,19.4,-99.1,2026-12-31T09:00,2026-12-31T11:00\n")
        self.assertTrue(result.ok)

    def test_spanish_aliases_and_semicolon_delimiter(self):
        path = write_tmp(
            self, "m.csv",
            "pedido_id;ruta;latitud;longitud;ventana_inicio;ventana_fin\n"
            "PED-1;RUTA-A;19.4;-99.1;09:00;11:00\n")
        self.assertTrue(validate_file(path).ok)

    def test_bad_id_and_missing_fields(self):
        result = self.validate("PED 1,,19.4,-99.1,09:00,11:00\n")
        codes = {i.code for i in result.issues}
        self.assertIn("invalid_id", codes)
        self.assertIn("missing", codes)


class FileGuardTests(unittest.TestCase):
    def test_missing_file_is_manifest_error(self):
        with self.assertRaises(ManifestError):
            validate_file(SAMPLE / "no-existe.csv")

    def test_unsupported_extension(self):
        path = write_tmp(self, "m.txt", HEADER + GOOD_ROW)
        with self.assertRaises(ManifestError):
            validate_file(path)

    def test_size_limit(self):
        path = write_tmp(self, "m.csv", HEADER + GOOD_ROW)
        with self.assertRaises(ManifestError):
            validate_file(path, max_size_mb=0.000001)

    def test_missing_required_columns(self):
        path = write_tmp(self, "m.csv", "order_id,route_id\nPED-1,RUTA-A\n")
        with self.assertRaises(ManifestError):
            validate_file(path)

    def test_fake_xlsx_rejected_by_magic_bytes(self):
        path = write_tmp(self, "m.xlsx", HEADER + GOOD_ROW)
        with self.assertRaises(ManifestError):
            validate_file(path)

    def test_no_data_rows(self):
        path = write_tmp(self, "m.csv", HEADER)
        with self.assertRaises(ManifestError):
            validate_file(path)


class FormulaInjectionTests(unittest.TestCase):
    def test_dangerous_prefixes_neutralized(self):
        for value in ("=2+2", "+cmd", "-cmd", "@SUM(A1:A2)", "  =2+2",
                      "\t=2+2"):
            self.assertTrue(sanitize_cell(value).startswith("'"), value)

    def test_plain_text_and_numbers_untouched(self):
        self.assertEqual(sanitize_cell("Calle Ejemplo 123"),
                         "Calle Ejemplo 123")
        self.assertEqual(sanitize_cell("-99.1332"), "-99.1332")
        self.assertEqual(sanitize_cell(-99.1332), -99.1332)
        self.assertEqual(sanitize_cell(""), "")

    def test_csv_report_is_neutralized(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "reporte.csv"
            write_csv_report(report, ["order_id", "notes"],
                             [{"order_id": "PED-1", "notes": "=2+2"}])
            with open(report, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]["notes"], "'=2+2")


if __name__ == "__main__":
    unittest.main()
