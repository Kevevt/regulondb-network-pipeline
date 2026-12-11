"""Módulo para la transformación de datos crudos (Raw) a la Capa Silver en DuckDB."""

import duckdb
from config import DB_PATH, GOLD_ARISTA_PATH

def crear_silver_gen_operon(con):
    """Crea la vista staging y la tabla 'silver_gen_operon' (gen -> operón).

    Registra los genes defectuosos en 'silver_descartes' de forma idempotente
    y ejecuta comprobaciones de calidad y del invariante real.
    """
    # 1. Vista Staging: Desanidar, TRIM() y clasificar con CASE WHEN
    con.sql("""
        CREATE OR REPLACE VIEW stg_operones_desanidados AS
        WITH desanidado AS (
            SELECT 
                TRIM(unnest(string_split(COALESCE("7)operonGenes", ''), ';'))) AS gen,
                "1)operonId" AS operon_id,
                "2)operonName" AS operon_name
            FROM raw_operones
        )
        SELECT 
            gen,
            operon_id,
            operon_name,
            CASE 
                WHEN gen IS NULL OR gen IN ('', '-') THEN 'gen vacío o guion en OperonSet'
                ELSE NULL
            END AS motivo
        FROM desanidado;
    """)

    # 2. Tabla Plata (silver_gen_operon)
    con.sql("""
        CREATE OR REPLACE TABLE silver_gen_operon AS
        SELECT 
            gen,
            operon_id,
            operon_name
        FROM stg_operones_desanidados
        WHERE motivo IS NULL;
    """)

    # 3. Descartes: Crear tabla si no existe, borrar previos e insertar
    con.sql("""
        CREATE TABLE IF NOT EXISTS silver_descartes (
            fuente VARCHAR,
            identificador VARCHAR,
            valor VARCHAR,
            motivo VARCHAR
        );
    """)
    # 4. Descartes: borrar previos e insertar nuevo registro para silver_gen_operon
    con.sql("""
            DELETE FROM silver_descartes 
            WHERE fuente = 'OperonSet'
    """)

    con.sql("""
        INSERT INTO silver_descartes (fuente, identificador, valor, motivo)
        SELECT 
            'OperonSet' AS fuente,
            operon_id AS identificador,
            gen AS valor,
            motivo
        FROM stg_operones_desanidados
        WHERE motivo IS NOT NULL;
    """)

    # 5. Validación 1: Aserción de Llave Primaria (Gen Único en Plata)
    unicos_plata, total_plata = con.sql(
        "SELECT COUNT(DISTINCT gen), COUNT(*) FROM silver_gen_operon"
    ).fetchone()

    if unicos_plata != total_plata:
        raise ValueError(
            f"Falla de Llave Primaria en silver_gen_operon: "
            f"{unicos_plata} genes únicos != {total_plata} filas totales."
        )

    # 6. Validación 2: Invariante Real contra la fuente raw_operones
    operones_raw = con.sql(
        'SELECT COUNT(DISTINCT "1)operonId") FROM raw_operones'
    ).fetchone()[0]

    operones_stg = con.sql(
        "SELECT COUNT(DISTINCT operon_id) FROM stg_operones_desanidados"
    ).fetchone()[0]

    total_descartes = con.sql(
        "SELECT COUNT(*) FROM silver_descartes WHERE fuente = 'OperonSet'"
    ).fetchone()[0]

    print("=== Auditoría: silver_gen_operon ===")
    print(f"Operones Únicos en Raw:       {operones_raw}")
    print(f"Operones Únicos en Staging:   {operones_stg}")
    print(f"Genes Válidos en Plata:        {total_plata}")
    print(f"Descartes de OperonSet:        {total_descartes}")

    if operones_raw != operones_stg:
        raise ValueError(
            f"Falla de Invariante Fuente: {operones_raw} operones en raw_operones "
            f"!= {operones_stg} operones procesados en Staging."
        )


