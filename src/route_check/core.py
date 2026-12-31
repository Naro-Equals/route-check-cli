"""Lectura y validación de manifiestos diarios.

Solo biblioteca estándar + openpyxl (para .xlsx). Todo el contenido de los
archivos se trata como dato no confiable: límites de tamaño/filas/columnas,
validación de tipos y neutralización de inyección de fórmulas al escribir CSV.
"""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterable

DEFAULT_MAX_SIZE_MB = 10.0
MAX_ROWS = 100_000
MAX_COLUMNS = 50
MAX_CELL_CHARS = 1_000
MIN_WINDOW = timedelta(minutes=15)
MAX_WINDOW = timedelta(hours=12)
MAX_WEIGHT_KG = 1_000.0

REQUIRED_COLUMNS = (
    "order_id",
    "route_id",
    "latitude",
    "longitude",
    "window_start",
    "window_end",
)
OPTIONAL_COLUMNS = ("recipient", "address", "weight_kg", "stop_sequence", "notes")
KNOWN_COLUMNS = REQUIRED_COLUMNS + OPTIONAL_COLUMNS

# Alias aceptados (inglés/español) -> nombre canónico.
ALIASES = {
    "order_id": "order_id", "pedido_id": "order_id", "id": "order_id",
    "route_id": "route_id", "ruta_id": "route_id", "ruta": "route_id",
    "latitude": "latitude", "latitud": "latitude", "lat": "latitude",
    "longitude": "longitude", "longitud": "longitude",
    "lon": "longitude", "lng": "longitude",
    "window_start": "window_start", "ventana_inicio": "window_start",
    "inicio": "window_start",
    "window_end": "window_end", "ventana_fin": "window_end", "fin": "window_end",
    "recipient": "recipient", "destinatario": "recipient",
    "address": "address", "direccion": "address", "dirección": "address",
    "weight_kg": "weight_kg", "peso_kg": "weight_kg", "peso": "weight_kg",
    "stop_sequence": "stop_sequence", "secuencia": "stop_sequence",
    "orden": "stop_sequence",
    "notes": "notes", "notas": "notes", "nota": "notes",
}

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_NUMERIC_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
_FORMULA_PREFIXES = ("=", "+", "-", "@")


class ManifestError(Exception):
    """Error de archivo/uso: el CLI lo traduce a código de salida 2."""


@dataclass(frozen=True)
class Issue:
    row: int
    order_id: str
    field: str
    code: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "row": self.row,
            "order_id": self.order_id,
            "field": self.field,
            "code": self.code,
            "message": self.message,
        }


@dataclass
class ValidationResult:
    source: str
    total_rows: int = 0
    valid_records: list[dict[str, Any]] = field(default_factory=list)
    rejected_rows: list[dict[str, Any]] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def valid_count(self) -> int:
        return len(self.valid_records)

    @property
    def rejected_count(self) -> int:
        return len(self.rejected_rows)

    @property
    def ok(self) -> bool:
        return self.rejected_count == 0

    def summary_dict(self) -> dict[str, Any]:
        return {
            "file": self.source,
            "total_rows": self.total_rows,
            "valid_count": self.valid_count,
            "rejected_count": self.rejected_count,
            "issues": [issue.to_dict() for issue in self.issues],
        }


# --------------------------------------------------------------------------
# Seguridad de salida CSV (inyección de fórmulas / CSV injection)
# --------------------------------------------------------------------------

def sanitize_cell(value: Any) -> Any:
    """Neutraliza celdas que una hoja de cálculo interpretaría como fórmula.

    Si el texto (tras espacios/tabs iniciales) empieza con ``=``, ``+``,
    ``-`` o ``@`` se antepone un apóstrofo, que Excel/Sheets muestran como
    texto literal. Los números puros (p. ej. una longitud ``-99.13``) y los
    valores numéricos no se alteran: no son fórmulas.
    """
    if not isinstance(value, str):
        return value
    stripped = value.lstrip(" \t\r\n")
    if not stripped or stripped[0] not in _FORMULA_PREFIXES:
        return value
    if _NUMERIC_RE.match(stripped):
        return value
    return "'" + value


