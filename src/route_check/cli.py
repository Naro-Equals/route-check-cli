"""Interfaz de línea de comandos de route-check.

Códigos de salida:
    0  sin errores (en diff: sin diferencias; en push: envío correcto)
    1  hay filas rechazadas (en diff también: hay diferencias)
    2  error de uso o de archivo/red (argumentos, formato, API_URL, HTTP...)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from . import __version__
from .client import push_records
from .core import (
    DEFAULT_MAX_SIZE_MB,
    KNOWN_COLUMNS,
    ManifestError,
    ValidationResult,
    validate_file,
    write_csv_report,
)
from .diffing import diff_report_rows, diff_results

EXIT_OK = 0
EXIT_REJECTED = 1
EXIT_USAGE = 2


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _print_validation(result: ValidationResult) -> None:
    print(f"Archivo: {result.source}")
    print(f"Filas: {result.total_rows}  "
          f"Válidas: {result.valid_count}  "
          f"Rechazadas: {result.rejected_count}")
    for issue in result.issues:
        label = issue.order_id or "(sin order_id)"
        print(f"  fila {issue.row} [{label}] {issue.field}: {issue.message}")


def _write_rejected_report(result: ValidationResult, path: str | None) -> None:
    if not path:
        return
    extra = sorted({k for row in result.rejected_rows for k in row
                    if k not in KNOWN_COLUMNS and not k.startswith("_")})
    fieldnames = ["_row", *KNOWN_COLUMNS, *extra, "_errors"]
    try:
        write_csv_report(path, fieldnames, result.rejected_rows)
    except OSError as exc:
        raise ManifestError(f"No se pudo escribir el reporte {path}: {exc}") from exc
    print(f"Reporte de rechazadas: {path}", file=sys.stderr)


def cmd_validate(args: argparse.Namespace) -> int:
    result = validate_file(args.file, max_size_mb=args.max_size_mb)
    _write_rejected_report(result, args.report_csv)
    if args.json:
        _print_json(result.summary_dict())
    else:
        _print_validation(result)
    return EXIT_OK if result.ok else EXIT_REJECTED


def cmd_diff(args: argparse.Namespace) -> int:
    old = validate_file(args.old, max_size_mb=args.max_size_mb)
    new = validate_file(args.new, max_size_mb=args.max_size_mb)
    diff = diff_results(old, new)
    if args.report_csv:
        try:
            write_csv_report(
                args.report_csv,
                ["change_type", "order_id", "field", "old_value", "new_value"],
                diff_report_rows(diff),
            )
        except OSError as exc:
            raise ManifestError(
                f"No se pudo escribir el reporte {args.report_csv}: {exc}"
            ) from exc
        print(f"Reporte de diferencias: {args.report_csv}", file=sys.stderr)
    if args.json:
        _print_json(diff.to_dict(old, new))
    else:
        print(f"Corte anterior: {old.source} "
              f"({old.valid_count} válidas, {old.rejected_count} rechazadas)")
        print(f"Corte nuevo:    {new.source} "
              f"({new.valid_count} válidas, {new.rejected_count} rechazadas)")
        print(f"Añadidas: {len(diff.added)}  Eliminadas: {len(diff.removed)}  "
              f"Cambiadas: {len(diff.changed)}  Sin cambio: {diff.unchanged_count}")
        for record in diff.added:
            print(f"  + {record['order_id']}")
        for record in diff.removed:
            print(f"  - {record['order_id']}")
        for entry in diff.changed:
            fields = ", ".join(
                f"{name}: {c['old']!r} -> {c['new']!r}"
                for name, c in entry["changes"].items()
            )
            print(f"  ~ {entry['order_id']} ({fields})")
    if old.rejected_count or new.rejected_count or diff.has_differences:
        return EXIT_REJECTED
    return EXIT_OK


def cmd_push(args: argparse.Namespace) -> int:
    result = validate_file(args.file, max_size_mb=args.max_size_mb)
    _write_rejected_report(result, args.report_csv)
    payload: dict[str, Any] = {
        **result.summary_dict(),
        "records": result.valid_records,
    }

    # --json genera el reporte sin enviar (útil para revisar/CI);
    # --dry-run hace lo mismo en formato humano. Ninguno necesita API_URL.
    if args.json:
        payload["sent"] = False
        _print_json(payload)
        return EXIT_OK if result.ok else EXIT_REJECTED
    if args.dry_run:
        _print_validation(result)
        print(f"[dry-run] Se enviarían {result.valid_count} registros "
              "limpios; no se envió nada.")
        return EXIT_OK if result.ok else EXIT_REJECTED

    if result.valid_count == 0:
        _print_validation(result)
        print("No hay registros limpios que enviar.", file=sys.stderr)
        return EXIT_REJECTED

    url = os.environ.get("API_URL", "").strip()
    token = os.environ.get("API_TOKEN", "").strip()
    if not url or not token:
        raise ManifestError(
            "Faltan API_URL y/o API_TOKEN en el entorno. "
            "Expórtalas o usa --json/--dry-run para no enviar. "
            "Ver .env.example."
        )
    summary = push_records(url, token, result.valid_records,
                           timeout=args.timeout)
    _print_validation(result)
    print(f"Enviados {summary['sent_count']} registros a dispatch-api "
          f"(HTTP {summary['status']}).")
    if "response" in summary:
        print(json.dumps(summary["response"], ensure_ascii=False, indent=2))
    return EXIT_OK if result.ok else EXIT_REJECTED


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="route-check",
        description="Valida manifiestos diarios de reparto (CSV/Excel), "
                    "compara cortes y envía registros limpios a dispatch-api.",
    )
    parser.add_argument("--version", action="version",
                        version=f"route-check {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--json", action="store_true",
                       help="salida en JSON")
        p.add_argument("--report-csv", metavar="RUTA",
                       help="escribe un reporte CSV (celdas neutralizadas "
                            "contra inyección de fórmulas)")
        p.add_argument("--max-size-mb", type=float,
                       default=DEFAULT_MAX_SIZE_MB, metavar="MB",
                       help=f"tamaño máximo del archivo en MB "
                            f"(por defecto {DEFAULT_MAX_SIZE_MB:g})")

    p_validate = sub.add_parser(
        "validate", help="valida un manifiesto CSV o .xlsx")
    p_validate.add_argument("file", help="manifiesto .csv o .xlsx")
    common(p_validate)
    p_validate.set_defaults(func=cmd_validate)

    p_diff = sub.add_parser(
        "diff", help="compara dos cortes del día por order_id")
    p_diff.add_argument("old", help="corte anterior (.csv o .xlsx)")
    p_diff.add_argument("new", help="corte nuevo (.csv o .xlsx)")
    common(p_diff)
    p_diff.set_defaults(func=cmd_diff)

    p_push = sub.add_parser(
        "push",
        help="envía los registros limpios a dispatch-api "
             "(API_URL/API_TOKEN del entorno); con --json solo genera "
             "el reporte, sin enviar")
    p_push.add_argument("file", help="manifiesto .csv o .xlsx")
    common(p_push)
    p_push.add_argument("--dry-run", action="store_true",
                        help="muestra qué se enviaría, sin enviar")
    p_push.add_argument("--timeout", type=float, default=15.0, metavar="SEG",
                        help="timeout HTTP en segundos (por defecto 15)")
    p_push.set_defaults(func=cmd_push)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)  # argparse sale con código 2 si hay mal uso
    try:
        return int(args.func(args))
    except ManifestError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except BrokenPipeError:  # p. ej. `route-check ... | head`
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
