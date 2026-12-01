# Reglas de calidad de silver: implementación en curso

Este documento describe el trabajo en curso de la issue #9. La implementación todavía no está aprobada para desplegarse o procesar datos reales.

- Las fuentes y los lotes se leen desde el catálogo de bronze; cada ejecución reconstruye silver con **todos** los lotes completos que haya en bronze (full, lote 1, lote 2 y lote 3 cuando llegue), así nunca se pierden versiones anteriores y reejecutar o reintentar (por ejemplo desde Step Functions) da el mismo resultado. `--lote` solo indica qué lote debe existir: si no está en bronze, el job falla. Se rechazan lotes incompletos o huecos en la secuencia (p. ej. lote 3 sin lote 2). Con `--lote catalogos` solo se reescriben los tres catálogos.
- Silver conserva las columnas configuradas para las necesidades conocidas de gold y trazabilidad, en vez de copiar automáticamente todas las columnas de bronze. Por ejemplo, descarta nombres, correo y celular del cliente y el número de autorización de pagos. El contrato debe revisarse con quien implemente gold antes de excluir más fuentes o atributos.
- Las columnas se normalizan a snake_case; los alias regionales están en `etl/config/reglas_silver.json`. Detalle y pagos del JSON se expanden por separado.
- Los importes configurados se convierten a decimal; los valores inválidos provocan error. En facturas, `EMITIDA` y `ANULADA` se convierten a `E` y `A`.
- La sesión Spark usa UTC. Las fechas con zona se convierten a hora de Bogotá; las fechas regionales sin zona se interpretan como hora de Bogotá.
- Los documentos de cliente en facturas y clientes se reemplazan por `cliente_hash = SHA-256(tipo | número)` (con separador, para que `CC`+`12` y `C`+`C12` no den lo mismo) y se eliminan las columnas del documento en claro. Esta huella no es cifrado y no protege contra ataques por diccionario.
- Los códigos de municipio se normalizan a cinco dígitos y se contrastan con DIVIPOLA. Se marcan como `valido`, `ausente`, `formato_invalido` o `no_encontrado`; los atributos del catálogo llevan prefijo `divipola_`.
- Los catálogos de DIVIPOLA, festivos y metas también se escriben en silver: se normalizan los códigos geográficos, se tipa la fecha de festivos y se conservan y tipan las columnas mensuales de metas.
- La llave de festivos es `fecha` + `nombre_del_festivo`: puede haber dos celebraciones el mismo día. Se particiona por fecha de ingesta, igual que los demás catálogos.
- Validación en bronze reportada por Johan: las 14 tablas de Neon no tienen llaves repetidas; el lote 1 contiene 161 facturas duplicadas exactas y el lote 2 contiene 156 duplicados exactos y otras 4 copias equivalentes tras normalizar decimales. En festivos hay 72 filas, 71 fechas distintas y 72 combinaciones distintas de fecha y nombre; metas tiene 151 filas y DIVIPOLA 62.
- Por llave de negocio se conserva la versión de mayor `updated_at` y, en empate o en tablas sin esa fecha, la de lote posterior; un hash de contenido desempata de forma determinista.
- Detalles y pagos no contienen fecha propia de actualización. Se tratan como actualizaciones por llave completa: una línea o pago ausente de un lote posterior se conserva. Una eliminación requiere una señal explícita; no se interpreta la ausencia como borrado. La coherencia de esta regla con la semántica de los arreglos del lote 2 debe confirmarse con el docente o con quien provee los datos.
- La partición se obtiene de la fecha de negocio definida en la configuración; si la tabla no la tiene, usa la fecha de ingesta de bronze. Se rechazan fechas de partición inválidas.
- Cada tabla se escribe con `overwrite` en `silver/<tabla>/anio=AAAA/mes=MM/`, con un archivo Parquet por partición. Silver se reconstruye completo desde bronze en cada corrida: si el job falla a mitad, algunas tablas pueden quedar con la versión anterior y basta con volver a correrlo. Bronze no se modifica.

## Pendientes antes de desplegar

Falta validar exhaustivamente los tipos y esquemas de las 14 tablas, los tres lotes reales y catálogos; verificar privacidad, duplicados, particiones y reejecución de extremo a extremo;. Las pruebas sintéticas actuales no sustituyen esas verificaciones.