def write_csv_report(path: str | Path, fieldnames: list[str],
                     rows: Iterable[dict[str, Any]]) -> None:
    """Escribe un reporte CSV con todas las celdas neutralizadas."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: sanitize_cell(row.get(k, "")) for k in fieldnames})


# --------------------------------------------------------------------------
# Lectura de archivos
# --------------------------------------------------------------------------

def _check_file(path: Path, max_size_mb: float) -> None:
    if max_size_mb <= 0 or max_size_mb > 100:
        raise ManifestError("--max-size-mb debe estar entre 0 y 100.")
    if not path.is_file():
        raise ManifestError(f"No existe el archivo: {path}")
    size = path.stat().st_size
    limit = int(max_size_mb * 1024 * 1024)
    if size == 0:
        raise ManifestError(f"El archivo está vacío: {path}")
    if size > limit:
        raise ManifestError(
            f"El archivo supera el límite de {max_size_mb:g} MB "
            f"({size / 1024 / 1024:.2f} MB): {path}"
        )
    if path.suffix.lower() not in {".csv", ".xlsx"}:
        raise ManifestError(
            f"Formato no soportado ({path.suffix or 'sin extensión'}): "
            "usa .csv o .xlsx."
        )


def _canonical_headers(raw_headers: list[Any]) -> list[str]:
    if len(raw_headers) > MAX_COLUMNS:
        raise ManifestError(f"Demasiadas columnas (máximo {MAX_COLUMNS}).")
    headers: list[str] = []
    for raw in raw_headers:
        name = "" if raw is None else str(raw).strip().lower()
        headers.append(ALIASES.get(name, name))
    if not any(headers):
        raise ManifestError("El archivo no tiene encabezados.")
    if len(set(headers)) != len(headers):
        raise ManifestError("Hay columnas duplicadas en el encabezado.")
    missing = [c for c in REQUIRED_COLUMNS if c not in headers]
    if missing:
        raise ManifestError(
            "Faltan columnas obligatorias: " + ", ".join(missing)
            + ". Obligatorias: " + ", ".join(REQUIRED_COLUMNS) + "."
        )
    return headers


def _rows_to_dicts(headers: list[str],
                   raw_rows: Iterable[tuple[int, list[Any]]]) -> list[tuple[int, dict[str, Any]]]:
    rows: list[tuple[int, dict[str, Any]]] = []
    for row_number, values in raw_rows:
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in values):
            continue  # filas totalmente vacías se ignoran
        if len(rows) >= MAX_ROWS:
            raise ManifestError(f"Demasiadas filas (máximo {MAX_ROWS}).")
        record = {headers[i]: (values[i] if i < len(values) else None)
                  for i in range(len(headers))}
        rows.append((row_number, record))
    if not rows:
        raise ManifestError("El archivo no contiene filas de datos.")
    return rows


def _read_csv(path: Path) -> list[tuple[int, dict[str, Any]]]:
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ManifestError(f"El CSV no es UTF-8 válido: {path}") from exc
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect, strict=True)
    try:
        all_rows = list(reader)
    except csv.Error as exc:
        raise ManifestError(f"CSV mal formado en {path}: {exc}") from exc
    if not all_rows:
        raise ManifestError(f"El archivo está vacío: {path}")
    headers = _canonical_headers(all_rows[0])
    numbered = []
    for idx, values in enumerate(all_rows[1:], start=2):
        if len(values) > len(headers):
            raise ManifestError(
                f"Fila {idx}: tiene {len(values)} celdas y el encabezado "
                f"{len(headers)}."
            )
        numbered.append((idx, values))
    return _rows_to_dicts(headers, numbered)


def _read_xlsx(path: Path) -> list[tuple[int, dict[str, Any]]]:
    # Un .xlsx es un ZIP: verificar la firma antes de entregarlo a openpyxl.
    with open(path, "rb") as fh:
        if fh.read(2) != b"PK":
            raise ManifestError(f"El archivo no parece un .xlsx válido: {path}")
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - openpyxl es dependencia
        raise ManifestError(
            "Falta openpyxl para leer .xlsx: instala el proyecto con "
            "'pip install -e .'."
        ) from exc
    try:
        # read_only + data_only: no se evalúan fórmulas, solo valores guardados.
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise ManifestError(f"No se pudo leer el Excel {path}: {exc}") from exc
    try:
        sheet = workbook.active
        if sheet is None:
            raise ManifestError(f"El Excel no tiene hojas: {path}")
        iterator = sheet.iter_rows(values_only=True)
        try:
            header_row = next(iterator)
        except StopIteration as exc:
            raise ManifestError(f"El Excel está vacío: {path}") from exc
        headers = _canonical_headers(list(header_row))
        numbered = [(idx, list(values))
                    for idx, values in enumerate(iterator, start=2)]
    finally:
        workbook.close()
    return _rows_to_dicts(headers, numbered)


def read_manifest(path: str | Path,
                  max_size_mb: float = DEFAULT_MAX_SIZE_MB
                  ) -> list[tuple[int, dict[str, Any]]]:
    """Lee un manifiesto y devuelve [(nº de fila, registro crudo), ...]."""
    file_path = Path(path)
    _check_file(file_path, max_size_mb)
    if file_path.suffix.lower() == ".xlsx":
        return _read_xlsx(file_path)
    return _read_csv(file_path)


# --------------------------------------------------------------------------
# Validación de filas
# --------------------------------------------------------------------------

def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value).strip()


def _parse_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str) and _NUMERIC_RE.match(value.strip()):
        number = float(value.strip())
    else:
        return None
    return number if math.isfinite(number) else None


def _parse_window(value: Any) -> tuple[str, timedelta | datetime] | None:
    """Devuelve (texto normalizado, instante comparable) o None.

    Acepta ``HH:MM`` / ``HH:MM:SS`` (hora del día) y fechas ISO 8601
    (``2026-12-31T09:00``). Las horas se representan como timedelta desde
    medianoche para poder comparar duraciones igual que con datetimes.
    """
    if isinstance(value, datetime):
        return value.isoformat(timespec="minutes"), value
    if isinstance(value, time):
        delta = timedelta(hours=value.hour, minutes=value.minute,
                          seconds=value.second)
        return value.strftime("%H:%M"), delta
    text = _as_text(value)
    if not text:
        return None
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        delta = timedelta(hours=parsed.hour, minutes=parsed.minute,
                          seconds=parsed.second)
        return parsed.strftime("%H:%M"), delta
    try:
        parsed_dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed_dt.isoformat(timespec="minutes"), parsed_dt


def validate_rows(source: str,
                  rows: list[tuple[int, dict[str, Any]]]) -> ValidationResult:
    result = ValidationResult(source=source, total_rows=len(rows))
    seen_orders: dict[str, int] = {}
    seen_stops: dict[tuple[str, int], int] = {}

    for row_number, raw in rows:
        issues: list[Issue] = []
        order_id = _as_text(raw.get("order_id"))

        def add(field_name: str, code: str, message: str) -> None:
            issues.append(Issue(row_number, order_id, field_name, code, message))

        # Longitud máxima de cualquier celda (defensa ante archivos abusivos).
        for key, value in raw.items():
            if isinstance(value, str) and len(value) > MAX_CELL_CHARS:
                add(key, "cell_too_long",
                    f"La celda supera {MAX_CELL_CHARS} caracteres.")

        # Identificadores.
        route_id = _as_text(raw.get("route_id"))
        for field_name, value in (("order_id", order_id), ("route_id", route_id)):
            if not value:
                add(field_name, "missing", f"Falta {field_name}.")
            elif not _ID_RE.match(value):
                add(field_name, "invalid_id",
                    f"{field_name} debe ser alfanumérico con . _ - "
                    f"(máx. 64 caracteres): {value!r}.")

        # Duplicados por pedido.
        if order_id:
            if order_id in seen_orders:
                add("order_id", "duplicate",
                    f"order_id duplicado; ya apareció en la fila "
                    f"{seen_orders[order_id]}.")
            else:
                seen_orders[order_id] = row_number

        # Coordenadas.
        latitude = _parse_number(raw.get("latitude"))
        longitude = _parse_number(raw.get("longitude"))
        if latitude is None:
            add("latitude", "invalid_number",
                f"latitude no es un número: {raw.get('latitude')!r}.")
        elif not -90.0 <= latitude <= 90.0:
            add("latitude", "out_of_range",
                f"latitude fuera de [-90, 90]: {latitude}.")
        if longitude is None:
            add("longitude", "invalid_number",
                f"longitude no es un número: {raw.get('longitude')!r}.")
        elif not -180.0 <= longitude <= 180.0:
            add("longitude", "out_of_range",
                f"longitude fuera de [-180, 180]: {longitude}.")
        if latitude == 0.0 and longitude == 0.0:
            add("latitude", "null_island",
                "Coordenadas 0,0: parece un marcador sin geocodificar.")

        # Ventana de entrega.
        start = _parse_window(raw.get("window_start"))
        end = _parse_window(raw.get("window_end"))
        if start is None:
            add("window_start", "invalid_time",
                f"window_start no es HH:MM ni fecha ISO: "
                f"{raw.get('window_start')!r}.")
        if end is None:
            add("window_end", "invalid_time",
                f"window_end no es HH:MM ni fecha ISO: "
                f"{raw.get('window_end')!r}.")
        if start is not None and end is not None:
            if type(start[1]) is not type(end[1]):
                add("window_end", "mixed_time_types",
                    "window_start y window_end deben ser ambos horas "
                    "(HH:MM) o ambos fechas ISO.")
            else:
                duration = end[1] - start[1]  # type: ignore[operator]
                if duration <= timedelta(0):
                    add("window_end", "impossible_window",
                        "La ventana termina antes de empezar (o a la "
                        "misma hora).")
                elif duration < MIN_WINDOW:
                    add("window_end", "window_too_short",
                        f"Ventana de {duration} menor que el mínimo "
                        f"de {MIN_WINDOW}.")
                elif duration > MAX_WINDOW:
                    add("window_end", "window_too_long",
                        f"Ventana de {duration} mayor que el máximo "
                        f"de {MAX_WINDOW}.")

        # Peso (opcional).
        weight: float | None = None
        if _as_text(raw.get("weight_kg")):
            weight = _parse_number(raw.get("weight_kg"))
            if weight is None:
                add("weight_kg", "invalid_number",
                    f"weight_kg no es un número: {raw.get('weight_kg')!r}.")
            elif not 0 < weight <= MAX_WEIGHT_KG:
                add("weight_kg", "out_of_range",
                    f"weight_kg debe estar en (0, {MAX_WEIGHT_KG:g}]: {weight}.")

        # Secuencia de parada (opcional) y duplicados ruta+secuencia.
        sequence: int | None = None
        if _as_text(raw.get("stop_sequence")):
            parsed_seq = _parse_number(raw.get("stop_sequence"))
            if parsed_seq is None or not float(parsed_seq).is_integer() \
                    or parsed_seq < 1:
                add("stop_sequence", "invalid_sequence",
                    "stop_sequence debe ser un entero >= 1: "
                    f"{raw.get('stop_sequence')!r}.")
            else:
                sequence = int(parsed_seq)
                key = (route_id, sequence)
                if route_id and key in seen_stops:
                    add("stop_sequence", "duplicate_stop",
                        f"La ruta {route_id} ya tiene una parada "
                        f"{sequence} (fila {seen_stops[key]}).")
                else:
                    seen_stops[key] = row_number

        if issues:
            result.issues.extend(issues)
            rejected = {k: _as_text(v) for k, v in raw.items()}
            rejected["_row"] = row_number
            rejected["_errors"] = "; ".join(
                f"{i.field}: {i.message}" for i in issues)
            result.rejected_rows.append(rejected)
            continue

        record: dict[str, Any] = {
            "order_id": order_id,
            "route_id": route_id,
            "latitude": latitude,
            "longitude": longitude,
            "window_start": start[0],  # type: ignore[index]
            "window_end": end[0],  # type: ignore[index]
        }
        for optional in ("recipient", "address", "notes"):
            text = _as_text(raw.get(optional))
            if text:
                record[optional] = text
        if weight is not None:
            record["weight_kg"] = weight
        if sequence is not None:
            record["stop_sequence"] = sequence
        # Columnas extra: se conservan como texto (útiles para diff/push).
        for key, value in raw.items():
            if key not in KNOWN_COLUMNS and key and _as_text(value):
                record[key] = _as_text(value)
        result.valid_records.append(record)

    return result


def validate_file(path: str | Path,
                  max_size_mb: float = DEFAULT_MAX_SIZE_MB) -> ValidationResult:
    rows = read_manifest(path, max_size_mb=max_size_mb)
    return validate_rows(str(path), rows)
