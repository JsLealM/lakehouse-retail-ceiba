<p align="center">
  <img src="docs/img/banner.svg" alt="Ceiba · Lakehouse retail en AWS" width="100%">
</p>

<p align="center">
  <a href="https://github.com/JsLealM/lakehouse-retail-ceiba/actions/workflows/ci.yml"><img src="https://github.com/JsLealM/lakehouse-retail-ceiba/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <img src="https://img.shields.io/badge/Terraform-1.10%2B-7B42BC?logo=terraform&logoColor=white" alt="Terraform">
  <img src="https://img.shields.io/badge/AWS-us--east--2-232F3E?logo=amazonwebservices&logoColor=white" alt="AWS us-east-2">
  <img src="https://img.shields.io/badge/AWS%20Glue-5.0%20%C2%B7%20Spark%203.5-8C4FFF" alt="AWS Glue 5.0">
  <img src="https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white" alt="Next.js">
</p>

<p align="center">
  <a href="https://frontend-gold-iota-64.vercel.app"><b>Tablero en vivo</b></a> ·
  <a href="#arquitectura">Arquitectura</a> ·
  <a href="#modelo-de-datos">Modelo de datos</a> ·
  <a href="#despliegue">Despliegue</a> ·
  <a href="CONTRIBUTING.md">Cómo contribuir</a>
</p>

---

**Ceiba** es una cadena ficticia de **150 tiendas en Colombia**. Este proyecto construye su plataforma de datos de punta a punta: toma las ventas de una base transaccional (Neon PostgreSQL) y de tres lotes de archivos con formatos distintos, las procesa en un **Lakehouse sobre Amazon S3** con **AWS Glue (PySpark)**, las modela en **estrella** y las sirve a un **tablero web** que responde ocho preguntas de negocio para gerentes y administradores de tienda.

Toda la infraestructura se crea y se destruye con **Terraform**, y el pipeline se orquesta con **AWS Step Functions**.

> Proyecto final de **Fundamentos de Computación Paralela y Distribuida (FCPD)**.

## Tabla de contenido