def crear_silver_reguladores_lookup(con):
    """ Materializa la tabla 'silver_reguladores_lookup' y audita su llave primaria.
    """
    # 1. Vista Staging: Añadir prioridad 1 al nombre oficial y prioridad 2 a los sinonimos
    con.sql("""
        CREATE OR REPLACE VIEW stg_reguladores_lookup AS
        WITH todos_los_nombres AS (
            SELECT 
                "1)regulatorId" AS regulador_id,
                "2)regulatorName" AS regulador_name,
                TRIM("2)regulatorName") AS tf_buscado,
                "5)geneCodingForRegulator" AS gene_coding,
                1 AS prioridad
            FROM raw_reguladores

            UNION ALL

            SELECT 
                "1)regulatorId" AS regulador_id,
                "2)regulatorName" AS regulador_name,
                TRIM(unnest(string_split("3)regulatorSynonyms", ';'))) AS tf_buscado,
                "5)geneCodingForRegulator" AS gene_coding,
                2 AS prioridad
            FROM raw_reguladores
        ),
        calcular_ambiguedad AS (
            SELECT 
                tf_buscado,
                prioridad,
                COUNT(DISTINCT(regulador_id)) AS n_reguladores
                FROM todos_los_nombres
                WHERE tf_buscado IS NOT NULL AND tf_buscado != '' AND tf_buscado != '-'
                GROUP BY tf_buscado, prioridad
        )
        SELECT 
            t.regulador_id,
            t.regulador_name,
            t.tf_buscado,
            t.gene_coding,
            t.prioridad,
            (c.n_reguladores > 1) AS es_ambiguo
        FROM todos_los_nombres t
        INNER JOIN calcular_ambiguedad c
            ON t.tf_buscado = c.tf_buscado 
            AND t.prioridad = c.prioridad
        QUALIFY ROW_NUMBER() OVER (PARTITION BY t.tf_buscado ORDER BY t.prioridad ASC, t.regulador_id ASC) = 1;
        """)

    # 2. Tabla Plata (silver_reguladores_lookup)
    con.sql("""
        CREATE OR REPLACE TABLE silver_reguladores_lookup AS
        SELECT
            regulador_id,
            regulador_name,
            tf_buscado,
            gene_coding,
            prioridad,
            es_ambiguo
        FROM stg_reguladores_lookup;
    """)

    # 3. Validación: Aserción de Llave Primaria (tf_buscado)
    unicos_plata, total_plata = con.sql(
        "SELECT COUNT(DISTINCT tf_buscado), COUNT(*) FROM silver_reguladores_lookup"
    ).fetchone()

    if unicos_plata != total_plata:
        raise ValueError(
            f"Falla de Llave Primaria en silver_reguladores_lookup: "
            f"{unicos_plata} claves únicas != {total_plata} filas totales."
        )
    
