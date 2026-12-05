# API del tablero: Lambda `ceiba-api-kpis`

Tarea #20. API Gateway (HTTP API) llama a `handler.handler()`. La Lambda lee el secreto `ceiba/neon-dw`, se conecta a Neon dw como **`api_lectura`** (solo SELECT, `sslmode=require`) y devuelve JSON.

| Archivo | Qué es |
|---|---|
| `handler.py` | La Lambda: router por `rawPath`, validación de parámetros y consultas |
| `requirements.txt` | `psycopg[binary]`, que va en la Layer (boto3 ya viene en Lambda) |
| `probar_local.py` | Ejecuta el handler en tu PC con un evento de ejemplo, contra Neon dw real |
| `eventos/*.json` | Eventos de ejemplo de API Gateway, uno por endpoint |
| `tests/test_handler.py` | Pruebas sin base de datos (conexión falsa) |

## Endpoints

| Ruta | Parámetros (todos opcionales) | Respuesta |
|---|---|---|
| `GET /kpis/resumen` | `desde`, `hasta` (AAAA-MM-DD), `zona`, `departamento`, `municipio`, `formato`, `canal`, `tienda` | `ventaNeta`, `facturas`, `ticketPromedio`, `unidadesPorTicket` y los `filtros` aplicados |
| `GET /kpis/ranking` | Los mismos filtros, más `orden` (`ventaNeta` o `ventaPorM2`) y `limite` (1 a 50, por defecto 10) | `tiendas`: tienda, municipio, `ventaNeta` y `ventaPorM2` |
| `GET /kpis/mapa` | Los mismos filtros | `municipios`: un punto por municipio con coordenadas, `codMunicipio` (código DANE), `ventaNeta` y número de tiendas; `sinUbicacion`: venta y tiendas de los municipios sin coordenadas (por ejemplo Lorica), para que el total cuadre |
| `GET /kpis/tiendas-abiertas` | `zona`, `departamento`, `municipio`, `formato`, `tienda` (no admite fechas ni canal: es la foto de ahora, hora de Bogotá) | `horaBogota`, `abiertas`, `cerradas` y `tiendas` con horario y estado |
| `GET /kpis/canales-pagos` | Los mismos filtros, menos `canal` | `canales` (venta neta por canal) y `mediosPago` (valor por medio de pago) |
| `GET /kpis/dia-hora` | Fechas (se toman los meses que tocan), `zona`, `departamento`, `municipio`, `formato`, `tienda` y `festivos` (`true` o `false`, por defecto `false`) | `dias` (Lun a Dom) y `valores`: 7 × 24 con la venta neta, 0 donde no hubo ventas |
| `GET /kpis/metas` | Fechas, `zona`, `departamento`, `municipio`, `formato`, `tienda` y `agrupar` (`zona` o `tienda`, por defecto `zona`) | `metas`: nombre, `real`, `meta` y `cumplimiento` (`null` si no hay meta) |
| `GET /kpis/productos` | Fechas (meses que tocan), `zona`, `departamento`, `municipio`, `formato`, `tienda` y `limite` (1 a 50, por defecto 10). No admite `canal` | `categorias` y `marcas` (top por venta neta) y `pesoMarcaPropia` (0 a 1, `null` sin ventas) |

`tienda` es el código de la tienda (por ejemplo `BOG001`) y sirve en todos los endpoints.

`municipio` es el **código DANE de 5 dígitos** (con cero inicial: `05001` Medellín, `11001` Bogotá, `23417` Lorica), nunca el nombre: hay nombres con coma, como "Bogotá, D.C.", que la API rechaza. Sirve en los 8 endpoints, igual que `tienda`. Cualquier otro valor responde 400. El mapa devuelve el `codMunicipio` de cada punto, y el tablero lo manda de vuelta al hacer clic en un municipio.

`zona`, `departamento` y `canal` aceptan el código o el nombre (`Andina` o `Z01`). Sin facturas, `ticketPromedio` y `unidadesPorTicket` salen en `null`, no en 0.

| Código | Cuándo |
|---|---|
| 200 | Consulta correcta |
| 400 | Parámetro inválido: fecha mal escrita, `desde` > `hasta`, parámetro desconocido o caracteres no permitidos |
| 404 / 405 | Ruta desconocida / método distinto de GET |
| 500 | Error de base de datos o interno; el mensaje no trae detalles y el log solo guarda el tipo de error. Si Neon cortó la conexión (la base se suspende tras 5 min sin uso), la Lambda reconecta y reintenta una vez antes de responder 500 |

## Configuración de la Lambda (para el módulo `api` de Terraform, #41)

- Runtime `python3.12`, handler `handler.handler`, región `us-east-2`, timeout de 25 s: Neon puede tardar unos segundos en despertar y el handler espera hasta 10 s por conexión con un reintento (2 × 10 s + la consulta). API Gateway corta a los 30 s.
- Variable de entorno `SECRET_DW = ceiba/neon-dw`.
- El rol necesita `secretsmanager:GetSecretValue` sobre ese secreto.
- Layer `ceiba-psycopg` con `psycopg[binary]` compilado para Linux x86_64. La construye `infra/modules/api/construir_capa.sh` (agrega `typing_extensions`, que pip omite si tu Python es 3.13 o más nuevo); a mano sería:

  ```bash
  pip install --platform manylinux2014_x86_64 --only-binary=:all: --python-version 3.12 \
      -t capa/python -r api/requirements.txt
  ```

## Probar en local

```bash
python3 -m venv ~/.venvs/ceiba-api && ~/.venvs/ceiba-api/bin/pip install -r api/requirements-dev.txt
~/.venvs/ceiba-api/bin/python -m pytest -q api/tests
~/.venvs/ceiba-api/bin/python api/probar_local.py api/eventos/resumen.json
```

`probar_local.py` lee el secreto de `~/.ceiba_neon_dw.json`, que está **fuera del repo** y tiene los mismos campos que `ceiba/neon-dw`. Mientras no corra `job_load_serving` (#21), los datos son los de `sql/dw/04_filas_prueba.sql`. El resultado esperado está en el encabezado de ese archivo.

## Decisiones de diseño

- **Consulta parametrizada:** el SQL lleva marcadores `%s` y los valores viajan aparte (`cursor.execute(sql, params)`). La base nunca interpreta lo que escribe el usuario como código SQL. Evita la **inyección SQL**: un `zona=Andina' OR '1'='1` se trataría como texto, y además aquí se rechaza con 400 antes de llegar a la base.
- **Por qué se cachea el secreto:** Lambda reutiliza el mismo proceso entre peticiones seguidas. Guardar el secreto y la conexión fuera del handler evita pedirle el secreto a Secrets Manager y abrir una conexión TLS nueva en cada llamada. La API responde más rápido y se hacen menos llamadas, que también cuestan.
