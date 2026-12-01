# Lakehouse retail en AWS · Ceiba

Proyecto final de Fundamentos de Computación Paralela y Distribuida (FCPD).

Plataforma de datos de punta a punta para **Ceiba**, una cadena ficticia de 150 tiendas en Colombia: de una base transaccional en Neon y tres lotes incrementales a un **Lakehouse en S3** (landing → bronze → silver → gold) procesado con **AWS Glue (PySpark)**, modelado en estrella, servido desde Neon mediante **API Gateway + Lambda** y visualizado en un **tablero web público**. Todo se orquesta con **Step Functions** y se crea y destruye con **Terraform**.

## Integrantes

| Integrante | Rol |
|---|---|
| Johan Leal | Infraestructura y orquestación (Terraform, AWS, Step Functions) |
| Jhayder Florez | Ingeniería de datos (Glue, PySpark, modelo estrella) |
| Andres Benitez | Serving, API y tablero (Neon dw, Lambda, frontend) |

## Estructura

```
infra/       Terraform: 8 módulos (security, storage, catalog, ingestion, etl, orchestration, api, observability)
etl/         Jobs de Glue en PySpark y Lambdas de ingesta
sql/         DDL de Neon dw, usuario de solo lectura y consultas de Athena
api/         Lambda api_kpis y especificación OpenAPI
frontend/    Tablero web
docs/        Reglas de calidad, diagramas y evidencias por avance
```

## Entregas

| Hito | Fecha |
|---|---|
| Avance 1 | 30 de noviembre de 2026 |
| Avance 2 | 2 de diciembre de 2026 |
| Sustentación final | 9 de diciembre de 2026 |

El seguimiento de tareas está en el tablero de GitHub Projects del repositorio.

## Reglas del equipo

