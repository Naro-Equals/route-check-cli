# Seguridad — route-check-cli

## Modelo de amenazas

Los manifiestos (CSV/Excel) pueden venir de terceros y se tratan como
**datos no confiables**. La herramienta corre en la máquina de quien opera
el reparto y puede enviar datos a `dispatch-api` con un token.

## Controles implementados

- **Límites de entrada**: tamaño de archivo (10 MB por defecto,
  `--max-size-mb`, máx. 100 MB), 100 000 filas, 50 columnas y 1 000
  caracteres por celda, para acotar archivos abusivos o corruptos.
- **Formatos cerrados**: solo `.csv` (UTF-8 estricto) y `.xlsx`. El
  `.xlsx` se comprueba por su firma ZIP antes de abrirlo y se lee con
  openpyxl en modo `read_only=True, data_only=True`: no se evalúan
  fórmulas ni se ejecutan macros (los `.xlsm` no se aceptan).
- **Validación de tipos y rangos**: identificadores con patrón estricto,
  coordenadas numéricas finitas dentro de rango, ventanas horarias con
  duración entre 15 minutos y 12 horas, peso y secuencia acotados.
  Booleanos y valores no finitos (`NaN`, `inf`) se rechazan como números.
- **Inyección de fórmulas (CSV injection)**: en los reportes CSV, toda
  celda de texto que empieza con `=`, `+`, `-` o `@` (tras espacios/tabs)
  se antepone con un apóstrofo para que Excel/Sheets la traten como texto.
  Los números puros (p. ej. `-99.1332`) no se alteran.
- **Token y transporte**: `API_TOKEN` se lee del entorno, viaja solo en la
  cabecera `Authorization: Bearer` y nunca se imprime ni se guarda en
  reportes. `API_URL` no puede llevar credenciales incrustadas y debe ser
  `https`, salvo `http://localhost` para desarrollo. La respuesta de la API
  se lee con un límite de 1 MB y timeout configurable.
- **Dependencias**: única dependencia de runtime, `openpyxl`. El workflow
  `security.yml` ejecuta `pip-audit` y `bandit` semanalmente y en cada PR.

## Qué no hace

- No carga archivos `.env` automáticamente: exporta `API_URL`/`API_TOKEN`
  en tu shell o gestor de secretos (`.env.example` es solo una plantilla).
- No verifica la identidad del servidor más allá de TLS estándar.
- Los reportes pueden contener los datos del manifiesto original: trátalos
  con el mismo cuidado que el archivo de entrada y no los subas al repo
  (están en `.gitignore`).

## Reportar un problema

No abras un issue público con tokens ni datos reales de reparto. Contacta
en privado al mantenedor del repositorio (p. ej. con el aviso de seguridad
privado de GitHub, *Security → Report a vulnerability*, si está activado)
describiendo el fallo y un manifiesto sintético que lo reproduzca.

## Versiones soportadas

Se da soporte a la última versión publicada (etiquetas `v*`).

## Sello Neralu — verificación de origen

- **Canal oficial único:** `github.com/Naro-Equals/route-check-cli` (y sus Releases).
  Cualquier copia en otro dominio/cuenta, o un zip/APK que pida instalar
  scripts o desactivar protecciones, **no es oficial**: no lo ejecutes.
- **Huella de autoría:** `bab20e65f884137b` (comentario «Sello Neralu» en el README).
  Si una copia conserva esta huella pero no está en el canal oficial, es un clon.
- **Descargas:** verifica siempre el SHA-256 publicado junto al artefacto
  en la Release oficial antes de usarlo:
  `sha256sum -c <archivo>.sha256` (Linux) o
  `Get-FileHash <archivo> -Algorithm SHA256` (PowerShell) y compara con el
  valor publicado. Si no coincide, descarta el archivo.
- **Anti-phishing:** este proyecto nunca pide contraseñas, tokens ni pagos
  fuera del canal oficial, ni por correo/mensajes de terceros.
