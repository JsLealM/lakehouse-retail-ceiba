# Prueba local de silver

Fecha: 1 de diciembre de 2026. Entorno: imagen local de Glue 5, sin ejecución en AWS.

Se preparó un directorio aislado con hasta 30 filas de cada fuente disponible en bronze local. Las 14 tablas de Neon y los lotes 1, 2 y 3 se tomaron de esas muestras; los tres catálogos usados en este ensayo son sintéticos. Las muestras no son representativas de los conteos completos ni se usaron para medir el costo de AWS.

1. El job completó localmente `lote_02`, incluyendo full y los lotes 1 y 2.
2. El job completó localmente `lote_03`, con cuatro particiones de shuffle para esta prueba. El lote 3 **no se cargó ni procesó en AWS**.
3. Una verificación independiente leyó las 17 tablas silver y comprobó que no hubiera llaves duplicadas. También verificó las particiones, la ausencia de las columnas de documento de cliente y que los códigos DANE no nulos de cliente y tienda tuvieran cinco dígitos.
4. Una prueba sintética aparte verificó una factura anulada, el hash de cliente consistente entre tablas, el detalle y los pagos anidados, y la publicación local repetida. Otra prueba comprobó la restauración local ante una ruta temporal inexistente.

| Tabla | Filas en la muestra final | Llaves duplicadas |
|---|---:|---:|
| factura | 120 | 0 |
| detalle_factura | 212 | 0 |
| pago_factura | 120 | 0 |
| cliente | 120 | 0 |
| tienda | 33 | 0 |
| caja | 36 | 0 |
| horario_tienda | 37 | 0 |
| canal_venta | 4 | 0 |
| categoria | 30 | 0 |
| marca | 30 | 0 |
| medio_pago | 7 | 0 |
| precio_producto | 30 | 0 |
| producto | 30 | 0 |
| zona_comercial | 8 | 0 |
| divipola_geografia | 2 | 0 |
| festivos_colombia | 1 | 0 |
| metas_venta | 1 | 0 |

Las muestras pequeñas no demuestran el rendimiento con el volumen completo, ni validan la promoción o recuperación en S3. El plan de Terraform y la ejecución real requieren revisión y autorización del equipo; consultar también `docs/reglas_calidad.md`.

## Ensayo adicional con bronze local disponible

Se ejecutó el job completo con una copia aislada del bronze local disponible para full, lote 1 y lote 2. La carga local de Neon es parcial y los catálogos se reemplazaron por datos sintéticos; por tanto, estos resultados no son conteos de producción ni una validación completa de DIVIPOLA. El job terminó correctamente y una segunda lectura comprobó las 17 tablas, sin llaves duplicadas ni columnas de documento de cliente en claro.

| Tabla | Antes de reconciliar | Después |
|---|---:|---:|
| factura | 21.000 | 20.979 |
| detalle_factura | 189.830 | 189.200 |
| pago_factura | 725.398 | 724.662 |
| cliente | 6.250 | 6.190 |

El proceso duró aproximadamente 4 minutos y 50 segundos en el entorno local, con 8 particiones de shuffle; no permite estimar el tiempo ni el costo de Glue. Se observaron 609 archivos Parquet en 128 particiones de cliente y 668 archivos en 138 particiones de producto. Conviene revisar la fragmentación, los recorridos de Spark y la estrategia de publicación en S3 antes de ejecutar con el volumen completo en AWS.