def crear_silver_ri(con):
    """ Materializa la tabla silver_ri, al enriquecer raw_ri con regulador y operón, y marca el motivo de descarte """
    # 1. Vista Staging: rowid, TRIM(), enriquecer raw_ri y clasificar con CASE WHEN
    con.sql("""
        CREATE OR REPLACE VIEW stg_ri AS
        WITH ri_limpio AS (
        SELECT
            CAST(rowid AS VARCHAR) AS identificador,
            TRIM("4)tfName") AS tf,
            TRIM("16)firstGene") AS first_gene,
            "11)riFunction" AS ri_function,
            "20)tfrsEvidence" AS tfrs_evidence,
            "21)riEvidence" AS ri_evidence

        FROM raw_ri
            )
        SELECT
            r.identificador,
            r.tf,
            reguladores.gene_coding,
            r.first_gene,
            r.ri_function,
            r.tfrs_evidence,
            r.ri_evidence,
            reguladores.regulador_id,
            g.operon_id,

        -- Se audita primero el TF antes que el gen
        CASE
            WHEN r.tf IS NULL OR r.tf IN ('', '-') THEN 'TF vacío o guion'
            WHEN reguladores.regulador_id IS NULL OR reguladores.regulador_id IN ('', '-') THEN 'TF no está en el lookup'
            WHEN reguladores.es_ambiguo IS True THEN 'TF ambiguo'
            WHEN r.first_gene IS NULL OR r.first_gene IN ('', '-') THEN 'firstGene vacío o guion'
            WHEN g.gen IS NULL THEN 'firstGene sin operón'
        END AS motivo
        FROM ri_limpio r
        LEFT JOIN silver_reguladores_lookup reguladores ON r.tf = reguladores.tf_buscado
        LEFT JOIN silver_gen_operon g ON r.first_gene = g.gen
    """)

    # 2. Tabla Plata (silver_ri)
    con.sql("""
        CREATE OR REPLACE TABLE silver_ri AS
        SELECT 
            identificador,
            tf,
            gene_coding,
            first_gene,
            ri_function,
            tfrs_evidence,
            ri_evidence,
            regulador_id,
            operon_id
        FROM stg_ri
        WHERE motivo IS NULL;
    """)

    # 3. Descartes: borrar previos e insertar nuevo registro para silver_descartes
    con.sql("""
            DELETE FROM silver_descartes 
            WHERE fuente = 'RISet'
    """)
    
    con.sql("""
            INSERT INTO silver_descartes (fuente, identificador, valor, motivo)
            SELECT 
                'RISet' AS fuente,
                identificador AS identificador,
                -- cada dato se toma exactamente de la columna que causó el descarte. Sin ELSE a propósito: un motivo nuevo queda en NULL
                CASE
                    WHEN motivo LIKE 'TF%' THEN tf
                    WHEN motivo LIKE 'firstGene%' THEN first_gene
                END AS valor,
                motivo
            FROM stg_ri
            WHERE motivo IS NOT NULL;
    """)
    

    # 4. Validación 1: Aserción de coincidencia por id 
    unicos, total = con.sql(
        "SELECT COUNT(DISTINCT identificador), COUNT(*) FROM stg_ri"
    ).fetchone()

    if unicos != total:
        raise ValueError(
            f"Ha ocurrido un fan-out en stg_ri: "
            f"{unicos} id únicos != {total} filas totales."
        )

    con.sql("""
                SELECT 
                    COALESCE(motivo, 'Válido') AS motivo,
                    COUNT(*) AS total
                FROM stg_ri
                GROUP BY motivo
                ORDER BY total DESC
        """).show()

    # 6. Validación 2: Conservación de filas entre Staging y Plata (silver_ri)
    ri_stg = con.sql("""
            SELECT COUNT(*) FROM stg_ri
    """).fetchone()[0]

    ri_silver = con.sql("""
            SELECT COUNT(*) FROM silver_ri
    """).fetchone()[0]

    total_descartes = con.sql(
        "SELECT COUNT(*) FROM silver_descartes WHERE fuente = 'RISet'"
    ).fetchone()[0]

    if ri_silver + total_descartes != ri_stg:
        raise ValueError(
            f"Falla de conservación en silver_ri: {ri_silver} válidas + {total_descartes} descartes "
            f"({ri_silver + total_descartes}) != {ri_stg} filas en Staging."
        )

    print("=== Auditoría: silver_ri ===")
    print(f"filas en stg_ri:        {ri_stg}")
    print(f"filas Válidas en Plata: {ri_silver}")
    print(f"Descartes de RISet:     {total_descartes}")

