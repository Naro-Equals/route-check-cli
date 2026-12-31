# route-check-cli

CLI en Python (solo biblioteca estándar + `openpyxl`) para validar los
manifiestos diarios de reparto del ecosistema **Mundo Neralu** antes de que
lleguen a `dispatch-api`: detecta pedidos duplicados, coordenadas inválidas
y ventanas de entrega imposibles, compara dos cortes del día y envía solo
los registros limpios.

## Pruébalo en menos de 2 minutos

```bash
python3 -m venv .venv
source .venv/bin/activate        # en Windows: .venv\Scripts\activate
pip install -e .
route-check validate data/sample/manifest-valid.csv        # código 0
route-check validate data/sample/manifest-with-errors.csv  # código 1
route-check diff data/sample/manifest-cut-a.csv data/sample/manifest-cut-b.csv
route-check push data/sample/manifest-valid.csv --json     # reporte, no envía
python -m unittest discover -s tests -v                    # pruebas
```

Sin instalar también funciona: `PYTHONPATH=src python -m route_check validate ...`

## Formato del manifiesto

CSV (UTF-8, delimitador `,`, `;` o tabulador) o Excel `.xlsx` (primera hoja).
Columnas obligatorias:

| Columna | Regla |
|---|---|
| `order_id` | Único en el archivo; alfanumérico con `. _ -`, máx. 64 |
| `route_id` | Alfanumérico con `. _ -`, máx. 64 |
| `latitude` | Número en [-90, 90] |
| `longitude` | Número en [-180, 180] (`0,0` se rechaza como sin geocodificar) |
| `window_start` | `HH:MM` o fecha ISO 8601 (`2026-12-31T09:00`) |
| `window_end` | Igual formato que el inicio; ventana entre 15 min y 12 h |

Opcionales: `recipient`, `address`, `weight_kg` (en (0, 1000]),
`stop_sequence` (entero ≥ 1, único por ruta) y `notes`. Se aceptan alias en
español (`pedido_id`, `ruta`, `latitud`, `longitud`, `ventana_inicio`,
`ventana_fin`, `destinatario`, `direccion`, `peso_kg`, `secuencia`, `notas`).
Las columnas extra se conservan como texto. Hay muestras sintéticas en
[`data/sample/`](data/sample/) (el `.xlsx` se regenera con
`python scripts/make_sample_xlsx.py`).

## Subcomandos

### `validate` — revisar un manifiesto

```bash
route-check validate manifiesto.csv
route-check validate manifiesto.xlsx --json
route-check validate manifiesto.csv --report-csv rechazadas.csv
route-check validate manifiesto.csv --max-size-mb 5   # límite de tamaño (def. 10 MB)
```

Imprime totales y, por cada fila rechazada, fila, pedido, campo y motivo.
`--report-csv` escribe las filas rechazadas con su columna `_errors`.

### `diff` — comparar dos cortes del día

```bash
route-check diff corte-manana.csv corte-tarde.xlsx
route-check diff corte-a.csv corte-b.csv --json --report-csv cambios.csv
```

Compara los registros **válidos** por `order_id`: añadidos, eliminados,
cambiados (campo a campo) y sin cambio. Las filas rechazadas de cada corte
se cuentan aparte; un pedido que pasa de válido a inválido aparece como
eliminado + rechazado en el corte nuevo.

### `push` — enviar registros limpios a dispatch-api

```bash
export API_URL="https://dispatch.example.com/pedidos/importar"
export API_TOKEN="..."          # nunca lo escribas en el repo; ver .env.example
route-check push manifiesto.csv            # POST {"records":[...]} con Bearer
route-check push manifiesto.csv --json     # solo genera el reporte JSON, NO envía
route-check push manifiesto.csv --dry-run  # muestra qué se enviaría, sin enviar
```

Solo se envían las filas válidas. `API_URL` debe ser la URL completa del
endpoint de importación; se exige `https` salvo en `localhost`, y no debe
llevar credenciales incrustadas. `--timeout SEG` ajusta el timeout HTTP
(15 s por defecto).

## Códigos de salida

| Código | Significado |
|---|---|
| `0` | Sin errores. En `diff`: sin diferencias. En `push`: envío correcto. |
| `1` | Hay filas rechazadas. En `diff` también si hay diferencias. En `push`, aunque el envío de las limpias salga bien, si alguna fila fue rechazada. |
| `2` | Error de uso o de archivo/red: argumentos, formato no soportado, archivo ausente o demasiado grande, faltan columnas, faltan `API_URL`/`API_TOKEN`, o dispatch-api no responde / responde error. |

Eso permite encadenarlo en scripts: `route-check validate hoy.csv && route-check push hoy.csv`.

## Seguridad

- Límite de tamaño de archivo (10 MB por defecto, `--max-size-mb`), máximo
  100 000 filas, 50 columnas y 1 000 caracteres por celda.
- Solo `.csv` y `.xlsx`; el `.xlsx` se verifica por firma ZIP y se lee con
  openpyxl en modo `read_only`/`data_only` (las fórmulas no se evalúan).
- Los reportes CSV neutralizan la inyección de fórmulas: las celdas de
  texto que empiezan con `=`, `+`, `-` o `@` se anteponen con `'`.
- El token solo viaja en la cabecera `Authorization` y nunca se imprime.
- Detalles y cómo reportar fallos: [SECURITY.md](SECURITY.md).

## Desarrollo

```bash
pip install -e ".[dev]"        # añade pytest (opcional)
python -m unittest discover -s tests -v   # o: pytest
```

Estructura: `src/route_check/` (`core.py` lectura/validación, `diffing.py`,
`client.py` HTTP, `cli.py`), `tests/`, `data/sample/`, `scripts/`.
CI, escaneo de seguridad y releases están en `.github/workflows/`
(al etiquetar `v*` se publican sdist/wheel con su `SHA256SUMS.txt`).

Licencia MIT. Parte del ecosistema Mundo Neralu junto a `dispatch-api`,
`driver-lite-app` y `sla-pulse-etl`.


---

© 2026 Abraham García / Mundo Neralu. Licencia MIT (ver `LICENSE`).

<!-- Sello Neralu: route-check-cli · huella de autoría bab20e65f884137b · canal oficial: github.com/Naro-Equals/route-check-cli -->