- Ninguna credencial en el repositorio: se usan Secrets Manager y variables de entorno locales.
- Nadie trabaja directo en `main`: cada bloque de trabajo va en su rama y entra por Pull Request.
- Un Pull Request solo se fusiona con el CI en verde (ver [CI](#ci-github-actions)).
- Todo `terraform apply` se avisa antes en el chat del grupo.
- Presupuesto máximo de AWS: 20 USD.

## Ingesta de archivos a landing

El profesor publica los lotes y catálogos en su Drive como un `.zip`. La Lambda `ceiba-ingest-drive` lo descarga, saca los archivos del lote pedido y los deja sin modificar en `landing/fuente=<lote>_<archivo>/fecha_ingesta=AAAA-MM-DD/`. Después, `ceiba-xlsx-to-csv` escribe un `.csv` al lado de cada catálogo Excel. El id del archivo de Drive de cada lote está en `etl/lambdas/ingest_drive/fuentes.json`.

```bash
aws lambda invoke --function-name ceiba-ingest-drive --cli-binary-format raw-in-base64-out \
  --payload '{"lote": "lote_01"}' salida.json        # también lote_02, lote_03 y catalogos
aws lambda invoke --function-name ceiba-xlsx-to-csv --cli-binary-format raw-in-base64-out \
  --payload '{}' salida.json
```

Cada lote se carga **una sola vez**: si ya está en landing de otro día, `ceiba-ingest-drive` no lo vuelve a subir y responde `"ya_cargado": true` (otra copia con otra `fecha_ingesta` haría que `job_load_bronze` leyera las dos). Para recargarlo a propósito: `{"lote": "lote_01", "forzar": true}`, y borrar antes la carpeta vieja.

Si el profesor publica el `lote_03` en otro archivo de Drive, se pasa su id sin cambiar el código: `{"lote": "lote_03", "drive_id": "<id>", "carpeta": "<carpeta dentro del zip>"}`.

**Plan B** (si Drive bloquea la descarga): subir cada archivo a la misma ruta con la CLI y luego correr `ceiba-xlsx-to-csv`:

```bash
aws s3 cp lotes/lote_01/facturas.csv \
  s3://ceiba-lakehouse-<id_cuenta>/landing/fuente=lote_01_facturas/fecha_ingesta=AAAA-MM-DD/facturas.csv
```

## Crawlers y conteos en Athena

Los crawlers no tienen horario: se lanzan a demanda (cada corrida cobra mínimo 10 min, ≈0,07 USD) y crean una tabla por fuente en `ceiba_landing` y `ceiba_bronze`.

```bash
aws glue start-crawler --name ceiba-crawler-landing    # también ceiba-crawler-bronze
```

`sql/athena_conteos.sql` compara las filas de landing y bronze por fuente y lote (workgroup `ceiba`); las 23 fuentes deben dar `coincide = true`. Tres casos que el archivo explica:

- **Catálogos:** en landing el `.xlsx` original está junto a su `.csv`. El crawler lo excluye, pero Athena lee todos los archivos de la carpeta, así que se cuenta solo el `.csv`.
- **Festivos:** todas sus columnas son texto y el crawler no detecta el encabezado (columnas `col0`, `col1`, `col2`); el encabezado se descarta en el conteo. Silver lee el CSV directo de S3 y no le afecta.
- **Clientes en bronze:** los de `lote_01` (CSV, snake_case) y `lote_02` (JSON, camelCase) tienen columnas distintas, así que van en fuentes distintas (`fuente=clientes` y `fuente=clientes_json`) y el crawler crea una tabla para cada una: `fuente_clientes` y `fuente_clientes_json`. Si compartieran carpeta, el crawler no podría juntarlas en una sola tabla.

## API del tablero

`GET <api_url>/kpis/<ruta>`: API Gateway (HTTP API `ceiba-api`) llama a la Lambda `ceiba-api-kpis`, que consulta Neon dw con el usuario de solo lectura. La URL sale con `terraform output api_url`.

```bash
infra/modules/api/construir_capa.sh      # antes del primer plan y si cambia api/requirements.txt
curl "$(terraform -chdir=infra output -raw api_url)/kpis/resumen?desde=2025-01-01"
```

- **CORS:** solo el tablero en Vercel (`origenes_cors` en `infra/variables.tf`) puede leer las respuestas desde el navegador; otra página recibe la respuesta sin `Access-Control-Allow-Origin` y el navegador la bloquea. `curl` no aplica CORS.
- **Throttling:** 20 peticiones por segundo (ráfagas de 40); el resto recibe `429` sin llegar a la Lambda.
- **Rutas:** las 8 de `docs/diseno/preguntas_negocio.md` ya existen en API Gateway; las que el handler todavía no implementa responden `404`. Una ruta nueva solo necesita código en `api/handler.py` y un apply.

## CI (GitHub Actions)

`.github/workflows/ci.yml` revisa cada Pull Request a `main` (y `main` después de cada merge). No usa
credenciales ni toca AWS: solo lee el código. Tiene tres partes que corren en paralelo:

| Parte | Qué revisa |
|---|---|
| Python | `pyflakes` y compilación de `etl/` y `api/`, que los JSON de `etl/config/` sean válidos y las pruebas de la API (`pytest api/tests`) |
| Silver | Las pruebas de `job_transform_silver` con PySpark 3.5.4 y Python 3.11, las mismas versiones de Glue 5 |
| Terraform | `terraform fmt -check` y `terraform validate` de `infra/` e `infra/bootstrap/`, sin conectarse al estado en S3 |

El despliegue sigue siendo manual: después del merge, quien administra la infraestructura corre `terraform plan`,
lo revisa y aplica ese mismo plan (`terraform apply <plan>`), y avisa en el grupo.

Correr lo mismo en local antes de subir:

```bash
python -m pyflakes etl api && python -m pytest -q api/tests
PYTHONPATH=etl/tests/stubs python etl/tests/test_silver_transformaciones.py   # requiere pyspark==3.5.4 y Java 17
terraform -chdir=infra fmt -check -recursive
```

`etl/tests/stubs/awsglue/` es un sustituto vacío de la librería de Glue, que solo existe dentro de Glue:
permite importar los scripts de los jobs en las pruebas.

## Cómo trabajar

Tareas: [tablero del proyecto](https://github.com/users/JsLealM/projects/1). Al empezar una tarea, moverla a *In Progress*.

### Flujo de una tarea con código

```bash
git switch main && git pull                          # 1. partir de main actualizado
git switch -c infra/storage-security                 # 2. rama nueva: <área>/<qué>
# ... trabajar con commits pequeños ...
git commit -m "Módulo storage con buckets cifrados y bloqueo público"
git push -u origin infra/storage-security            # 3. subir la rama
gh pr create --fill --body "closes #32, closes #33"  # 4. abrir el PR
# 5. CI en verde + revisión y merge: las tareas se cierran solas
```

- **Ramas por área:** `infra/...` (Johan), `etl/...` (Jhayder), `api/...` y `front/...` (Andres).
- **PR pequeños:** de 1 a 3 tareas por PR.
- **Cerrar varias tareas:** cada número con su palabra clave, `closes #32, closes #33`. Con `closes #32, #33` solo se cierra la #32.
- **Las tareas se cierran al hacer merge a `main`**, no al abrir el PR.
- **Terraform se revisa:** los PR de `infra/` los aprueba otra persona antes del merge. En el resto, cada quien puede hacer merge de lo suyo.

### Tareas que pueden ir en un mismo PR

| Quién | Rama sugerida | Cierra |
|---|---|---|
| Johan | `infra/base` (backend, storage, security) | #31, #32, #33 |
| Johan | `infra/catalog-observability` | #34, #35 |
| Johan | `infra/ingestion` | #37 |
| Johan | `infra/etl-api` | #40, #41 |
| Johan | `infra/pipeline` (Step Functions con reintentos y errores) | #43, #44 |
| Jhayder | `etl/extract-bronze` | #6, #7 |
| Jhayder | `etl/silver` (código y reglas documentadas) | #9, #11 |
| Jhayder | `etl/gold` | #10, #13 |
| Jhayder | `etl/incremental-lote3` | #12 |
| Andres | `front/prototipo` (Next.js, boceto, prototipo) | #16, #17, #18 |
| Andres | `api/ddl-primer-endpoint` | #19, #20 |
| Andres | `etl/load-serving` (con Jhayder) | #21 |
| Andres | `api/endpoints` (endpoints y OpenAPI) | #22, #26 |
| Andres | `front/tablero-final` | #23, #24, #25 |

### Tareas sin código: se cierran a mano con evidencia

Crear la cuenta, restaurar Neon, correr jobs en AWS, conteos en Athena, ensayos y entregas no generan commits de código. Para cerrarlas:

1. Guardar la captura en `docs/evidencias/<avance>/` y subirla con un commit.
2. Cerrar la tarea con un comentario que apunte a la evidencia:

```bash
gh issue close 3 -R JsLealM/lakehouse-retail-ceiba \
  -c "Dump restaurado: conteos coinciden. Evidencia en docs/evidencias/avance1/neon_conteos.png"
```
