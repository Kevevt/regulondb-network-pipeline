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

def crear_reconciliacion_arista(con):
    """
    Materializa la tabla reconciliacion_arista cruzando gold_arista y tf_arista.
    Clasifica el origen, conserva los atributos de ambos lados y documenta
    el motivo (con referencia a ADR) para toda diferencia de origen, efecto o evidencia.

    Valida que:
    - completitud: ambas + solo_vieja == total en tf_arista y ambas + solo_oro == total en gold_arista.
    - unicidad: filas totales = pares distintos (regulador, regulado).
    - validez: ninguna diferencia (origen, efecto o evidencia) quede sin motivo explicado.
    """
    con.sql("""
        CREATE OR REPLACE TABLE reconciliacion_arista AS
        WITH clasificacion AS (
            SELECT
                COALESCE(g.regulador, t.regulador) AS regulador,
                COALESCE(g.regulado, t.regulado) AS regulado,
                g.efecto AS efecto_oro,
                t.efecto AS efecto_vieja,
                g.evidencia AS evidencia_oro,
                t.evidencia AS evidencia_vieja,
                CASE
                    WHEN g.regulador IS NULL THEN 'solo_vieja'
                    WHEN t.regulador IS NULL THEN 'solo_oro'
                    ELSE 'ambas'
                END AS origen
            FROM gold_arista g
            FULL OUTER JOIN tf_arista t
                ON g.regulador = t.regulador
                AND g.regulado = t.regulado
        ),
        sigmas_unicos AS (
            SELECT DISTINCT
                "1)sigmaName" AS sigma,
                "2)regulatedName" AS regulado
            FROM raw_sigmas
        )
        SELECT
            c.regulador,
            c.regulado,
            c.origen,
            c.efecto_oro,
            c.efecto_vieja,
            c.evidencia_oro,
            c.evidencia_vieja,
            NULLIF(
                CONCAT_WS(
                    ' + ',
                    CASE
                        WHEN c.origen = 'solo_vieja' AND s.sigma IS NOT NULL
                            THEN 'par-sigma-gen'
                    END,
                    CASE
                        WHEN c.origen = 'ambas' AND c.efecto_oro = '?' AND c.efecto_vieja = '-'
                            THEN 'efecto-oro-interrogacion-vs-negativo (ADR 005)'
                        WHEN c.origen = 'ambas' AND c.efecto_oro = '+' AND c.efecto_vieja = '+-'
                            THEN 'efecto-dual-pierde-negativo (ADR 005, Pierdo 1)'
                    END,
                    CASE
                        WHEN c.origen = 'ambas' AND c.evidencia_oro = 'sin evidencia' AND c.evidencia_vieja = 'W'
                            THEN 'evidencia-w-a-sin-evidencia (ADR 005, Decisión 3)'
                    END
                ),
                ''
            ) AS motivo
        FROM clasificacion c
        LEFT JOIN sigmas_unicos s
            ON c.regulado = s.regulado
            AND s.sigma = CASE WHEN c.regulador = 'rpoN' THEN 'sigma54' ELSE c.regulador END
    """)

    # 1. Completitud: todos los registros de tf_arista y gold_arista están contabilizados
    ambas, solo_vieja, solo_oro = con.sql("""
        SELECT
            COUNT(*) FILTER (WHERE origen = 'ambas'),
            COUNT(*) FILTER (WHERE origen = 'solo_vieja'),
            COUNT(*) FILTER (WHERE origen = 'solo_oro')
        FROM reconciliacion_arista
    """).fetchone()

    rec_vieja = ambas + solo_vieja
    rec_oro = ambas + solo_oro

    total_tf_arista, total_gold_arista = con.sql("""
        SELECT
            (SELECT COUNT(*) FROM tf_arista),
            (SELECT COUNT(*) FROM gold_arista)
    """).fetchone()

    if rec_vieja != total_tf_arista or rec_oro != total_gold_arista:
        raise ValueError(
            f"Falla de completitud en reconciliacion_arista: "
            f"vieja ({rec_vieja} != {total_tf_arista}), "
            f"oro ({rec_oro} != {total_gold_arista})."
        )

    # 2. Unicidad: filas totales = pares distintos (regulador, regulado)
    real = con.sql("SELECT COUNT(*) FROM reconciliacion_arista").fetchone()[0]

    esperado = con.sql("""
        WITH pares_distintos AS (
            SELECT regulador, regulado
            FROM reconciliacion_arista
            GROUP BY regulador, regulado
        )
        SELECT COUNT(*) FROM pares_distintos
    """).fetchone()[0]

    if real != esperado:
        raise ValueError(
            f"Falla de unicidad en reconciliacion_arista: "
            f"{real} filas totales != {esperado} pares distintos (regulador, regulado)."
        )

    # 3. Validez: cada diferencia (origen, efecto y evidencia) tiene su motivo explicado
    condicion_sin_explicar = """
        (origen != 'ambas' AND motivo IS NULL)
        OR (origen = 'ambas' AND efecto_oro IS DISTINCT FROM efecto_vieja AND COALESCE(motivo, '') NOT LIKE '%efecto-%')
        OR (origen = 'ambas' AND evidencia_oro IS DISTINCT FROM evidencia_vieja AND COALESCE(motivo, '') NOT LIKE '%evidencia-%')
    """

    sin_explicar = con.sql(f"""
        SELECT COUNT(*)
        FROM reconciliacion_arista
        WHERE {condicion_sin_explicar}
    """).fetchone()[0]

    if sin_explicar != 0:
        ejemplo = con.sql(f"""
            SELECT regulador, regulado, origen, efecto_oro, efecto_vieja, evidencia_oro, evidencia_vieja
            FROM reconciliacion_arista
            WHERE {condicion_sin_explicar}
            LIMIT 1
        """).fetchone()

        raise ValueError(
            f"Falla de validez en reconciliacion_arista: "
            f"{sin_explicar} filas con diferencia sin explicar. Ejemplo: {ejemplo}"
        )

    conteo_motivos = con.sql("""
        SELECT motivo, COUNT(*) AS total
        FROM reconciliacion_arista
        GROUP BY motivo
        ORDER BY total DESC
    """).fetchall()

    print("=== Auditoría: reconciliacion_arista ===")
    print(f"Ambas: {ambas} | Solo vieja: {solo_vieja} | Solo oro: {solo_oro}")
    print(f"Cuadre tf_arista (ambas + solo_vieja): {rec_vieja} / {total_tf_arista}")
    print(f"Cuadre gold_arista (ambas + solo_oro): {rec_oro} / {total_gold_arista}")
    print(f"Diferencias sin explicar: {sin_explicar}")
    print("Desglose por motivo:")
    for motivo, total in conteo_motivos:
        etiqueta = motivo if motivo is not None else "NULL (sin diferencias)"
        print(f"  - {etiqueta}: {total}")


if __name__ == "__main__":
    with duckdb.connect(DB_PATH) as con:
        cargar_salida_vieja(con)
        crear_tf_arista(con)
        crear_reconciliacion_arista(con)

