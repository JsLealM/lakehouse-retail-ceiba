# Reglas de calidad de silver: implementación en curso

Este documento describe el trabajo en curso de la issue #9. La implementación todavía no está aprobada para desplegarse o procesar datos reales.

- Las fuentes y los lotes se leen desde el catálogo de bronze; una ejecución reconstruye el resultado a partir de las cargas completas disponibles de full, lote 1 y lote 2 para evitar perder versiones anteriores. Se rechazan lotes incompletos o huecos en la secuencia. El lote 3 solo se lee con `--lote lote_03`; antes de ese momento se prueba exclusivamente en local. Si silver ya contiene registros del lote 3, una ejecución anterior falla para evitar eliminarlos.
- Silver conserva las columnas configuradas para las necesidades conocidas de gold y trazabilidad, en vez de copiar automáticamente todas las columnas de bronze. Por ejemplo, descarta nombres, correo y celular del cliente y el número de autorización de pagos. El contrato debe revisarse con quien implemente gold antes de excluir más fuentes o atributos.
- Las columnas se normalizan a snake_case; los alias regionales están en `etl/config/reglas_silver.json`. Detalle y pagos del JSON se expanden por separado.
- Los importes configurados se convierten a decimal; los valores inválidos provocan error. En facturas, `EMITIDA` y `ANULADA` se convierten a `E` y `A`.
- La sesión Spark usa UTC. Las fechas con zona se convierten a hora de Bogotá; las fechas regionales sin zona se interpretan como hora de Bogotá.
- Los documentos de cliente en facturas y clientes se reemplazan por `cliente_hash = SHA-256(tipo + número)` y se eliminan las columnas del documento en claro. Esta huella no es cifrado y no protege contra ataques por diccionario.
- Los códigos de municipio se normalizan a cinco dígitos y se contrastan con DIVIPOLA. Se marcan como `valido`, `ausente`, `formato_invalido` o `no_encontrado`; los atributos del catálogo llevan prefijo `divipola_`.
- Los catálogos de DIVIPOLA, festivos y metas también se escriben en silver: se normalizan los códigos geográficos, se tipa la fecha de festivos y se conservan y tipan las columnas mensuales de metas.
- Por llave de negocio se conserva la versión de mayor `updated_at` y, en empate o en tablas sin esa fecha, la de lote posterior; un hash de contenido desempata de forma determinista.
- Detalles y pagos no contienen fecha propia de actualización. Se tratan como actualizaciones por llave completa: una línea o pago ausente de un lote posterior se conserva. Una eliminación requiere una señal explícita; no se interpreta la ausencia como borrado. La coherencia de esta regla con la semántica de los arreglos del lote 2 debe confirmarse con el docente o con quien provee los datos.
- La partición se obtiene de la fecha de negocio definida en la configuración; si la tabla no la tiene, usa la fecha de ingesta de bronze. Se rechazan fechas de partición inválidas.
- Antes de publicar se escribe cada tabla en una ruta temporal. La publicación mueve la versión anterior a respaldo e intenta restaurarla si falla la promoción. **En S3 estos movimientos no son atómicos**: pueden interrumpirse o dejar resultados parciales; se requiere revisar y probar la estrategia de recuperación antes del despliegue.

## Pendientes antes de desplegar

Falta validar exhaustivamente los tipos y esquemas de las 14 tablas, los tres lotes reales y catálogos; verificar privacidad, duplicados, particiones y reejecución de extremo a extremo; y revisar la recuperación de errores en S3. Las pruebas sintéticas actuales no sustituyen esas verificaciones.
