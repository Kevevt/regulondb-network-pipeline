# regulondb-network-pipeline

Pipeline en Python y DuckDB que ingesta los datos de regulación transcripcional de *E. coli* K-12 publicados por RegulonDB, para construir a partir de ellos su red de regulación.

**Estado actual:** el pipeline produce `gold_arista`, con 7,180 aristas de factores de transcripción (TFs). Como validación opcional, `reconciliar.py` compara esa salida con la parte de TFs de la salida vieja (7,321 aristas): 7,180 aristas coinciden; 141 son aristas de factor sigma que la vieja trae con el nombre rpoN y que el pipeline no incluye; y 30 difieren en efecto (5 de ellas también en evidencia). Cada diferencia tiene un motivo comprobado, en los datos o en el ADR 005, y ninguna queda sin explicar.

Produce el archivo `gold_arista.tsv` (no incluido en el repositorio por licencias de RegulonDB), donde cada fila representa una arista única `(regulador, regulado)` con sus atributos de regulación (7,180 aristas en total):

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
- **Método:** la construcción de la red seguirá la metodología publicada de Abasy Atlas ([Ibarra-Arellano et al., 2016](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC4885605/)).

<!-- TODO: añade 2-3 líneas en tus palabras sobre por qué importa esta red (qué pregunta biológica permite responder). Aquí es donde se nota tu formación como biotecnólogo. -->

## Estado del proyecto

| Etapa | Estado | Archivo |
|---|---|---|
| Extracción a DuckDB con bitácora de cargas | Funciona | `src/extract.py` |
| Transformación: capas staging y plata, descartes y validaciones | En desarrollo | `src/transform.py` |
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

### Salida esperada

Al terminar, el script imprime la bitácora de cargas:

<!-- TODO: pega aquí la salida real de una corrida -->

```text
=== Auditoría de Extracción Finalizada ===
```

## Decisiones de diseño

**DuckDB como almacén local.** Los 5 archivos se van a cruzar con SQL en la etapa de transformación. DuckDB corre dentro del proceso de Python, sin servidor, lee TSV directamente con `read_csv` y está optimizado para consultas analíticas.
- Frente a SQLite: también es embebida, pero almacena por filas y está pensada para cargas transaccionales, no analíticas. Además, desde Python no ofrece un lector de CSV/TSV integrado como `read_csv`.
- Frente a pandas: DuckDB persiste los datos en un archivo y permite expresar las transformaciones en SQL.

<!-- TODO: ajusta si tus razones reales fueron otras -->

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

## Limitaciones conocidas

- La fecha de los encabezados se interpreta como MM/DD/AAAA. <!-- TODO: verifica el formato en los archivos reales -->
- Las cargas no van dentro de una transacción: si falla un archivo a mitad de la extracción, los anteriores ya quedaron reemplazados.
- Solo el archivo de sRNA tiene validación de columnas; los otros 4 se leen con su propio encabezado.

## Estructura

```text
regulondb-network-pipeline/
├── data/                  # No versionado
│   ├── raw/               # Archivos fuente de RegulonDB
│   └── db/                # regulondb.duckdb
├── src/
│   ├── config.py          # Rutas compartidas (DB_PATH, RAW_DIR)
│   ├── extract.py         # Extracción a DuckDB y bitácora de cargas
│   └── transform.py       # Staging, plata, descartes y validaciones
├── requirements.txt
└── requirements-dev.txt
```

`data/` y `notebooks/` están excluidos de Git.

## Fuente de los datos

Los datos son de RegulonDB y se usan bajo sus [términos de uso](https://regulondb.ccg.unam.mx/manual/aboutUs/terms-conditions). Los archivos originales se pueden descargar de [RegulonDB](https://regulondb.ccg.unam.mx), en el menú *Releases & Downloads*; `RISet_cropped.txt` es una versión recortada que recibí ya hecha. Por la licencia, este repositorio no incluye los datos ni `gold_arista.tsv`, que se deriva de ellos.

**Cita:** Heladia Salgado, Socorro Gama-Castro, et al. *RegulonDB v12.0: a comprehensive resource of transcriptional regulation in E. coli K-12*. Nucleic Acids Research, 2023, gkad1072. https://doi.org/10.1093/nar/gkad1072
