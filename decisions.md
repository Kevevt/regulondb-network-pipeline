## 001 · 2026-11-18 · transform.py

**Contexto:** `raw_ri` nombra al TF a veces por su nombre oficial y a veces por un sinónimo, así que `silver_reguladores_lookup` tiene que resolver ambos a un solo `regulador_id`.

**Decisión:** El lookup carga los nombres oficiales (`2)regulatorName`) con `prioridad = 1` y los sinónimos (`3)regulatorSynonyms`, separados por `;`, desanidados y limpios con `TRIM`) con `prioridad = 2`; si una clave aparece en ambos niveles gana el menor. Si varios `regulador_id` comparten `tf_buscado` en el mismo nivel, un `QUALIFY` conserva un solo representante (el de menor `regulador_id`) y lo marca `es_ambiguo = TRUE`, para que `tf_buscado` sea una clave única. En `stg_ri`, el `CASE` descarta con motivo `'TF ambiguo'` toda interacción que cruce con una clave marcada, sin usar el representante arbitrario.

**Alternativa:**
- Un diccionario en Python (oficial → sinónimos) recorrido en bucle. Descartada: va contra el patrón del repo (SQL limpia, Python orquesta) y resuelve fila por fila lo que un JOIN resuelve por conjuntos.
- Ignorar los sinónimos y usar solo el nombre oficial. Descartada: los TF que `raw_ri` nombra por sinónimo quedarían sin `regulador_id`.
- Dejar a todos los competidores en el lookup. Descartada: rompe la unicidad de `tf_buscado` y duplica filas (fan-out) en el LEFT JOIN con `raw_ri`.

**Gano:** El nombre oficial gana sobre un sinónimo ajeno y, con una sola fila por clave, el LEFT JOIN no duplica interacciones. Como las claves ambiguas se descartan en `stg_ri`, el representante arbitrario nunca llega a la red; el riesgo queda cubierto para futuras versiones.

**Pierdo:** (1) Las interacciones con una clave ambigua salen de la red aunque uno de los competidores fuera el correcto, y los ids de los competidores (MarR, OmrA) no se pueden recuperar desde el lookup. (2) Un sinónimo de B que coincide con el nombre oficial de A se atribuye a A sin marca; en la corrida A pasa con 1 clave (DicA) y afecta a 3 RIs, atribuidas al oficial sin verificar que sea la lectura correcta.

**Validación:** `COUNT(*) = COUNT(DISTINCT tf_buscado)` en el lookup, o `raise ValueError`. Corrida A: 4 claves ambiguas (SoxQ, InaR, CfxB, T59) con 0 RIs afectadas en `raw_ri`, y el `CASE` de `stg_ri` sobre `es_ambiguo` las descartaría si las hubiera.

## 002 · 2026-11-21 · transform.py

**Contexto:** `raw_ri` es la tabla de hechos y hay que enriquecerla con regulador y operón sin perder ni duplicar filas, dejando el motivo cuando algo no cruza.

**Decisión:** Una vista `stg_ri` con dos LEFT JOIN (a `silver_reguladores_lookup` y a `silver_gen_operon`) en la que cada RI sale con un solo `motivo` (NULL = válida). El `CASE` audita primero el TF y después el gen, y se queda con la primera condición que se cumple. La vista también trae `gene_coding`, que se usará para armar las aristas al final del pipeline.

**Alternativa:** Mandar las filas defectuosas a descartes sin motivo. Descartada: sin el motivo no se puede rastrear por qué se descartó cada fila.

**Gano:** Ninguna fila inválida se elimina en silencio: la vista conserva las 5,281 interacciones y cada una lleva su `motivo`, listo para que el paso siguiente separe válidas y descartes.

**Pierdo:** Una fila con varios defectos solo se reporta por el primero que encuentra el `CASE` (TF antes que gen); el segundo queda oculto hasta corregir el primero. En la corrida A pasa con 0 filas: las 10 descartadas pasan los chequeos de TF y fallan solo en el gen.

