# Guía de operación

Comandos para cargar datos, correr los jobs y validar cada capa. Región `us-east-2`; con la CLI configurada en el perfil de la cuenta. La arquitectura y el despliegue están en el [README](../README.md).

## 1. Ingesta de archivos a landing

Los lotes y catálogos se publican en Google Drive como un `.zip`. La Lambda `ceiba-ingest-drive` lo descarga, saca los archivos del lote pedido y los deja sin modificar en `landing/fuente=<lote>_<archivo>/fecha_ingesta=AAAA-MM-DD/`. Después, `ceiba-xlsx-to-csv` escribe un `.csv` al lado de cada catálogo Excel. El id del archivo de Drive de cada lote está en `etl/lambdas/ingest_drive/fuentes.json`.

```bash
aws lambda invoke --function-name ceiba-ingest-drive --cli-binary-format raw-in-base64-out \
  --payload '{"lote": "lote_01"}' salida.json        # también lote_02, lote_03 y catalogos
aws lambda invoke --function-name ceiba-xlsx-to-csv --cli-binary-format raw-in-base64-out \
  --payload '{}' salida.json
```

Cada lote se carga **una sola vez**: si ya está en landing de otro día, `ceiba-ingest-drive` no lo vuelve a subir y responde `"ya_cargado": true` (otra copia con otra `fecha_ingesta` haría que `job_load_bronze` leyera las dos). Para recargarlo a propósito: `{"lote": "lote_01", "forzar": true}`, y borrar antes la carpeta vieja.

Si el `lote_03` se publica en otro archivo de Drive, se pasa su id sin cambiar el código: `{"lote": "lote_03", "drive_id": "<id>", "carpeta": "<carpeta dentro del zip>"}`.

**Plan B** (si Drive bloquea la descarga): subir cada archivo a la misma ruta con la CLI y luego correr `ceiba-xlsx-to-csv`:

```bash
aws s3 cp lotes/lote_01/facturas.csv \
  s3://ceiba-lakehouse-<id_cuenta>/landing/fuente=lote_01_facturas/fecha_ingesta=AAAA-MM-DD/facturas.csv
```

## 2. Jobs de Glue

Cada job recibe sus parámetros al lanzarlo; los valores por defecto están en `infra/modules/etl/main.tf`.

```bash
aws glue start-job-run --job-name job_load_bronze      --arguments '{"--lote":"lote_02"}'
aws glue start-job-run --job-name job_transform_silver --arguments '{"--lote":"lote_02"}'
aws glue get-job-run --job-name <job> --run-id <JobRunId> \
  --query 'JobRun.[JobRunState,ExecutionTime,DPUSeconds,ErrorMessage]'
```

- `job_extract_neon` hace la carga full desde Neon y **se ejecuta una sola vez**.
- `job_load_bronze` acepta `full`, `lote_01`, `lote_02`, `lote_03` y `catalogos`, y valida que bronze tenga las mismas filas que landing.
- `job_transform_silver` reconstruye silver con todos los lotes completos de bronze; `--lote` indica qué lote debe existir. Con `catalogos` solo reescribe los catálogos.
- Los logs de cada función salen por el logger estándar de Python hacia stdout y quedan en CloudWatch, grupo `/aws-glue/jobs/output` (flujo con el ID de la corrida). Los errores con traza completa también aparecen en `/aws-glue/jobs/error`. Costo de una corrida: `DPUSeconds / 3600 × 0,44 USD`.

## 3. Crawlers y conteos en Athena

Los crawlers no tienen horario: se lanzan a demanda (cada corrida cobra mínimo 10 min, ≈0,07 USD) y crean una tabla por fuente en `ceiba_landing` y `ceiba_bronze`.

```bash
aws glue start-crawler --name ceiba-crawler-landing    # también ceiba-crawler-bronze
```

`sql/athena_conteos.sql` compara las filas de landing y bronze por fuente y lote (workgroup `ceiba`); las 23 fuentes deben dar `coincide = true`. Tres casos que el archivo explica:

- **Catálogos:** en landing el `.xlsx` original está junto a su `.csv`. El crawler lo excluye, pero Athena lee todos los archivos de la carpeta, así que se cuenta solo el `.csv`.
- **Festivos:** todas sus columnas son texto y el crawler no detecta el encabezado (columnas `col0`, `col1`, `col2`); el encabezado se descarta en el conteo. Silver lee el CSV directo de S3 y no le afecta.
- **Clientes en bronze:** los de `lote_01` (CSV, snake_case) y `lote_02` (JSON, camelCase) tienen columnas distintas, así que van en fuentes distintas (`fuente=clientes` y `fuente=clientes_json`) y el crawler crea una tabla para cada una: `fuente_clientes` y `fuente_clientes_json`. Si compartieran carpeta, el crawler no podría juntarlas en una sola tabla.

### Silver

Después de `job_transform_silver`, correr `ceiba-crawler-silver` y `sql/athena_conteos_silver.sql`. Silver deja una versión por llave, así que compara las filas de silver contra las **llaves distintas** de bronze (todos los lotes juntos): las 17 tablas deben dar `coincide = true`. `versiones_descartadas` cuenta las versiones anteriores de un mismo registro.

```bash
aws glue start-crawler --name ceiba-crawler-silver
```

### Gold

Después de `job_transform_gold`, correr `ceiba-crawler-gold` y `sql/athena_conteos_gold.sql`: los 24 chequeos deben dar `coincide = true` (hechos con las mismas filas y montos que silver, agregados iguales a las facturas emitidas y una fila por registro en cada dimensión).

```bash
aws glue start-job-run --job-name job_transform_gold
aws glue start-crawler --name ceiba-crawler-gold
```

## 4. API del tablero

`GET <api_url>/kpis/<ruta>`: API Gateway (HTTP API `ceiba-api`) llama a la Lambda `ceiba-api-kpis`, que consulta Neon dw con el usuario de solo lectura. La URL sale con `terraform output api_url`.

```bash
infra/modules/api/construir_capa.sh      # antes del primer plan y si cambia api/requirements.txt
curl "$(terraform -chdir=infra output -raw api_url)/kpis/resumen?desde=2025-01-01"
```

- **CORS:** solo el tablero en Vercel (`origenes_cors` en `infra/variables.tf`) puede leer las respuestas desde el navegador; otra página recibe la respuesta sin `Access-Control-Allow-Origin` y el navegador la bloquea. `curl` no aplica CORS.
- **Throttling:** 20 peticiones por segundo (ráfagas de 40); el resto recibe `429` sin llegar a la Lambda.
- **Rutas:** las 8 de `docs/diseno/preguntas_negocio.md` ya existen en API Gateway; las que el handler todavía no implementa responden `404`. Una ruta nueva solo necesita código en `api/handler.py` y un apply.
