# Cómo trabajar en el repositorio

Guía del equipo para ramas, Pull Requests, CI y evidencias. La descripción del proyecto está en el [README](README.md).

## Reglas del equipo

- Ninguna credencial en el repositorio: se usan Secrets Manager y variables de entorno locales.
- Nadie trabaja directo en `main`: cada bloque de trabajo va en su rama y entra por Pull Request.
- Un Pull Request solo se fusiona con el CI en verde (ver [Antes de abrir un Pull Request](#antes-de-abrir-un-pull-request)).
- Todo `terraform apply` se avisa antes en el chat del grupo.
- Presupuesto máximo de AWS: 20 USD.

## Antes de abrir un Pull Request

Cada PR a `main` pasa por el CI (`.github/workflows/ci.yml`) y `main` no acepta la fusión si alguna revisión falla.
Correr lo mismo en local antes de subir:

```bash
python -m pyflakes etl api && python -m pytest -q api/tests
PYTHONPATH=etl/tests/stubs python etl/tests/test_silver_transformaciones.py   # requiere pyspark==3.5.4 y Java 17
terraform -chdir=infra fmt -check -recursive
```

`etl/tests/stubs/awsglue/` es un sustituto vacío de la librería de Glue, que solo existe dentro de Glue:
permite importar los scripts de los jobs en las pruebas.

## Flujo de trabajo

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
