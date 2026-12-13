from pathlib import Path
import duckdb
from config import DB_PATH, VIEJA_DIR

def cargar_salida_vieja(con, ruta_archivo=VIEJA_DIR,all_varchar=True):
    vieja_data = Path(ruta_archivo)
    archivo = vieja_data/"Aristas_Completas_Final_Correx.tsv"

    relacion = con.read_csv(
    str(archivo),
    delimiter="\t",
    header=True,
    skiprows=1,
    all_varchar=all_varchar,
    )

    con.sql("CREATE OR REPLACE TABLE raw_salida_vieja AS SELECT * FROM relacion")

    # Cuenta filas de datos en el archivo (descontando las 2 líneas iniciales)
    with open(archivo, encoding="utf-8") as f:
        filas_archivo = sum(1 for linea in f if linea.strip()) - 2

    filas_tabla = con.sql("SELECT COUNT(*) FROM raw_salida_vieja").fetchone()[0]

    # Valida completitud: filas en DuckDB == filas de datos en el TSV
    if filas_tabla != filas_archivo:
        raise ValueError(
            f"Falla de conteo en raw_salida_vieja: "
            f"{filas_tabla} filas en tabla != {filas_archivo} filas en archivo."
        )

    print("=== Auditoría: raw_salida_vieja ===")
    print(f"Filas esperadas (archivo): {filas_archivo}")
    print(f"Filas cargadas en tabla: {filas_tabla}")

def crear_tf_arista(con):
    """
    Materializa la tabla tf_arista con 
    una fila por cada tf-regulado.
    Incluye: tf, regulado, efecto y evidencia.
    Recibe los tf desde raw_reguladores y realiza una union tf = regulador de raw_salida_vieja.
    
    Valida que:
    - filas totales = pares distintos (regulador, regulado).
    """

    con.sql("""
    CREATE OR REPLACE TABLE tf_arista AS
    WITH todos_los_nombres AS (
        SELECT 
            TRIM("2)regulatorName") AS tf_buscado
        FROM raw_reguladores
        WHERE "4)regulatorType" = 'transcriptionFactor'

        UNION ALL

        SELECT
            TRIM(unnest(string_split("5)geneCodingForRegulator", ';'))) AS tf_buscado
        FROM raw_reguladores
        WHERE "4)regulatorType" = 'transcriptionFactor'
    ),
    nombres_agrupados AS (
        SELECT
            tf_buscado
        FROM todos_los_nombres
        WHERE tf_buscado IS NOT NULL AND tf_buscado != '' AND tf_buscado != '-'
        GROUP BY tf_buscado
    )
    SELECT
        nomb.tf_buscado AS regulador,
        raw."2)Regulated" AS regulado,
        raw."3)Effect" AS efecto,
        raw."4)Evidence" AS evidencia
    FROM nombres_agrupados nomb
    INNER JOIN raw_salida_vieja raw ON nomb.tf_buscado = raw."1)Regulator"
    """)

    # Validez: total filas = pares distintos
    real = con.sql("""
        SELECT
            COUNT(*)
        FROM tf_arista
    """).fetchone()[0]

    esperado = con.sql("""
        WITH pares_distintos AS (
        SELECT
            regulador, regulado
        FROM tf_arista
        GROUP BY regulador, regulado
        )
        SELECT
            COUNT(*) AS total_filas
        FROM pares_distintos
    """).fetchone()[0]

    if real != esperado:
        raise ValueError(
            f"Falla de validez en tf_arista: "
            f"{real} filas totales != {esperado} pares distintos (regulador, regulado)."
        )  

    print("=== Auditoría: tf_arista ===")
    print(f"Filas creadas en tf_arista: {real}")
    print(f"Pares distintos (regulador, regulado) en tf_arista: {esperado}")

if __name__ == "__main__":
    with duckdb.connect(DB_PATH) as con:
        cargar_salida_vieja(con)
        crear_tf_arista(con)