def crear_silver_ri_gen(con):
    """ Materializa la tabla silver_ri_gen, al expandir silver_ri con la interacción con 
    todos los genes de un operon donde cada fila es un RI y gen regulado
    """

    # 1. Crea la tabla silver_ri_gen
    con.sql("""
    CREATE OR REPLACE TABLE silver_ri_gen AS
    SELECT
        r.identificador,
        r.tf,
        r.gene_coding AS gene_coding_tf,
        r.first_gene,
        o.gen AS gen_regulado,
        o.operon_name,
        r.ri_function,
        r.tfrs_evidence,
        r.ri_evidence,
        r.regulador_id,
        r.operon_id
    FROM silver_ri r
    LEFT JOIN silver_gen_operon o ON r.operon_id = o.operon_id;
    """)

    # 2. Validación 1: conteo esperado de la expansión
    esperado = con.sql("""
    WITH conteo_operones AS(
        SELECT
            operon_id,
        COUNT(*) AS num_genes
        FROM silver_gen_operon
        GROUP BY operon_id 
    )
    
    SELECT
        SUM(o.num_genes) AS total
    FROM silver_ri r
    LEFT JOIN conteo_operones o ON r.operon_id = o.operon_id;
    """).fetchone()[0]

    real = con.sql("""
    SELECT
    COUNT(*)
    FROM silver_ri_gen
    """).fetchone()[0]

    if esperado != real:
        raise ValueError(
            f"Falla de expansión 1:N en silver_ri_gen: "
            f"{real} filas materializadas != {esperado} interacciones RI-gen esperadas."
        )
    
    print("=== Auditoría: silver_ri_gen ===")
    print(f"Interacciones RI-gen esperadas: {esperado}")
    print(f"Filas creadas en silver_ri_gen: {real}")

def crear_silver_arista(con):
    """
    Materializa la tabla silver_arista con una fila única por par regulador-regulado y su efecto y evidencia.
    Recibe las interacciones individuales desde silver_ri_gen. Valida que no existan pares duplicados,
    que ri_function, ri_evidence y tfrs_evidence no tengan nulos (o vengan con valores nuevos) y que SUM(n) coincida con el total de filas de silver_ri_gen
    """
    # Crea la tabla silver_arista
    con.sql("""
    CREATE OR REPLACE TABLE silver_arista AS
    WITH conteo_por_par AS (
    SELECT
        regulador_id,
        gene_coding_tf,
        gen_regulado,
        COUNT(*) FILTER (WHERE CONCAT(ri_evidence, tfrs_evidence) LIKE '%|S]%') AS n_s,
        COUNT(*) FILTER (WHERE CONCAT(ri_evidence, tfrs_evidence) LIKE '%|W]%') AS n_w,
        COUNT(*) FILTER (WHERE CONCAT(ri_evidence, tfrs_evidence) IN ('--')) AS n_guiones,
        COUNT(*) FILTER (WHERE ri_function = 'activator') AS n_act,
        COUNT(*) FILTER (WHERE ri_function = 'repressor') AS n_rep,
        COUNT(*) FILTER (WHERE ri_function = 'unknown') AS n_unk,
        COUNT(*) AS n
    FROM silver_ri_gen
    GROUP BY regulador_id, gene_coding_tf, gen_regulado
    )
    SELECT
        regulador_id,
        gene_coding_tf,
        gen_regulado,
        n,
        CASE
            WHEN n_act >= 1 AND n_rep >= 1 THEN '+-'
            WHEN n_act >= 1 THEN '+'
            WHEN n_rep >= 1 THEN '-'
            WHEN n_unk >= 1 THEN '?'
        END AS efecto,
        CASE
            WHEN n_s > 0 THEN 'S'
            WHEN n_w > 0 THEN 'W'
            WHEN n_guiones > 0 THEN 'sin evidencia'
        END AS evidencia
    FROM conteo_por_par
    """)

    # 2.  Validación 1: filas de silver_arista = pares distintos de silver_ri_gen
    real = con.sql("""
        SELECT
            COUNT(*)
            FROM silver_arista
    """).fetchone()[0]

    esperado = con.sql("""
        WITH pares_unicos AS (
            SELECT regulador_id, gen_regulado
            FROM silver_ri_gen
            GROUP BY regulador_id, gen_regulado
        )
        SELECT COUNT(*)
        FROM pares_unicos
    """).fetchone()[0]

    if esperado != real:
        raise ValueError(
            f"Falla de pares unicos en silver_arista: "
            f"{real} filas materializadas != {esperado} pares unicos en silver_ri_gen."
        )
    print("=== Auditoría: silver_arista (pares únicos) ===")
    print(f"Pares únicos esperados: {esperado}")
    print(f"Filas creadas en silver_arista: {real}")

    # 3.  Validación 2: SUM(n) = filas de silver_ri_gen
    real = con.sql("""
        SELECT
            SUM(n)
        FROM silver_arista
    """).fetchone()[0]

    esperado = con.sql("""
        SELECT
            COUNT(*)
        FROM silver_ri_gen
    """).fetchone()[0]

    if esperado != real:
        raise ValueError(
            f"Falla de conteo de interacciones en silver_arista: "
            f"SUM(n) ({real}) != {esperado} filas en silver_ri_gen."
        )
    print("=== Auditoría: silver_arista (total interacciones) ===")
    print(f"Interacciones esperadas (silver_ri_gen): {esperado}")
    print(f"Suma de n en silver_arista: {real}")

    # 4.  Validación 3: 0 filas con ri_function fuera de catálogo o nulo
    raros_funcion = con.sql("""
        SELECT
            COUNT(*)
        FROM silver_ri_gen
        WHERE ri_function NOT IN ('activator', 'repressor', 'unknown')
           OR ri_function IS NULL
    """).fetchone()[0]

    if raros_funcion > 0:
        raise ValueError(
            f"Falla de dominio en silver_ri_gen: "
            f"se encontraron {raros_funcion} filas con ri_function inesperado o nulo."
        )

    print("=== Auditoría: silver_ri_gen en ri_function ===")
    print(f"Filas con ri_function inesperado o nulo: {raros_funcion}")

    # 5.  Validación 4: 0 filas con evidencia fuera de catálogo o nula
    raros_evidencia = con.sql("""
        SELECT
            COUNT(*)
        FROM silver_ri_gen
        WHERE NOT (
            CONCAT(ri_evidence, tfrs_evidence) LIKE '%|S]%'
            OR CONCAT(ri_evidence, tfrs_evidence) LIKE '%|W]%'
            OR CONCAT(ri_evidence, tfrs_evidence) = '--'
        )
           OR ri_evidence IS NULL
           OR tfrs_evidence IS NULL
    """).fetchone()[0]

    if raros_evidencia > 0:
        raise ValueError(
            f"Falla de dominio en silver_ri_gen: "
            f"se encontraron {raros_evidencia} filas con evidencia inesperada o nula."
        )

    print("=== Auditoría: silver_ri_gen evidencia ===")
    print(f"Filas con evidencia inesperada o nula: {raros_evidencia}")

