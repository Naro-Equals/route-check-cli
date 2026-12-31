"""Genera data/sample/manifest-valid.xlsx desde el CSV válido de muestra.

Uso:  python scripts/make_sample_xlsx.py
Datos 100 % sintéticos; sirve para que la muestra .xlsx sea reproducible.
"""

from __future__ import annotations

import csv
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "sample" / "manifest-valid.csv"
TARGET = ROOT / "data" / "sample" / "manifest-valid.xlsx"
NUMERIC = {"latitude", "longitude", "weight_kg", "stop_sequence"}


def main() -> None:
    with open(SOURCE, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    headers = list(rows[0].keys())
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "manifiesto"
    sheet.append(headers)
    for row in rows:
        values = []
        for header in headers:
            value = row[header]
            if header in NUMERIC and value:
                number = float(value)
                values.append(int(number) if number.is_integer()
                              and header == "stop_sequence" else number)
            else:
                values.append(value or None)
        sheet.append(values)
    workbook.save(TARGET)
    print(f"Escrito {TARGET} ({len(rows)} filas)")


if __name__ == "__main__":
    main()
