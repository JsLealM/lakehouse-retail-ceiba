# Análisis de fuentes para silver (#9)

Este documento registra la inspección de los archivos disponibles y del esquema del dump de Neon. No implica que el job silver esté implementado ni que las reglas estén validadas en AWS.

## Fuentes y grano

| Tabla | Llave del esquema relacional | Fuentes incrementales |
|---|---|---|
| factura | cod_tienda, prefijo, numero | lote 1: facturas.csv; lote 2: ventas.jsonl; lote 3: VENTAS_SEP2026.csv |
| detalle_factura | cod_tienda, prefijo, numero, linea | lote 1: detalle_factura.csv; lote 2: arreglo detalle de ventas.jsonl; lote 3: DETALLE_SEP2026.csv |
| pago_factura | cod_tienda, prefijo, numero, secuencia | lote 1: pagos_factura.csv; lote 2: arreglo pagos de ventas.jsonl; lote 3: PAGOS_SEP2026.csv |
| cliente | tipo_documento, numero_documento; en silver, cliente_hash | archivos clientes de los tres lotes |
| tienda | cod_tienda | NOVEDADES_TIENDAS del lote 3 |
| horario_tienda | cod_tienda, dia_semana, vigente_desde | NOVEDADES_HORARIOS del lote 3 |
| caja | cod_tienda, num_caja | NOVEDADES_CAJAS del lote 3 |

El dump también tiene tablas de referencia sin archivos incrementales: canal_venta, categoria, marca, medio_pago, precio_producto, producto y zona_comercial. Sus llaves se deben conservar al procesar full. Los catálogos divipola_geografia, festivos_colombia y metas_venta también necesitan reglas y llaves verificadas antes de cargarse a silver.

## Mapeos observados

- Lote 1 ya usa nombres snake_case, como `cod_tienda`, `numero`, `cliente_tipo_doc` y `cliente_num_doc`.
- Lote 2 usa camelCase; por ejemplo `codTienda`, `clienteTipoDoc`, `precioUnitario` y `codMedioPago`. Las listas `detalle` y `pagos` deben expandirse por separado: expandirlas juntas produce un producto cartesiano.
- Lote 3, ventas: `TIENDA` → `cod_tienda`, `NRO_FACTURA` → `numero`, `CAJA` → `num_caja`, `CANAL` → `cod_canal`, `TIPO_DOC_CLIENTE` → `cliente_tipo_doc`, `DOC_CLIENTE` → `cliente_num_doc`, `VR_BRUTO` → `subtotal`, `VR_DESCUENTO` → `descuento`, `VR_IVA` → `iva`, `VR_TOTAL` → `total` y `FECHA_MODIFICACION` → `updated_at`. `FECHA` y `HORA` se combinan en `fecha_hora`.
- Lote 3, detalle: `TIENDA` → `cod_tienda`, `NRO_FACTURA` → `numero`, `DESCUENTO` → `descuento_linea`, `IVA` → `iva_linea` y `TOTAL` → `total_linea`.
- Lote 3, pagos: `TIENDA` → `cod_tienda`, `NRO_FACTURA` → `numero`, `MEDIO_PAGO` → `cod_medio_pago` y `AUTORIZACION` → `num_autorizacion`.
- Los demás encabezados de lote 3 se convierten a minúsculas, conservando el nombre relacional cuando coincida.
- En las ventas de lote 3 se observaron los estados `EMITIDA` y `ANULADA`; el esquema relacional admite `E` y `A`, respectivamente. Los estados de tienda (`A`, `C`, `R`) tienen otro significado y no se deben convertir con esta regla.

## Riesgos para la implementación

1. Bronze calcula `_hash_registro` sobre la representación original. El mismo registro en formatos distintos puede tener otro hash: tras normalizar se necesita también una comparación de contenido canónico. El hash de una venta anidada tampoco sirve como identificador único de cada línea o pago.
2. Facturas y clientes tienen `updated_at`; detalle y pagos no. Para estas tablas se necesita una regla explícita de precedencia entre lotes, y una política determinista para empates. Deben mantenerse sus llaves completas, no solo la llave de factura.
3. La validación de DANE debe distinguir códigos nulos, mal formados y códigos de cinco dígitos inexistentes en DIVIPOLA. Rellenar con ceros no corrige todos los casos. La unión no debe multiplicar registros si el catálogo contiene duplicados.
4. Anonimizar tanto `tipo_documento`/`numero_documento` de cliente como `cliente_tipo_doc`/`cliente_num_doc` de factura. Ambos deben producir la misma llave sin ambigüedad y los campos originales no deben persistirse en silver, tampoco dentro de estructuras anidadas.
5. La partición `anio`/`mes` debe definirse para tablas sin fecha de negocio y para registros cuya fecha cambia entre versiones. La actualización no debe perder particiones existentes ni dejar la misma llave en dos particiones.
6. Leer únicamente el lote actual no permite detectar duplicados o versiones de lotes anteriores. La reconciliación debe contemplar el estado previo y las reejecuciones, incluyendo pruebas de idempotencia.
7. Las marcas de tiempo con offset y UTC necesitan un tratamiento consistente con la zona de sesión de Spark. Las fechas y horas regionales sin offset son hora local de Bogotá; no se deben convertir dos veces.

## Validación necesaria

Probar en la imagen local de Glue con datos sintéticos y muestras representativas: full, lotes 1–3, catálogos, versiones anteriores y posteriores de una factura, empates, duplicados, pagos y detalles anidados, documentos en todas sus variantes, DANE inválido y ejecución repetida. Registrar conteos antes y después por tabla. No ejecutar en AWS antes del apply autorizado.
