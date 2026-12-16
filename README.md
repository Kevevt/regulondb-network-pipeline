# regulondb-network-pipeline

Pipeline en Python y DuckDB que ingesta los datos de regulación transcripcional de *E. coli* K-12 publicados por RegulonDB, para construir a partir de ellos su red de regulación.

**Estado actual:** el pipeline produce `gold_arista`, con 7,180 aristas de factores de transcripción (TFs). Como validación opcional, `reconciliar.py` compara esa salida con la parte de TFs de la salida vieja (7,321 aristas): 7,180 aristas coinciden; 141 son aristas de factor sigma que la vieja trae con el nombre rpoN y que el pipeline no incluye; y 30 difieren en efecto (5 de ellas también en evidencia). Cada diferencia tiene un motivo comprobado, en los datos o en el [ADR 005](decisions.md#005--2026-11-27--transformpy), y ninguna queda sin explicar. Detalle en [Reconciliación](#reconciliación).

Produce el archivo `gold_arista.tsv` (no incluido en el repositorio por licencias de RegulonDB; ver [Fuente de los datos](#fuente-de-los-datos)), donde cada fila representa una arista única `(regulador, regulado)` con sus atributos de regulación (7,180 aristas en total):

- **`efecto`:** `+` activador (3,262), `-` represor (3,412), `+-` dual: activa y reprime (490), `?` desconocido (16).
- **`evidencia`:** `W` débil / *weak* (4,138), `S` fuerte / *strong* (3,037), `sin evidencia` (5).

Ejemplo de filas en `gold_arista.tsv`:

| regulador | regulado | efecto | evidencia |
| :--- | :--- | :---: | :---: |
| FlhDC | gltL | + | S |
| RcsAB | flhC | - | S |
| IHF | carA | +- | S |

## Contexto

- **RegulonDB** es la base de datos de referencia sobre regulación transcripcional en *E. coli* K-12, curada a partir de literatura experimental. Describe qué reguladores (factores de transcripción, factores sigma, sRNAs) controlan qué genes y operones.
- **Una red de regulación** representa esas relaciones como un grafo: los nodos son genes y reguladores; las aristas indican quién regula a quién y con qué efecto.
- **Método:** la construcción de la red sigue la metodología publicada de Abasy Atlas ([Ibarra-Arellano et al., 2016](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC4885605/)).

- **Por qué importa:** Esta red de regulación en *E. coli* K-12 responde qué regulador controla a qué gen y con qué efecto: si lo activa, lo reprime, hace ambos o se desconoce. A partir de esas conexiones permite identificar reguladores maestros para entender cómo la bacteria responde y sobrevive a cambios bruscos en su entorno. Además, este mapa sirve como base para modificar u optimizar cepas que produzcan compuestos de interés en biotecnología.

## Estado del proyecto

| Etapa | Estado | Archivo |
|---|---|---|
| Extracción a DuckDB (bronce, `raw_*`) con bitácora de cargas | Funciona | `src/extract.py` |
| Transformación: capas staging, plata (`silver_*`) y oro (`gold_*`), descartes y validaciones | Funciona | `src/transform.py` |
| Reconciliación opcional contra la salida vieja | Funciona | `src/reconciliar.py` |
| Pruebas automatizadas | Pendiente | `tests/` (pendiente) |

## Datos de origen

Los archivos no se incluyen en el repositorio (licencia de RegulonDB). Los usados en esta versión me los entregó el líder del grupo de FreyreLab (Centro de Ciencias Genómicas, UNAM) en un zip y se colocan en `data/raw/`; se ingirieron por primera vez el 28 de octubre de 2026. Para obtener los originales, ver [Fuente de los datos](#fuente-de-los-datos).

| Archivo | Tabla en DuckDB | Release | Fecha de la fuente | Notas |
|---|---|---|---|---|
| `OperonSet.tsv` | `raw_operones` | 13.0 | 2024-06-03 | |
| `RegulatorSet.tsv` | `raw_reguladores` | 13.0 | 2024-06-03 | |
| `RISet_cropped.txt` | `raw_ri` | no indicado | no indicada | Llegó ya recortado; el criterio no está documentado |
| `NetworkSigmaGene.tsv` | `raw_sigmas` | no indicado | 2024-01-24 | |
| `sRNABindingSiteSet.txt` | `raw_srna` | 11.2 | 2023-05-22 | Sin encabezado tabular; columnas definidas en `COLUMNAS_SRNA` |

Los archivos no son todos del mismo release, y para dos de ellos el encabezado no indica release.

## Requisitos

- Python 3.13
- DuckDB 1.5.6 (en `requirements.txt`)

## Quickstart

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
mkdir data\raw
```

**Linux / macOS:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir -p data/raw
```

Después, coloca los 5 archivos fuente en `data/raw/` y ejecuta desde la raíz del repositorio:

```bash
python src/extract.py
python src/transform.py
```

La salida queda en `gold/gold_arista.tsv`, con las aristas de los TFs; la carpeta `gold/` se crea sola.

**Paso opcional, reconciliación:** compara esa salida con la parte de TFs de la salida vieja. Necesita la salida vieja en `data/script_viejo/Aristas_Completas_Final_Correx.tsv`, que solo se usa para reconciliar y no para correr el pipeline:

```bash
python src/reconciliar.py
```

Para trabajar con notebooks, instala también las dependencias de desarrollo: `pip install -r requirements-dev.txt`.

### Salida esperada de extract.py

Al terminar, `extract.py` imprime la bitácora de cargas:

```text
=== Auditoría de Extracción Finalizada ===
┌─────────────────┬────────────────────────┬─────────┬──────────────┬───────┬────────────────────────────┐
│      tabla      │        archivo         │ release │ fecha_fuente │ filas │       fecha_ingesta        │
│     varchar     │        varchar         │ varchar │     date     │ int64 │         timestamp          │
├─────────────────┼────────────────────────┼─────────┼──────────────┼───────┼────────────────────────────┤
│ raw_operones    │ OperonSet.tsv          │ 13.0    │ 2024-06-03   │  2613 │ 2026-10-28 12:37:28.011632 │
│ raw_reguladores │ RegulatorSet.tsv       │ 13.0    │ 2024-06-03   │   287 │ 2026-10-28 12:37:28.03378  │
│ raw_ri          │ RISet_cropped.txt      │ NULL    │ NULL         │  5281 │ 2026-10-28 12:37:28.06092  │
│ raw_sigmas      │ NetworkSigmaGene.tsv   │ NULL    │ 2024-01-24   │  2581 │ 2026-10-28 12:37:28.082243 │
│ raw_srna        │ sRNABindingSiteSet.txt │ 11.2    │ 2023-05-22   │   236 │ 2026-10-28 12:37:28.099225 │
```
Cada corrida agrega 5 filas a `control_cargas` (una por archivo), y `fecha_ingesta` cambia en cada corrida. El resultado de arriba es el de la primera corrida; en las siguientes, la tabla también muestra las anteriores.

## Decisiones de diseño

**DuckDB como almacén local.** Los 5 archivos se van a cruzar con SQL en la etapa de transformación. DuckDB corre dentro del proceso de Python, sin servidor, lee TSV directamente con `read_csv` y está optimizado para consultas analíticas.
- Frente a SQLite: también es embebida, pero almacena por filas y está pensada para cargas transaccionales, no analíticas. Además, desde Python no ofrece un lector de CSV/TSV integrado como `read_csv`.
- Frente a pandas: el script viejo estaba en pandas, y elegí DuckDB para practicar SQL. Además, DuckDB persiste los datos en un archivo y permite expresar las transformaciones en SQL.

**Rutas ancladas al archivo y definidas en un solo lugar.** Las rutas se construyen a partir de `Path(__file__).resolve()`, así que el script encuentra `data/` sin importar desde dónde se ejecute. `ejecutar_extraccion()` acepta además un `data_dir` opcional, lo que permite apuntar a otra carpeta (por ejemplo, datos de prueba). Los módulos de `src/` no arman sus propias rutas, importan `DB_PATH` y `RAW_DIR` de `config.py`.
Antes, cada módulo tenía su propia ruta y `transform.py` llegó a apuntar a un archivo `.duckdb` distinto del que llenaba `extract.py`. Con una sola ruta esto ya no sucede.

### Extracción

**Carga cruda sin conversión de tipos.** Todas las columnas se cargan como texto (`all_varchar=True`). La conversión de tipos se deja para la transformación, donde se puede validar explícitamente, en lugar de que el lector de CSV adivine tipos y pierda datos en silencio.

**Encabezados leídos del archivo, no fijos en el código.** Los archivos de RegulonDB empiezan con líneas de comentario (`#`). `extraer_metadatos()` cuenta esas líneas para saltarlas al leer, y extrae de ellas el número de release y la fecha de publicación. Si RegulonDB cambia la longitud del encabezado, la lectura no se desfasa.

**Validación de columnas para el archivo de sRNA.** `sRNABindingSiteSet.txt` no tiene una fila de encabezado: declara sus columnas en comentarios con el formato `# (N)`. Antes de cargarlo, `validar_columnas_archivo()` cuenta esas declaraciones y detiene la ejecución con `ValueError` si no coinciden con las 12 columnas esperadas.

**Bitácora de cargas (`control_cargas`).** Cada carga registra tabla, archivo, release, fecha de la fuente, número de filas y momento de ingesta. Las tablas `raw_*` se reemplazan en cada corrida (`CREATE OR REPLACE`), así que repetir la extracción deja los mismos datos. `control_cargas`, en cambio, acumula una fila por carga a propósito: es el historial de ejecuciones.

### Transformación

**`COALESCE` antes de desanidar los genes.** En `stg_operones_desanidados`, la lista de genes de cada operón (`7)operonGenes`) se separa por `;` y se desanida para tener una fila por gen. Si la lista viene en NULL, `unnest(string_split(NULL, ';'))` no devuelve ninguna fila y el operón completo desaparece sin aviso. Con `COALESCE(..., '')`, ese operón deja una fila vacía que llega a `silver_descartes` con su motivo, así que queda registrado en lugar de perderse.

**Descartes con motivo, en una sola tabla e idempotentes.** Los genes vacíos o con guion (`-`) no se filtran sin más: van a `silver_descartes` con fuente, identificador, valor y motivo. Todas las etapas comparten esa tabla, y antes de insertar cada una borra solo las filas de su fuente (`DELETE ... WHERE fuente = 'OperonSet'`). Correr el script dos veces deja lo mismo y no toca los descartes de otras fuentes.

**Un gen, un operón.** `silver_gen_operon` tiene una fila por gen, y si un gen se repite la corrida se detiene con `ValueError`. Más adelante, cada interacción regulatoria se va a expandir a los genes de su operón: un gen en dos operones multiplicaría esas aristas sin dar ningún error (*fan-out*). En esta release, los 4,530 genes están cada uno en un solo operón.

**Ningún operón se pierde entre raw y staging.** Se cuentan los operones distintos de `raw_operones` y los de `stg_operones_desanidados`, y si no coinciden la corrida se detiene con `ValueError`. Se compara contra staging y no contra plata porque en plata un operón puede faltar con razón, si todos sus genes se descartaron. En esta release salen 2,613 de los dos lados; el número no está fijo en el código.

El detalle de cada decisión (contexto, alternativas, qué se pierde y cómo se validó) está en [`decisions.md`](decisions.md):

- **Lookup único de reguladores:** prioriza el nombre oficial sobre los sinónimos y conserva un solo `regulador_id` por clave; las claves ambiguas se descartan después, en `stg_ri`, para evitar duplicados en el cruce y asignaciones arbitrarias en la red. ([ADR 001](decisions.md#001--2026-11-18--transformpy))

- **Enriquecimiento auditado de RIs:** cruza `raw_ri` con `silver_reguladores_lookup` y `silver_gen_operon` mediante `LEFT JOIN` en `stg_ri` y asigna un `motivo` a cada fila defectuosa, para evitar que las interacciones inválidas se eliminen en silencio. ([ADR 002](decisions.md#002--2026-11-21--transformpy))

- **Identificador único de RIs:** asigna un ID por fila de `raw_ri` con `CAST(rowid AS VARCHAR)` en `stg_ri`, para que se puedan detectar duplicaciones (*fan-out*) al cruzarla con otras tablas. ([ADR 003](decisions.md#003--2026-11-21--transformpy))

- **Expansión por operón completo:** expande cada RI válida de `silver_ri` a todos los genes de su operón en `silver_ri_gen` —incluidos los previos al promotor—, para poder reconciliar la salida contra el script viejo mediante un cruce por `operon_id` sin depender de la posición del gen, a costa de incluir aristas que no existen biológicamente. ([ADR 004](decisions.md#004--2026-11-24--transformpy))

- **Efecto y evidencia por par:** resume las RIs por par regulador-gen en `silver_arista`, conservando `unknown` como `?` y etiquetando como `sin evidencia` los pares cuyas filas no traen evidencia (`-`), para consolidar cada par en una sola arista y evitar falsas represiones (30 aristas corregidas frente al script viejo). ([ADR 005](decisions.md#005--2026-11-27--transformpy))

- **Reglas de complejos proteicos:** renombra los 13 complejos en `gold_arista` con su nombre de RegulonDB (en lugar de sus subunidades separadas por `;`) y agrega las 26 aristas de subunidad a complejo (`+`, con evidencia `S` tomada de la salida vieja, sin fuente escrita), para evitar 808 diferencias en la reconciliación y no dejar los complejos como nodos aislados. ([ADR 006](decisions.md#006--2026-12-06--transformpy))

## Reconciliación

Se comparó la salida actual del pipeline (`gold_arista`, **7,180** aristas) contra la parte de factores de transcripción de la salida vieja (**7,321** aristas):

- **En ambas salidas:** 7,180 aristas (7,150 idénticas en todos sus atributos y 30 que difieren en efecto; 5 de esas 30 también difieren en evidencia).
- **Solo en la salida vieja:** 141 aristas.
- **Solo en la salida actual:** 0 aristas.

| Diferencia | Aristas | Por qué |
| :--- | :---: | :--- |
| Pares sigma-gen que la vieja registra bajo `rpoN` (solo en la vieja) | 141 | Esta versión cubre solo factores de transcripción; los factores sigma quedan para la v1.1. |
| Efecto `+` en la actual y `+-` en la vieja | 14 | El par trae activación y `unknown`: la actual conserva el efecto conocido (`+`), porque `unknown` no aporta información. La vieja convertía `unknown` en represión y por eso sumaba el `-` (ADR 005, Decisión 2). |
| Efecto `?` en la actual y `-` en la vieja | 11 | El par trae solo `unknown`: la actual lo deja como `?`, y la vieja lo convertía en represión (ADR 005, Decisión 2). |
| Efecto `?` contra `-`, y además evidencia `sin evidencia` contra `W` | 5 | Mismo efecto que en la fila anterior. En evidencia, las filas del par traen `-` en ambas columnas: la actual las etiqueta `sin evidencia` y la vieja las manda a `W` (ADR 005, Decisión 3). |

Quedan **0** diferencias sin explicar. El script lo comprueba: se detiene si encuentra una diferencia sin motivo. Las 141 aristas exclusivas de la salida vieja son pares sigma-gen, y las 30 diferencias en las aristas compartidas responden a las reglas documentadas en el [ADR 005](decisions.md#005--2026-11-27--transformpy).

## Limitaciones conocidas

- La fecha de los encabezados se asume como MM/DD/AAAA.
- Las cargas no van dentro de una transacción: si falla un archivo a mitad de la extracción, los anteriores ya quedaron reemplazados.
- El archivo de las RIs (`RISet_cropped.txt`) es una versión recortada que recibí ya hecha y el criterio del recorte no está documentado.
- `OperonSet.tsv` y `RegulatorSet.tsv` son versión 13.0, `sRNABindingSiteSet.txt` versión 11.2, en `RISet_cropped.txt` y `NetworkSigmaGene.tsv` no se indica.
- Solo el archivo de sRNA (`sRNABindingSiteSet.txt`) tiene validación de columnas; los otros 4 se leen con su propio encabezado.
- Se incluyen aristas previas al promotor (para poder reconciliar con la salida vieja), que no existen biológicamente ([ADR 004](decisions.md#004--2026-11-24--transformpy)).
- Las carpetas `data/` y `gold/` no se suben por la licencia de RegulonDB.
- Faltan aristas para los sRNA y los sigma, previstos para la v1.1.
- Las 26 aristas de los genes de las subunidades a los complejos toman su evidencia de la salida vieja, sin fuente escrita ([ADR 006](decisions.md#006--2026-12-06--transformpy)).
- La evidencia `C` de RegulonDB no se registra: una fila que la mezcla con `S` o `W` cuenta por su `S` o `W`, y una fila solo con `C` detiene la corrida ([ADR 005](decisions.md#005--2026-11-27--transformpy)).
- No hay pruebas automatizadas (`tests/`): la verificación se hace con las aserciones del pipeline y con la reconciliación; las pruebas están previstas para la v1.1.

## Estructura

```text
regulondb-network-pipeline/
├── data/                  # No versionado
│   ├── raw/               # Archivos fuente de RegulonDB
│   ├── script_viejo/      # Salida vieja (solo para reconciliar)
│   └── db/                # regulondb.duckdb
├── gold/                  # No versionado: gold_arista.tsv
├── src/
│   ├── config.py          # Rutas compartidas (DB_PATH, RAW_DIR)
│   ├── extract.py         # Extracción a DuckDB y bitácora de cargas
│   ├── transform.py       # Staging, plata, oro, descartes y validaciones
│   └── reconciliar.py     # Reconciliación opcional contra la salida vieja
├── decisions.md           # Registro de decisiones (ADR)
├── README.md
├── requirements.txt
└── requirements-dev.txt
```

`data/`, `gold/` y `notebooks/` están excluidos de Git (`data/` y `gold/` por la licencia de RegulonDB).

## Fuente de los datos

Los datos son de RegulonDB y se usan bajo sus [términos de uso](https://regulondb.ccg.unam.mx/manual/aboutUs/terms-conditions). Los archivos originales se pueden descargar de [RegulonDB](https://regulondb.ccg.unam.mx), en el menú *Releases & Downloads*; `RISet_cropped.txt` es una versión recortada que recibí ya hecha. Por la licencia, este repositorio no incluye esos archivos ni `gold_arista.tsv`, que se deriva de ellos.

**Cita:** Heladia Salgado, Socorro Gama-Castro, et al. *RegulonDB v12.0: a comprehensive resource of transcriptional regulation in E. coli K-12*. Nucleic Acids Research, 2023, gkad1072. https://doi.org/10.1093/nar/gkad1072