**Validación:** `COUNT(DISTINCT identificador) = COUNT(*)` en `stg_ri`, o `raise ValueError` (un fan-out repetiría identificadores). Corrida A: 5,281 = 5,271 válidas + 7 firstGene sin operón + 3 firstGene vacío o guion.

## 003 · 2026-11-21 · transform.py

**Contexto:** `raw_ri`  no viene con identificador único para cada fila.

**Decisión:** Asignar un identificador único con `CAST(rowid AS VARCHAR)`.

**Alternativa:** concatenar las columnas: TF + sitio + unidad para ser el id compuesto. Descartada: No comprobada su unicidad y `rowid` era más simple.

**Gano:** Todas las filas traen identificadores únicos, los cuales sirven para verificar cuando ocurre un fan-out cuando toque enriquecer dicha tabla.

**Pierdo:** No me garantiza que el mismo id apunte a la misma fila en corridas posteriores.

**Validación:** No se puede verificar que un id no esté apuntando a diferentes filas en diferentes corridas

## 004 · 2026-11-24 · transform.py

**Estado:** Aceptada (2026-11-25)

**Contexto:** Cada RI registra la interacción entre un TF y un `firstGene`, que es el primer gen de la unidad que arranca en su promotor y no siempre el primero del operón: a veces quedan genes antes del promotor. La red necesita una arista por cada gen regulado.

**Decisión:** Expandir cada RI válida de `silver_ri` a todos los genes de su operón (`silver_gen_operon`, por `operon_id`), incluidos los que quedan antes del promotor, igual que el script viejo, para poder reconciliar contra sus ~7,180 aristas de TFs.

**Alternativa:** Expandir solo desde `firstGene` hacia adelante (los genes que sí transcribe ese promotor). Descartada: `silver_gen_operon` no guarda la posición del gen en el operón, y la salida ya no se podría reconciliar contra la del script viejo.

**Gano:** Al usar la misma regla del script viejo, se puede lograr una reconciliación. Además, es más fácil realizar un JOIN por `operon_id`, sin necesitar la posición del gen que hoy no se guarda.

**Pierdo:** La red incluye aristas que biológicamente no existen: hacia genes antes del promotor y que en la salida del script viejo fueron 566.

**Validación:** `COUNT(*)` de filas en `silver_ri_gen` = `SUM(o.num_genes)`, `num_genes` es el número total de genes por cada operón o `raise ValueError`, donde de 5,271 RIs válidas se obtienen 13,272 filas RI-gen, en dos corridas.

## 005 · 2026-11-27 · transform.py
**Estado:** Aceptada (2026-11-29)

**Contexto:** Al armar las aristas, varias RIs caen en el mismo par regulador–regulado (13,272 filas → 7,154 pares), y en cada RI el regulador puede venir con su nombre oficial, con un sinónimo o como un complejo proteico (13 complejos). Como un mismo par junta varias filas, hay que observar el tipo de regulación de cada fila y ver si se combinan (490 pares traen activación y represión a la vez), y el tipo de evidencia de cada fila, para decidir cómo se resumen en un solo valor.

**Decisión:**

1. Regulador: se identifica por `regulador_id`, porque en algunas RIs viene escrito como sinónimo; se muestra con el gen que lo codifica (`gene_coding_tf`). Los 13 complejos se resuelven en su propio paso.

2. Efecto por par: `+` si hay activación y no represión, `-` si hay represión y no activación, `+-` si hay ambas, y `?` si solo hay unknown. Si un par trae activación o represión junto con unknown, se queda el efecto conocido, porque unknown no aporta información. Se combina en `+-` como en el script viejo, pero unknown se mapea aparte para corregir su error (convertía unknown en represión). Si `ri_function` trae un valor que no está en la regla, o viene nulo, la corrida se detiene.