def crear_silver_complejo_subunidad(con):
    """
    Materializa la tabla silver_complejo_subunidad con 
    una fila por cada gen de subunidad de cada complejo.

    Incluye: regulador_id, complejo_name, gene_coding_tf y gen_subunidad.
    Los complejos (p. ej., rcsB;rcsA) se toman de la columna gene_coding_tf
    de silver_arista; gen_subunidad sale de partir gene_coding_tf por ';' y
    complejo_name se enriquece con silver_reguladores_lookup.

    Valida que:
    - los complejos de silver_arista = nombres distintos en la tabla,
    - filas totales = pares distintos (regulador_id, gen_subunidad),
    - no haya nombres de complejo nulos ni genes mal formados.
    """

    # Crea la tabla silver_complejo_subunidad
    con.sql("""
    CREATE OR REPLACE TABLE silver_complejo_subunidad AS
        WITH agrupa_complejos AS (
        SELECT
        regulador_id,
        gene_coding_tf
        FROM silver_arista
        WHERE gene_coding_tf LIKE '%;%'
        GROUP BY regulador_id, gene_coding_tf 
        )
        SELECT
        ac.regulador_id,
        re.regulador_name AS complejo_name,
        ac.gene_coding_tf,
        UNNEST(string_split(ac.gene_coding_tf, ';')) AS gen_subunidad
        FROM agrupa_complejos ac
        LEFT JOIN silver_reguladores_lookup re ON ac.regulador_id = re.regulador_id AND re.prioridad = 1
    """)

    # Calcula métricas de auditoría para validar la tabla
    esperado_complejos = con.sql("""
            WITH complejos AS (SELECT
            regulador_id
            FROM silver_arista
            WHERE gene_coding_tf LIKE '%;%'
            GROUP BY regulador_id)
            SELECT
            COUNT(*)
            FROM complejos
                """).fetchone()[0]

    real_complejos = con.sql("""
            SELECT
                COUNT(DISTINCT complejo_name)
            FROM silver_complejo_subunidad
                """).fetchone()[0]
    
    pares_distintos = con.sql("""
            WITH pares_distintos AS (
                SELECT
                regulador_id,
                gen_subunidad
                FROM silver_complejo_subunidad
                GROUP BY regulador_id, gen_subunidad
                )
            SELECT
                COUNT(*)
            FROM pares_distintos
                """).fetchone()[0]

    real_filas = con.sql("""
      SELECT
        COUNT(*)
        FROM silver_complejo_subunidad 
    """).fetchone()[0]

    raro_complejo, raro_genes = con.sql("""
            SELECT
            COUNT(*) FILTER (WHERE complejo_name IS NULL) AS nombres_nulos,
            COUNT(*) FILTER (
                WHERE gen_subunidad IS NULL
                   OR gen_subunidad = ''
                   OR gen_subunidad != TRIM(gen_subunidad)
        ) AS genes_raros
        FROM silver_complejo_subunidad
    """).fetchone()

    # Completitud: que no se pierdan complejos respecto a silver_arista
    if esperado_complejos != real_complejos:
        raise ValueError(
            f"Falla de completitud en silver_complejo_subunidad: "
            f"{esperado_complejos} complejos de silver_arista != {real_complejos} nombres distintos en silver_complejo_subunidad."
        )

    # Unicidad: sin pares (regulador_id, gen_subunidad) duplicados
    if real_filas != pares_distintos:
        raise ValueError(
            f"Falla de unicidad en silver_complejo_subunidad: "
            f"{real_filas} filas totales != {pares_distintos} pares distintos (regulador_id, gen_subunidad)."
        )

    # Validez: sin nombres de complejo nulos ni genes mal formados
    if raro_complejo != 0 or raro_genes != 0:
        raise ValueError(
            f"Falla de validez en silver_complejo_subunidad: "
            f"{raro_complejo} nombres nulos, {raro_genes} mal formados."
        )

    print("=== Auditoría: silver_complejo_subunidad ===")
    print(f"Complejos esperados (silver_arista): {esperado_complejos}")
    print(f"Complejos distintos en tabla: {real_complejos}")
    print(f"Filas creadas (subunidades): {real_filas}")
    print(f"Pares distintos (regulador_id, gen_subunidad): {pares_distintos}")
    print(f"Nombres nulos: {raro_complejo} | Genes mal formados: {raro_genes}")

