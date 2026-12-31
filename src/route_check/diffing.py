"""Comparación de dos cortes del manifiesto (por order_id)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .core import ValidationResult


@dataclass
class DiffResult:
    added: list[dict[str, Any]] = field(default_factory=list)
    removed: list[dict[str, Any]] = field(default_factory=list)
    changed: list[dict[str, Any]] = field(default_factory=list)
    unchanged_count: int = 0

    @property
    def has_differences(self) -> bool:
        return bool(self.added or self.removed or self.changed)

    def to_dict(self, old: ValidationResult, new: ValidationResult) -> dict[str, Any]:
        return {
            "old_file": old.source,
            "new_file": new.source,
            "added": self.added,
            "removed": self.removed,
            "changed": self.changed,
            "unchanged_count": self.unchanged_count,
            "old_rejected_count": old.rejected_count,
            "new_rejected_count": new.rejected_count,
        }


def diff_results(old: ValidationResult, new: ValidationResult) -> DiffResult:
    """Compara los registros válidos de dos cortes.

    Las filas rechazadas no participan en la comparación (se cuentan aparte
    en la salida): un pedido que pasa de válido a inválido aparece como
    eliminado + rechazado en el corte nuevo, que es justo lo que hay que ver.
    """
    old_by_id = {r["order_id"]: r for r in old.valid_records}
    new_by_id = {r["order_id"]: r for r in new.valid_records}
    result = DiffResult()

    for order_id in sorted(new_by_id.keys() - old_by_id.keys()):
        result.added.append(new_by_id[order_id])
    for order_id in sorted(old_by_id.keys() - new_by_id.keys()):
        result.removed.append(old_by_id[order_id])
    for order_id in sorted(old_by_id.keys() & new_by_id.keys()):
        before, after = old_by_id[order_id], new_by_id[order_id]
        changes = {}
        for key in sorted(set(before) | set(after)):
            if key == "order_id":
                continue
            if before.get(key) != after.get(key):
                changes[key] = {"old": before.get(key), "new": after.get(key)}
        if changes:
            result.changed.append({"order_id": order_id, "changes": changes})
        else:
            result.unchanged_count += 1
    return result


def diff_report_rows(diff: DiffResult) -> list[dict[str, Any]]:
    """Filas planas para el reporte CSV del diff."""
    rows: list[dict[str, Any]] = []
    for record in diff.added:
        rows.append({"change_type": "added", "order_id": record["order_id"],
                     "field": "", "old_value": "", "new_value": ""})
    for record in diff.removed:
        rows.append({"change_type": "removed", "order_id": record["order_id"],
                     "field": "", "old_value": "", "new_value": ""})
    for entry in diff.changed:
        for field_name, change in entry["changes"].items():
            rows.append({
                "change_type": "changed",
                "order_id": entry["order_id"],
                "field": field_name,
                "old_value": "" if change["old"] is None else change["old"],
                "new_value": "" if change["new"] is None else change["new"],
            })
    return rows