3. Evidencia por par: S si alguna fila del par trae S en `ri_evidence` o en `tfrs_evidence`; si ninguna trae S pero alguna trae W, W; si todas traen `-` en ambas columnas, "sin evidencia". El script viejo solo tiene dos salidas: S si encuentra |S en la cadena concatenada (tfrsEvidence, riEvidence) y W en el else, o sea que cualquier fila que no sea S sale W, incluidas las que no traen evidencia. Así salieron 5 pares (oxyR → fecA a fecE) cuyas filas en raw_ri solo traen -. Este pipeline los etiqueta sin evidencia, por eso esos 5 pares difieren de la vieja. La corrida se detiene si una fila no trae S, W ni `-`; una fila que mezcla otra letra (como C) con S o W pasa y cuenta por su S o W.

Corregida el 12 dic: esta decisión decía que sin evidencia era la regla del script viejo; la vieja no tiene esa rama.

**Alternativa:** Copiar el `else` del script viejo (todo lo que no es activador se vuelve `-`): la columna de efecto saldría igual que la vieja y no habría diferencias que explicar en la reconciliación. Descartada: etiqueta los unknown como represión; según la revisión del código viejo, deja 30 aristas con el efecto mal (16 `-` que deberían ser `?` y 14 `+-` falsos).

**Gano:** Las RIs que traen al regulador escrito con un sinónimo se juntan con él por `regulador_id`, en vez de quedar como reguladores distintos. Cada par queda con un solo efecto aunque junte varias RIs, también cuando trae activación y represión (`+-`). Y, según la revisión del código viejo, las 30 aristas en las que el script viejo convertía unknown en represión ahora salen con su efecto correcto.

**Pierdo:** (1) Esas 30 aristas salen distintas a la salida vieja (16 `?` donde decía `-` y 14 `+` donde decía `+-`) y hay que explicarlas en la reconciliación. (2) La evidencia C de RegulonDB (confirmada, más fuerte que S) no se registra: una fila que mezcla C con S o W cuenta por su S o W, y una fila solo con C detiene la corrida. Según recuerdo del lab, C debería contar como S; sin fuente escrita, se decide al correr la 14.5.0. (3) Los 5 pares oxyR → fecA a fecE salen sin evidencia y no W como en la salida vieja, porque la vieja manda a W todo lo que no sea S (Decisión 3); se explican en la reconciliación.

**Validación:** `COUNT(*)` de `silver_arista` = pares distintos `(regulador_id, gen_regulado)` de `silver_ri_gen`; 0 filas con `ri_function` fuera de activator, repressor y unknown, o nulo; 0 filas con evidencia que no trae S, W ni `-`, o nula; si no, `raise ValueError`. En `gold_arista`, mismas filas que `silver_arista` y cada par `(regulador, regulado)` una sola vez por nombre. Corrida A: 13,272 filas RI-gen → 7,154 aristas. Efecto: `+` 3,236, `-` 3,412, `+-` 490, `?` 16. Evidencia: S 3,011, W 4,138, sin evidencia 5. `gold_arista`: 7,154 filas = 7,154 pares por nombre. `SUM(n)` = 13,272 = filas de `silver_ri_gen` queda como guarda: con este SQL no puede fallar, pero detectaría filas perdidas si el cálculo llevara un filtro o un JOIN. Dos corridas con los mismos conteos.

## 006 · 2026-12-06 · transform.py

**Estado:** Aceptada (2026-12-09)

**Contexto:**
13 reguladores son complejos proteicos (p. ej., IHF). En `gold_arista` vienen nombrados con los genes de sus subunidades (p. ej., `ihfA;ihfB`) y son regulador en 404 aristas. Al separarlos salen 26 filas (complejo, gen), y un gen puede estar en varios complejos: rcsB está en 3.