def crear_gold_arista(con):
    """
    Materializa la tabla gold_arista con 
    una fila por cada par regulador-regulado.
    Incluye: regulador, regulado, efecto y evidencia.
    Recibe las aristas desde silver_arista y el cambio de los complejos a nombre de RegulonDB
    vienen de silver_complejo_subunidad.
    Agrega: una arista gen de subunidad → complejo por cada fila de silver_complejo_subunidad
    con efecto + y evidencia S
    

    Valida que:
    - ningún par regulador-regulado se repita,
    - filas totales = filas de silver_arista + silver_complejo_subunidad 
    - no haya reguladores nulos ni complejos sin renombrar (con ;)
    """

    con.sql("""
        CREATE OR REPLACE TABLE gold_arista AS
        WITH agrupar_nombres AS(
        SELECT
            regulador_id,
            complejo_name
            FROM silver_complejo_subunidad
            GROUP BY regulador_id, complejo_name
        )
        SELECT
            COALESCE(ag.complejo_name, sil.gene_coding_tf) AS regulador,
            sil.gen_regulado AS regulado,
            sil.efecto,
            sil.evidencia
            FROM silver_arista sil
            LEFT JOIN agrupar_nombres ag ON ag.regulador_id = sil.regulador_id
     
        UNION ALL

        SELECT
             gen_subunidad AS regulador,
             complejo_name AS regulado,
             '+' AS efecto,
             'S' AS evidencia
        FROM silver_complejo_subunidad
    """)

    # Completitud y Unicidad: filas de gold_arista = filas de silver_arista + filas de silver_complejo_subunidad 
    # y pares distintos (regulador, regulado)
    filas_silver = con.sql("""
        SELECT
            COUNT(*)
        FROM silver_arista
    """).fetchone()[0]

    filas_silver_complejo = con.sql("""
        SELECT
            COUNT(*)
        FROM silver_complejo_subunidad
    """).fetchone()[0]

    total_filas = con.sql("""
        SELECT
            COUNT(*)
        FROM gold_arista
    """).fetchone()[0]

    pares_distintos = con.sql("""
        WITH pares AS (
            SELECT regulador, regulado
            FROM gold_arista
            GROUP BY regulador, regulado
        )
        SELECT COUNT(*)
        FROM pares
    """).fetchone()[0]

    regulador_nulo, regulador_sin_renombrar = con.sql("""
        SELECT
            COUNT(*) FILTER (WHERE regulador IS NULL) AS reguladores_nulos,
            COUNT(*) FILTER (WHERE regulador LIKE '%;%') AS reguladores_con_pyc
        FROM gold_arista
    """).fetchone()

    if total_filas != filas_silver + filas_silver_complejo:
        raise ValueError(
            f"Falla de conteo en gold_arista: "
            f"{total_filas} filas != {filas_silver + filas_silver_complejo} filas esperadas (silver_arista + silver_complejo_subunidad)."
        )

    if total_filas != pares_distintos:
        raise ValueError(
            f"Falla de unicidad en gold_arista: "
            f"{total_filas} filas totales != {pares_distintos} pares distintos (regulador, regulado)."
        )

    # Validez: sin reguladores nulos ni complejos sin renombrar (con ';')
    if regulador_nulo != 0 or regulador_sin_renombrar != 0:
        raise ValueError(
            f"Falla de validez en gold_arista: "
            f"{regulador_nulo} reguladores nulos, "
            f"{regulador_sin_renombrar} complejos sin renombrar (con ';')."
        )  

    print("=== Auditoría: gold_arista ===")
    print(f"Filas esperadas (silver_arista + silver_complejo_subunidad): {filas_silver + filas_silver_complejo}")
    print(f"Filas creadas en gold_arista: {total_filas}")
    print(f"Pares distintos (regulador, regulado): {pares_distintos}")
    print(f"Reguladores nulos: {regulador_nulo} | Complejos sin renombrar: {regulador_sin_renombrar}")

def crear_arista_archivo(con):
    """
    Crea el archivo gold_arista.tsv
    """
    con.sql(rf"""
            COPY (
                SELECT
                    regulador,
                    regulado,
                    efecto,
                    evidencia
                FROM gold_arista
                ORDER BY regulador, regulado, efecto, evidencia
            ) TO '{GOLD_ARISTA_PATH.as_posix()}' (HEADER, DELIMITER '\t');
        """)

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


def ejecutar_transformacion(con):
    """Orquesta la ejecución modular de las tablas Silver."""
    crear_silver_gen_operon(con)
    crear_silver_reguladores_lookup(con)
    crear_silver_ri(con)
    crear_silver_ri_gen(con)
    crear_silver_arista(con)
    crear_silver_complejo_subunidad(con)
    crear_gold_arista(con)
    crear_arista_archivo(con)
    crear_tf_arista(con)


if __name__ == "__main__":
    conexion = duckdb.connect(str(DB_PATH))

    try:
        ejecutar_transformacion(conexion)
        print("\n¡Transformación ejecutada con éxito!")
    finally:
        conexion.close()