- [En cifras](#en-cifras)
- [Arquitectura](#arquitectura)
- [Capas del Lakehouse](#capas-del-lakehouse)
- [Pipeline de datos](#pipeline-de-datos)
- [Modelo de datos](#modelo-de-datos)
- [Tablero y API](#tablero-y-api)
- [Calidad de datos](#calidad-de-datos)
- [Infraestructura como código](#infraestructura-como-código)
- [Seguridad](#seguridad)
- [Costos](#costos)
- [Integración continua](#integración-continua)
- [Estructura del repositorio](#estructura-del-repositorio)
- [Despliegue](#despliegue)
- [Estado del proyecto](#estado-del-proyecto)
- [Equipo](#equipo)

## En cifras

| | |
|---|---|
| **Volumen** | 648 246 facturas, 2,36 M líneas de detalle y 673 044 pagos en la carga inicial, más 3 lotes incrementales |
| **Fuentes** | Neon PostgreSQL (OLTP), CSV con offset horario, JSON Lines anidado, CSV regional en Latin-1 y catálogos en Excel |
| **Procesamiento** | 5 jobs de AWS Glue (PySpark) sobre una arquitectura medallón: landing → bronze → silver → gold |
| **Consulta** | Glue Data Catalog, un crawler por capa y Amazon Athena con tope de 1 GB por consulta |
| **Serving** | Modelo estrella en Neon `dw` → API Gateway (HTTP API) + Lambda → tablero Next.js en Vercel |
| **Infraestructura** | 8 módulos de Terraform, sin VPC ni NAT, región `us-east-2` |
| **Presupuesto** | Meta de 20 USD en total, con alertas de AWS Budgets a 10 y 20 USD |

## Arquitectura

<p align="center">
  <img src="docs/img/arquitectura.svg" alt="Arquitectura del Lakehouse retail Ceiba" width="100%">
</p>

El sistema tiene dos caminos:

- **Carga por lotes (a demanda, pasos 1 a 6).** Lleva los datos de las fuentes a landing y los hace pasar por cada capa hasta cargar el modelo estrella en Neon `dw`. Step Functions encadena los pasos: recibe `{"modo": "full" | "incremental", "lote": "lote_02"}`, registra en DynamoDB qué lotes ya se procesaron y avisa por correo si algo falla. Cada job también se puede lanzar a mano por CLI.
- **Consulta (en tiempo real, pasos A a F).** La API recibe la petición por HTTPS; la Lambda lee la clave en Secrets Manager, consulta Neon `dw` con un usuario de **solo lectura** y devuelve JSON. El navegador nunca ve credenciales. La API responde con datos reales y el tablero la consume.

| Decisión | Motivo |
|---|---|
| **Sin VPC ni NAT Gateway** | Glue y Lambda llegan a Neon por internet con TLS (`sslmode=require`). Un NAT costaría unos 32 USD al mes, más que todo el proyecto. |
| **Parquet en todas las capas** | Formato columnar y comprimido: Athena y Spark leen solo las columnas que necesitan, lo que reduce tiempo y costo. |
| **Neon como capa de serving** | El tablero necesita respuestas en milisegundos; consultar Athena en cada clic sería lento y cobraría por dato leído. |
| **Configuración fuera del código** | Las fuentes de bronze y las reglas de silver están en JSON (`etl/config/`) que Terraform sube a S3; los jobs los reciben con `--config`. |
| **Glue con 2 workers G.1X** | Suficiente para el volumen (unos 2,4 M de filas en la tabla más grande) con el menor costo por corrida. |

## Capas del Lakehouse

| Capa | Ruta en S3 | Contenido | Escribe |
|---|---|---|---|
| **landing** | `landing/fuente=<fuente>/fecha_ingesta=AAAA-MM-DD/` | Dato crudo, tal como llega (CSV, JSONL, Parquet de Neon) | `job_extract_neon`, Lambda `ceiba-ingest-drive` |
| **bronze** | `bronze/<tabla>/fuente=<fuente>/lote=<lote>/` | Copia fiel en Parquet + 5 columnas de control (`_origen`, `_fuente`, `_lote`, `_fecha_ingesta`, `_hash_registro`) | `job_load_bronze` |
| **silver** | `silver/<tabla>/anio=AAAA/mes=MM/` | Datos limpios: nombres unificados, tipos, fechas en hora de Colombia, duplicados resueltos y clientes anonimizados | `job_transform_silver` |
| **gold** | `gold/<tabla>/anio=AAAA/mes=MM/` | Modelo estrella y agregados para el tablero | `job_transform_gold` |

Cada capa tiene su base en el Glue Data Catalog (`ceiba_landing`, `ceiba_bronze`, `ceiba_silver`, `ceiba_gold`) y su crawler, así que todo se puede consultar con SQL en Athena.

## Pipeline de datos

Flujo de `pipeline_retail` en Step Functions. Se lanza con `{"modo": "full" | "incremental", "lote": "..."}`:

```mermaid
flowchart LR
    A([Inicio]) --> V[Validar entrada<br/>modo y lote]
    V --> B[Leer control<br/>DynamoDB]
    B --> P{¿Lote ya<br/>COMPLETADO?}
    P -- sí --> S([SinNuevos])
    P -- no --> C{¿Modo full?}
    C -- sí --> D[Catálogos del Drive<br/>y job_extract_neon]
    C -- no --> E[ingest_drive<br/>del lote]
    D --> F[Crawler landing]
    E --> F
    F --> G[job_load_bronze]
    G --> H[job_transform_silver]
    H --> I[job_transform_gold]
    I --> J[job_load_serving]
    J --> K[Registrar lote<br/>COMPLETADO]
    K --> L([Éxito])
    G & H & I & J -. error .-> X[Reintentos ×2<br/>→ lote FALLIDO<br/>→ alerta SNS → Fail]
```

| Paso | Qué hace |
|---|---|
| `pipeline_retail` | Step Function que encadena todos los pasos de abajo. Valida la entrada, consulta la tabla `ceiba-etl-control` para no reprocesar un lote ya `COMPLETADO`, reintenta cada paso dos veces y, si algo falla, deja el lote como `FALLIDO` con el paso y el error y avisa por correo (SNS). |
| `job_extract_neon` | Lee las 14 tablas de Neon por JDBC en paralelo (8 particiones) y las escribe en landing. Solo se ejecuta en la carga inicial. |
| `ceiba-ingest-drive` | Descarga el `.zip` del lote desde Google Drive y deja cada archivo intacto en landing. No vuelve a cargar un lote que ya está. |
| `ceiba-xlsx-to-csv` | Convierte los catálogos de Excel a CSV para que Spark y los crawlers los lean. |
| `job_load_bronze` | Lee cada fuente del lote según `fuentes_bronze.json`, agrega las columnas de control y valida que landing y bronze tengan las mismas filas. |
| `job_transform_silver` | Reconstruye silver con todos los lotes completos de bronze aplicando las reglas de `reglas_silver.json`. Reejecutarlo da el mismo resultado. |
| `job_transform_gold` | Construye dimensiones, hechos y agregados. |
| `job_load_serving` | Lee de gold las 13 tablas del tablero, vacía Neon `dw` con un solo `TRUNCATE`, las recarga (dimensiones primero) y comprueba que los conteos sean iguales a gold. |

Todos los jobs siguen el mismo estilo: funciones con nombre de verbo + objeto, un log al inicio y al final de cada función, `logger.error` + `raise` ante un error (Glue marca el job como fallido) y parámetros recibidos con `getResolvedOptions`, sin valores fijos en el código.

## Modelo de datos

El modelo estrella vive completo en gold (S3) y se publica en Neon `dw` para el tablero. DDL: [`sql/dw/01_esquema_dw.sql`](sql/dw/01_esquema_dw.sql).

```mermaid
erDiagram
    dim_fecha ||--o{ agg_ventas_dia : fecha_sk
    dim_tienda ||--o{ agg_ventas_dia : tienda_sk
    dim_canal ||--o{ agg_ventas_dia : canal_sk
    dim_fecha ||--o{ agg_pagos_dia : fecha_sk
    dim_tienda ||--o{ agg_pagos_dia : tienda_sk
    dim_medio_pago ||--o{ agg_pagos_dia : medio_pago_sk
    dim_tienda ||--o{ agg_ventas_hora : tienda_sk
    dim_hora ||--o{ agg_ventas_hora : hora_sk
    dim_tienda ||--o{ fact_metas : tienda_sk
    dim_tienda ||--o{ dim_tienda_horario : tienda_sk

    dim_fecha {
        int fecha_sk PK "AAAAMMDD"
        date fecha
        smallint anio
        smallint mes
        smallint dia_semana
        boolean es_festivo
        text nombre_festivo
    }
    dim_hora {
        smallint hora_sk PK "0 a 23"
        text franja
    }
    dim_tienda {
        int tienda_sk PK
        text cod_tienda
        text formato
        text nombre_zona
        char cod_municipio_dane "5 digitos"
        text departamento
        numeric area_venta_m2
    }
    dim_tienda_horario {
        int tienda_sk FK
        smallint dia_semana
        date vigente_desde
        time hora_apertura
        time hora_cierre
    }
    dim_canal {
        smallint canal_sk PK
        text cod_canal
        text nombre
    }
    dim_medio_pago {
        smallint medio_pago_sk PK
        text cod_medio_pago
        text nombre
    }
    agg_ventas_dia {
        int fecha_sk FK
        int tienda_sk FK
        smallint canal_sk FK
        int num_facturas
        numeric unidades
        numeric venta_neta
        numeric venta_total
    }
    agg_ventas_hora {
        smallint anio
        smallint mes
        int tienda_sk FK
        smallint hora_sk FK
        boolean es_festivo
        numeric venta_neta
    }
    agg_pagos_dia {
        int fecha_sk FK
        int tienda_sk FK
        smallint medio_pago_sk FK
        int num_pagos
        numeric valor
    }
    fact_metas {
        int tienda_sk FK
        smallint anio
        smallint mes
        numeric meta_venta
    }
```

- **Llaves sustitutas** (`_sk`) en todas las dimensiones; la llave natural se conserva (`cod_tienda`, `sku`…).
- **Agregados** por día, hora y medio de pago, para que el tablero no recorra millones de filas y el modelo quepa en el plan gratuito de Neon.
- **Fechas en hora de Colombia**, en columnas sin zona horaria: Colombia no tiene horario de verano.

## Tablero y API

<p align="center">
  <img src="docs/img/tablero.png" alt="Tablero de ventas Ceiba" width="100%">
</p>

El [tablero](https://frontend-gold-iota-64.vercel.app) tiene tres vistas (gerente general, gerente de zona y administrador de tienda) y filtros por periodo, zona, departamento, formato de tienda y canal. Cada bloque responde una pregunta de negocio y se alimenta de un endpoint:

| # | Pregunta | Endpoint |
|---|---|---|
| P1 | ¿Cuánto vendemos y cuál es el ticket promedio? | `GET /kpis/resumen` |
| P2 | ¿Qué tienda vende más (total y por m²)? | `GET /kpis/ranking` |
| P3 | ¿Dónde se vende más? | `GET /kpis/mapa` |
| P4 | ¿Qué tiendas están abiertas ahora? | `GET /kpis/tiendas-abiertas` |
| P5 | ¿Por qué canal y con qué medio de pago se vende? | `GET /kpis/canales-pagos` |
| P6 | ¿A qué hora y qué día se vende más? | `GET /kpis/dia-hora` |
| P7 | ¿Se cumple la meta de venta? | `GET /kpis/metas` |
| P8 | ¿Qué productos y marcas se venden más? | `GET /kpis/productos` |

La API es un **HTTP API de API Gateway** con una Lambda en Python (`ceiba-api-kpis`) que valida cada parámetro y usa **consultas parametrizadas**, así que lo que escribe el usuario nunca se ejecuta como SQL. Tiene CORS limitado al dominio del tablero y un límite de 20 peticiones por segundo. `GET /kpis/resumen` ya responde con los datos reales cargados por `job_load_serving`: julio de 2026 da 5 156 299 832 de venta neta en 39 435 facturas ([evidencia](docs/evidencias/avance2/21-load-serving-neon-dw.md)). Detalle en [`api/README.md`](api/README.md); diseño de las preguntas en [`docs/diseno/preguntas_negocio.md`](docs/diseno/preguntas_negocio.md).

## Calidad de datos

Las reglas completas están en [`docs/reglas_calidad.md`](docs/reglas_calidad.md). Las principales:

| Problema en las fuentes | Cómo se resuelve |
|---|---|
| Facturas duplicadas y versiones de la misma factura en varios lotes | Una versión por llave (`cod_tienda + prefijo + numero`): gana la de `updated_at` más reciente; en empate, la del lote posterior |
| Columnas con nombres distintos por lote (camelCase, MAYÚSCULAS) | Normalización a snake_case y alias por fuente en `reglas_silver.json` |
| Fechas en UTC, con offset `-05` o sin zona (`dd/mm/yyyy`) | Todo se convierte a hora de Colombia |
| Coma decimal y codificación Latin-1 (lote 3) | Conversión explícita a `decimal`; un valor inválido detiene el job |
| Códigos DANE sin cero inicial | `lpad` a 5 dígitos y validación contra el catálogo DIVIPOLA (`valido`, `ausente`, `formato_invalido`, `no_encontrado`) |
| Documento del cliente en claro | Se reemplaza por `cliente_hash` (SHA-256 de tipo y número) y se eliminan las columnas originales |
| Dos festivos el mismo día | La llave de festivos es `fecha + nombre`; gold los agrupa por fecha para no duplicar ventas |

Cada capa se valida con conteos en Athena:

- **Landing → bronze** ([`sql/athena_conteos.sql`](sql/athena_conteos.sql)): las **23 fuentes** tienen las mismas filas.
- **Bronze → silver** ([`sql/athena_conteos_silver.sql`](sql/athena_conteos_silver.sql)): en las **17 tablas**, las filas de silver son iguales a las llaves distintas de bronze (sin pérdidas ni duplicados). Resultado en [`docs/evidencias/avance2/42-conteos-athena-silver.md`](docs/evidencias/avance2/42-conteos-athena-silver.md).
- **Silver → gold** ([`sql/athena_conteos_gold.sql`](sql/athena_conteos_gold.sql)): **24 chequeos**. Los hechos conservan todas las filas y montos, los agregados suman lo mismo que las facturas emitidas y cada dimensión tiene una fila por registro. Resultado en [`docs/evidencias/avance2/42-conteos-athena-gold.md`](docs/evidencias/avance2/42-conteos-athena-gold.md).

<details>
<summary><b>Ver conteos de landing y bronze en Athena</b></summary>
<br>
<img src="docs/evidencias/avance1/39-athena-conteos.png" alt="Conteos de landing y bronze en Athena" width="100%">
</details>

## Infraestructura como código

Todo se crea con Terraform desde [`infra/`](infra/), con el estado remoto en S3 (`infra/bootstrap/` crea ese bucket).

| Módulo | Qué crea |
|---|---|
| `security` | Roles IAM por servicio (Glue, Lambdas, Step Functions), usuarios del equipo y secretos `ceiba/neon-oltp` y `ceiba/neon-dw` |
| `storage` | Buckets de datos y de artefactos: cifrado, bloqueo de acceso público y expiración de resultados de Athena a los 7 días |
| `catalog` | 4 bases del Glue Data Catalog, 4 crawlers y el workgroup de Athena con tope de 1 GB |
| `ingestion` | Lambdas `ceiba-ingest-drive` y `ceiba-xlsx-to-csv` |
| `etl` | Los 5 jobs de Glue, sus scripts y configuraciones en S3, y la conexión JDBC a Neon |
| `orchestration` | Step Functions `pipeline_retail` y la tabla DynamoDB `ceiba-etl-control` |
| `api` | HTTP API, Lambda `ceiba-api-kpis` y su capa con `psycopg` |
| `observability` | Tema SNS de alertas, presupuestos de 10 y 20 USD y logs de CloudWatch |

Los scripts de los jobs y las configuraciones JSON se suben a S3 como `aws_s3_object` con `etag`: si el archivo cambia, el siguiente `apply` sube la versión nueva.

## Seguridad

- **Ninguna credencial en el repositorio:** las contraseñas de Neon están en AWS Secrets Manager; en local se usan archivos fuera del repo.
- **Mínimo privilegio:** cada servicio tiene su propio rol con permisos solo sobre los recursos `ceiba-*` que usa; la API se conecta con un usuario de base de datos que solo puede hacer `SELECT`.
- **Cifrado en tránsito y en reposo:** TLS hacia Neon (`sslmode=require`) y buckets cifrados con bloqueo de acceso público.
- **Datos personales:** el documento del cliente se reemplaza por un hash en silver; nombres, correo y celular no pasan a silver.
- **Rama `main` protegida:** solo se cambia por Pull Request y con el CI en verde.

## Costos

Glue cobra 0,44 USD por DPU-hora. Con 2 workers G.1X:

| Corrida | Duración | Costo aproximado |
|---|---|---|
| `job_extract_neon` (carga full desde Neon) | 133 s | 0,033 USD |
| `job_load_bronze` (carga full) | 110 s | 0,027 USD |
| `job_load_bronze` (un lote) | 75 a 110 s | 0,02 a 0,03 USD |
| `job_transform_silver` (full + lotes 1 y 2) | 299 s | 0,073 USD |
| `job_transform_gold` | 195 s | 0,048 USD |
| `job_load_serving` (13 tablas a Neon `dw`) | 137 s | 0,034 USD |
| `pipeline_retail` (un lote completo, de la ingesta a serving) | 15 min 41 s | ≈ 0,26 USD (jobs 0,19 + crawler 0,07) |
| Crawler (mínimo facturable de 10 min) | — | ≈ 0,07 USD |
| Conteos de landing y bronze en Athena (≈ 64 MB) | — | < 0,001 USD |

Detalle en [`docs/evidencias/avance1/costos_carga_full.md`](docs/evidencias/avance1/costos_carga_full.md). Para no gastar sin control: sin VPC ni NAT, timeout de 20 minutos y sin reintentos automáticos en los jobs, crawlers sin horario, tope por consulta en Athena y alertas de presupuesto por correo.

## Integración continua

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) revisa cada Pull Request a `main`, sin credenciales y sin acceso a AWS:

| Revisión | Qué valida |
|---|---|
| **Python** | `pyflakes` y compilación de `etl/` y `api/`, JSON de configuración válidos y pruebas de la API (`pytest`) |
| **Silver** | Pruebas de `job_transform_silver` con PySpark 3.5.4 y Python 3.11, las mismas versiones de Glue 5 |
| **Terraform** | `terraform fmt -check` y `terraform validate` de `infra/` e `infra/bootstrap/` |

Las acciones están fijadas por SHA, el flujo tiene permisos de solo lectura y `main` no acepta cambios si alguna revisión falla. El despliegue es manual: después del merge se revisa el `terraform plan` y se aplica ese mismo plan.

## Estructura del repositorio

```
.
├── .github/workflows/   CI con GitHub Actions
├── infra/               Terraform: 8 módulos y bootstrap del estado remoto
├── etl/
│   ├── jobs/            Jobs de Glue en PySpark
│   ├── config/          Configuración de los jobs (fuentes de bronze, reglas de silver)
│   ├── lambdas/         Lambdas de ingesta (Drive → landing, Excel → CSV)
│   └── tests/           Pruebas de los jobs (corren en el CI)
├── api/                 Lambda de la API, eventos de ejemplo y pruebas
├── frontend/            Tablero web (Next.js)
├── sql/                 DDL de Neon dw y consultas de Athena
└── docs/                Diseño, reglas de calidad, guía de operación y evidencias
```

## Despliegue

Con esta guía se levanta todo el proyecto en una cuenta de AWS nueva, se carga y se destruye. Los comandos se corren desde la raíz del repositorio.

### Requisitos

| Qué | Para qué |
|---|---|
| Terraform 1.10 o superior | Crea toda la infraestructura (`infra/`) |
| AWS CLI con un perfil de la cuenta, región `us-east-2` | Cargar secretos, lanzar el pipeline y consultar logs |
| Python 3.12 con `pip` | Construye la capa `psycopg` de la Lambda de la API |
| `psql` (cliente de PostgreSQL) | Crear el esquema de Neon `dw` |
| Dos proyectos de Neon en `us-east-2` | **OLTP** con el esquema `retail` restaurado desde `retail_oltp.pgdump` y **dw** vacío |
| Docker (opcional) | Probar los jobs de PySpark en local con la imagen de Glue 5 |

### 1. Estado remoto (solo la primera vez)

```bash
terraform -chdir=infra/bootstrap init && terraform -chdir=infra/bootstrap apply
terraform -chdir=infra/bootstrap output -raw backend_hcl > infra/backend.hcl
```

Crea el bucket `ceiba-tfstate-<id_cuenta>` (versionado y cifrado) donde Terraform guarda su memoria. **No se destruye junto con el proyecto**: si se borrara, Terraform perdería lo que creó.

### 2. Variables privadas

Copia `infra/terraform.tfvars.example` como `infra/terraform.tfvars` y completa los correos de alerta y el host y la base de Neon OLTP. Este archivo y `backend.hcl` no se suben a Git.

### 3. Infraestructura

```bash
infra/modules/api/construir_capa.sh          # capa psycopg de la Lambda de la API (no está en Git)
cd infra
terraform init -backend-config=backend.hcl
terraform plan -out=plan.tfplan              # revisar qué va a crear
terraform apply plan.tfplan                  # aplica exactamente ese plan
```

Crea los 8 módulos (unos 84 recursos): buckets, catálogo, Lambdas, los 5 jobs de Glue, la Step Function, la API y las alertas. Para ver los valores que necesitan los pasos siguientes: `terraform output`.

### 4. Cargar los secretos

Terraform solo crea los secretos **vacíos**: sus valores nunca están en el código ni en el estado. Se cargan con la CLI, con las credenciales de cada Neon:

```bash
aws secretsmanager put-secret-value --secret-id ceiba/neon-oltp --secret-string \
  '{"host":"<host>","port":5432,"dbname":"neondb","username":"<usuario>","password":"<clave>"}'
aws secretsmanager put-secret-value --secret-id ceiba/neon-dw --secret-string \
  '{"host":"<host>","port":5432,"dbname":"neondb","username":"<dueño>","password":"<clave>",
    "username_lectura":"api_lectura","password_lectura":"<clave_lectura>"}'
```

La API usa solo `username_lectura` (permiso de lectura); `job_load_serving` usa `username`.

### 5. Esquema del dw en Neon

Solo si el proyecto Neon `dw` está vacío (un `terraform destroy` no lo toca, porque Neon es externo a AWS). Los scripts y su orden están en [`sql/dw/README.md`](sql/dw/README.md): `01_esquema_dw.sql`, `02_usuario_lectura.sql` y `06_productos.sql`.

### 6. Ejecutar el pipeline

La Step Function `pipeline_retail` encadena ingesta, crawlers y los 5 jobs de Glue. Se lanza con un `modo` y un `lote`:

| Entrada | Qué hace |
|---|---|
| `{"modo":"full","lote":"full"}` | Trae los catálogos de Excel y las 14 tablas de Neon, y las lleva hasta el dw. **Va primero y una sola vez.** |
| `{"modo":"incremental","lote":"lote_01"}` | Trae el lote del Drive y lo lleva hasta el dw |
| `{"modo":"incremental","lote":"lote_02"}` | Igual; los lotes se procesan **en orden** |

```bash
ARN=$(terraform -chdir=infra output -raw pipeline_arn)
aws stepfunctions start-execution --state-machine-arn "$ARN" --input '{"modo":"full","lote":"full"}'
```

El pipeline registra cada lote en la tabla `ceiba-etl-control`: si el lote ya está `COMPLETADO`, termina en `SinNuevos` sin reprocesar. Si un paso falla, reintenta dos veces, deja el lote como `FALLIDO` con el paso y el error, y avisa por correo. Los logs de cada job salen en CloudWatch, grupo `/aws-glue/jobs/output`. Cómo lanzar cada paso a mano y validar los conteos de cada capa: [`docs/operacion.md`](docs/operacion.md).

### 7. Publicar el tablero

El tablero lee la URL de la API de `NEXT_PUBLIC_API_URL`. Si la API se recreó, su URL cambió: se obtiene con `terraform -chdir=infra output -raw api_url`, se actualiza esa variable en Vercel y se vuelve a publicar con `npx vercel --prod` desde `frontend/`. Si el dominio del tablero cambió, hay que ponerlo también en `origenes_cors`.

### Después de un despliegue desde cero

Un `terraform apply` sobre una cuenta vacía deja esto pendiente:

- **Secretos:** vacíos hasta el paso 4. Sin ellos fallan `job_extract_neon`, `job_load_serving` y toda la API.
- **Llaves de los compañeros:** los usuarios `ceiba-jhayder` y `ceiba-andres` se recrean sin llaves de acceso. Se crean con `aws iam create-access-key --user-name ceiba-<nombre>` y se entregan por un canal privado.
- **Alertas:** cada persona debe confirmar el correo de suscripción de SNS; sin eso no llegan los avisos del pipeline ni de los presupuestos.
- **Datos:** S3 y la tabla de control nacen vacíos; se recargan con el paso 6.

### Destruir

```bash
cd infra && terraform destroy
```

Borra todo lo del paso 3, **incluidos los datos de S3, los logs de CloudWatch y los secretos** (se eliminan sin ventana de recuperación). No toca los proyectos de Neon, el bucket del estado ni el usuario que ejecuta Terraform. Para cerrar el proyecto por completo, además se vacía el bucket `ceiba-tfstate-<id_cuenta>` (tiene versiones, así que hay que borrarlas todas) y después se corre `terraform -chdir=infra/bootstrap destroy`.

## Estado del proyecto

| Componente | Estado |
|---|---|
| Infraestructura base, catálogo, Athena, alertas y presupuestos | ✅ Desplegado |
| Ingesta a landing (Neon, lotes 1 y 2 y catálogos) | ✅ Cargado y validado |
| Bronze | ✅ 23 fuentes, conteos iguales a landing |
| Silver | ✅ 17 tablas; conteos validados contra bronze |
| CI y protección de `main` | ✅ Activo |
| Gold | ✅ 16 tablas; conteos validados contra silver |
| Carga a Neon `dw` | ✅ 13 tablas, incluidas las dos de productos (169 MB de 512); conteos iguales a gold |
| API | ✅ Los 8 endpoints con datos reales, filtro por municipio y [OpenAPI](docs/openapi.yaml) |
| Tablero | ✅ Las 8 preguntas conectadas a la API; el clic en el mapa filtra por municipio |
| Step Functions | ✅ `pipeline_retail` con reintentos, registro en DynamoDB y alerta por correo |
| Lote 3 | ⏳ Se procesa en vivo en la sustentación; probado en local |

| Hito | Fecha |
|---|---|
| Avance 1 | 30 de noviembre de 2026 |
| Avance 2 | 2 de diciembre de 2026 |
| Entrega final | 9 de diciembre de 2026 |

## Equipo

| Integrante | Rol | GitHub |
|---|---|---|
| Johan Leal | Infraestructura y orquestación (Terraform, AWS, Step Functions, CI) | [@JsLealM](https://github.com/JsLealM) |
| Jhayder Florez | Ingeniería de datos (Glue, PySpark, modelo estrella) | [@jhayderstiven03-collab](https://github.com/jhayderstiven03-collab) |
| Andres Benitez | Serving, API y tablero (Neon dw, Lambda, frontend) | [@Hades0131](https://github.com/Hades0131) |

Flujo de trabajo del equipo (ramas, Pull Requests y evidencias): [CONTRIBUTING.md](CONTRIBUTING.md).