La salida vieja (línea base) los nombra como complejo (IHF) y trae 26 aristas más: de los genes de las subunidades al complejo, con efecto `+` y evidencia S. Esas 26 aristas, con su efecto y evidencia, no existen en `gold_arista`; por eso la vieja tiene 7,180 aristas de TFs y `gold_arista`, 7,154.

**Decisión:**
1. **Nombre del nodo.** En `gold_arista`, los 13 complejos que vienen nombrados con los genes de sus subunidades (p. ej., `ihfA;ihfB`) se renombran con el nombre que les da RegulonDB (p. ej., IHF). Un nodo debe llamarse como la proteína que regula, no como una etiqueta hecha con los nombres de sus genes. Así, las 404 aristas donde el complejo es regulador y las 26 nuevas apuntan al mismo nodo, y las 404 coinciden con la línea base (sin renombrar, saldrían 808 diferencias en la reconciliación).

2. **Aristas nuevas.** Se agregan 26 aristas de los genes de las subunidades al complejo, con efecto activador (`+`), como indica Abasy 2016, "Regulatory complexes". La evidencia es S, igual que en la línea base; no hay fuente escrita que la defina (va en Pierdo).

3. **Aristas que no se agregan.** No se crean aristas de complejo → su propio gen. Las que existen ya vienen de RegulonDB, dentro de las 404.

**Alternativa:**
- **A. No cambiar nada:** dejar el nombre `ihfA;ihfB` y no agregar las 26 aristas. Descartada: en la reconciliación saldrían 808 diferencias por el nombre (404 que sobran y 404 que faltan), más las 26 aristas que faltan, y el complejo quedaría sin aristas que lo conecten con los genes de sus subunidades.

- **B. Separar el complejo en sus genes:** que cada gen que codifica una subunidad regule por su cuenta a los blancos del complejo. Descartada: las 404 aristas pasarían a 808, y es biológicamente incorrecto, porque un gen solo no hace esa regulación: la hace el complejo.

**Gano:** Frente a A, las 404 aristas de los 13 complejos llevan el nombre de RegulonDB, lo que evita 808 diferencias contra la salida vieja. Y las 26 aristas nuevas, de los genes de las subunidades al complejo, hacen que los complejos no queden como nodos sueltos y coincidan con la salida vieja. Frente a B, al no separar los complejos en los genes de sus subunidades, las 404 aristas no se duplican, lo que daría un resultado biológicamente incorrecto.

**Pierdo:** Se crean 26 aristas nuevas: genes subunidades -> complejos que no vienen de RIs de RegulonDB y que su evidencia S se elige sin una fuente escrita (sale de la salida vieja).

**Validación:** 
- **En `silver_complejo_subunidad`:** los `regulador_id` distintos con `;` en `silver_arista` = los `complejo_name` distintos en `silver_complejo_subunidad`; filas totales = pares distintos `(regulador_id, gen_subunidad)`; 0 filas con `complejo_name` nulo y 0 genes de subunidad mal formados. Si no, `raise ValueError`.
- **En `gold_arista`:** filas totales = filas de `silver_arista` + filas de `silver_complejo_subunidad`; filas totales = pares distintos `(regulador, regulado)`; 0 filas con regulador nulo y 0 complejos sin renombrar (con `;`). Si no, `raise ValueError`.
- **Resultados:**
    - `silver_complejo_subunidad`: 13 = 13 complejos; 26 filas = 26 pares; 0 nulos y 0 mal formados. Prueba: sin el GROUP BY, la de pares truena (808 ≠ 26).
    - `gold_arista`: 7,180 = 7,154 + 26 = 7,180 pares distintos; 0 nulos y 0 con `;`; TSV de 7,181 líneas (con encabezado).
    - Contra `silver_arista`, solo cambian `+` (3,236 → 3,262) y S (3,011 → 3,037), +26 cada uno. Sin cambio: `-` 3,412, `+-` 490, `?` 16, W 4,138 y 5 sin evidencia.
    - Dos corridas con los mismos conteos.

