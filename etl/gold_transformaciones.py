"""Transformaciones distribuidas de silver a gold; no ejecuta trabajos al importarse."""

import re

from pyspark.sql import Window
from pyspark.sql import functions as F


# Genera los días del rango y reúne los festivos que comparten fecha.
def crear_dimension_fecha(spark, fecha_inicial, fecha_final, festivos, logger):
    """Genera una fila por día y reúne las celebraciones que comparten fecha."""
    logger.info("crear_dimension_fecha: inicio")
    try:
        celebraciones = (festivos.groupBy("fecha")
                         .agg(F.concat_ws(" / ", F.sort_array(F.collect_set("nombre_del_festivo")))
                              .alias("nombre_festivo")))
        fechas = spark.range(1).select(F.explode(F.sequence(
            F.to_date(F.lit(fecha_inicial)), F.to_date(F.lit(fecha_final)))).alias("fecha"))
        dia_semana = F.pmod(F.dayofweek("fecha") + F.lit(5), F.lit(7)) + F.lit(1)
        meses = F.array(*[F.lit(x) for x in ("enero", "febrero", "marzo", "abril", "mayo", "junio",
                                              "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")])
        dias = F.array(*[F.lit(x) for x in ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")])
        resultado = (fechas.join(celebraciones, "fecha", "left")
                     .select(F.date_format("fecha", "yyyyMMdd").cast("int").alias("fecha_sk"), "fecha",
                             F.year("fecha").alias("anio"), F.quarter("fecha").alias("trimestre"),
                             F.month("fecha").alias("mes"), F.element_at(meses, F.month("fecha")).alias("nombre_mes"),
                             F.dayofmonth("fecha").alias("dia"), dia_semana.alias("dia_semana"),
                             F.element_at(dias, dia_semana).alias("nombre_dia"),
                             (dia_semana >= 6).alias("es_fin_semana"),
                             F.col("nombre_festivo").isNotNull().alias("es_festivo"), "nombre_festivo"))
    except Exception as error:
        logger.error(f"crear_dimension_fecha: fallo: {error}")
        raise
    logger.info("crear_dimension_fecha: ok (evaluación diferida)")
    return resultado


# Asigna claves a los clientes anonimizados y agrega consumidor final.
def crear_dimension_cliente(clientes, logger):
    """Asigna claves a clientes anonimizados y añade la fila de consumidor final."""
    logger.info("crear_dimension_cliente: inicio")
    try:
        datos = (clientes.select("cliente_hash", "genero", "fecha_nacimiento", "cod_municipio_dane",
                                 F.col("divipola_nombre_municipio").alias("municipio"))
                 .withColumn("municipio", F.coalesce("municipio", F.lit("Sin dato")))
                 .withColumn("cliente_sk", F.pmod(F.xxhash64("cliente_hash"), F.lit(9223372036854775806)) + F.lit(1)))
        if datos.filter(F.col("cliente_hash").isNull()).limit(1).count():
            raise ValueError("Hay clientes sin hash en silver")
        if datos.groupBy("cliente_sk").count().filter(F.col("count") > 1).limit(1).count():
            raise ValueError("Hay hash de cliente repetido o colisión de clave sustituta")
        consumidor = clientes.sparkSession.range(1).select(
            F.lit(None).cast("string").alias("cliente_hash"), F.lit(None).cast("string").alias("genero"),
            F.lit(None).cast("date").alias("fecha_nacimiento"), F.lit(None).cast("string").alias("cod_municipio_dane"),
            F.lit("Sin dato").alias("municipio"), F.lit(-1).cast("long").alias("cliente_sk"))
        resultado = datos.unionByName(consumidor)
    except Exception as error:
        logger.error(f"crear_dimension_cliente: fallo: {error}")
        raise
    logger.info("crear_dimension_cliente: ok (evaluación diferida)")
    return resultado


# Resuelve la clave del cliente y usa -1 para facturas de consumidor final.
def asignar_cliente_factura(facturas, clientes, logger):
    """Asigna -1 solo a consumidor final; rechaza referencias de cliente inexistentes."""
    logger.info("asignar_cliente_factura: inicio")
    try:
        mapa = clientes.filter(F.col("cliente_hash").isNotNull()).select("cliente_hash", "cliente_sk")
        resultado = (facturas.join(mapa, "cliente_hash", "left")
                     .withColumn("cliente_sk", F.when(F.col("cliente_hash").isNull(), F.lit(-1))
                                 .otherwise(F.col("cliente_sk"))))
        if resultado.filter(F.col("cliente_sk").isNull()).limit(1).count():
            raise ValueError("Hay facturas con cliente informado que no existe en la dimensión")
    except Exception as error:
        logger.error(f"asignar_cliente_factura: fallo: {error}")
        raise
    logger.info("asignar_cliente_factura: ok")
    return resultado


# Valida la llave natural y asigna una clave sustituta ordenada.
def crear_dimension_clave(df, clave_natural, clave_sustituta, logger):
    """Crea claves enteras deterministas para una dimensión SCD tipo 1."""
    logger.info(f"crear_dimension_clave: inicio clave={clave_natural}")
    try:
        if df.filter(F.col(clave_natural).isNull()).limit(1).count():
            raise ValueError(f"Hay claves nulas en {clave_natural}")
        if df.groupBy(clave_natural).count().filter(F.col("count") > 1).limit(1).count():
            raise ValueError(f"Hay claves repetidas en {clave_natural}")
        resultado = df.withColumn(clave_sustituta, F.row_number().over(Window.orderBy(clave_natural)))
    except Exception as error:
        logger.error(f"crear_dimension_clave: fallo clave={clave_natural}: {error}")
        raise
    logger.info(f"crear_dimension_clave: ok clave={clave_natural}")
    return resultado


# Genera las 24 horas del día con su franja correspondiente.
def crear_dimension_hora(spark, logger):
    logger.info("crear_dimension_hora: inicio")
    try:
        hora = F.col("id").cast("int")
        resultado = spark.range(24).select(
            hora.alias("hora_sk"),
            F.when(hora < 6, "madrugada").when(hora < 12, "mañana")
             .when(hora < 18, "tarde").otherwise("noche").alias("franja"))
    except Exception as error:
        logger.error(f"crear_dimension_hora: fallo: {error}")
        raise
    logger.info("crear_dimension_hora: ok")
    return resultado


# Cruza productos con categorías y marcas y asigna su clave sustituta.
def crear_dimension_producto(productos, categorias, marcas, logger):
    logger.info("crear_dimension_producto: inicio")
    try:
        categoria = categorias.select("cod_categoria", F.col("nombre").alias("categoria"))
        marca = marcas.select("cod_marca", F.col("nombre").alias("marca"), "es_marca_propia")
        datos = (productos.select("sku", F.col("descripcion").alias("nombre"), "cod_categoria", "cod_marca")
                 .join(F.broadcast(categoria), "cod_categoria", "left").join(F.broadcast(marca), "cod_marca", "left"))
        if datos.filter(F.col("cod_categoria").isNotNull() & F.col("categoria").isNull()).limit(1).count():
            raise ValueError("Hay productos con categoría no encontrada")
        if datos.filter(F.col("cod_marca").isNotNull() & F.col("marca").isNull()).limit(1).count():
            raise ValueError("Hay productos con marca no encontrada")
        resultado = crear_dimension_clave(datos, "sku", "producto_sk", logger)
    except Exception as error:
        logger.error(f"crear_dimension_producto: fallo: {error}")
        raise
    logger.info("crear_dimension_producto: ok")
    return resultado


# Incorpora zona y geografía a las tiendas y asigna su clave sustituta.
def crear_dimension_tienda(tiendas, zonas, logger):
    logger.info("crear_dimension_tienda: inicio")
    try:
        zonas = zonas.select("cod_zona", F.col("nombre").alias("nombre_zona"))
        datos = (tiendas.select("cod_tienda", "nombre", "formato", "cod_zona", "cod_municipio_dane",
                                "latitud", "longitud", "area_venta_m2", "estado", "fecha_apertura", "fecha_cierre",
                                F.col("divipola_nombre_municipio").alias("municipio"),
                                F.lpad(F.col("divipola_codigo_departamento"), 2, "0").alias("cod_departamento"),
                                F.col("divipola_nombre_departamento").alias("departamento"),
                                F.col("divipola_region").alias("region"))
                 .join(F.broadcast(zonas), "cod_zona", "left"))
        if datos.filter(F.col("nombre_zona").isNull() | F.col("municipio").isNull() | F.col("cod_departamento").isNull()).limit(1).count():
            raise ValueError("Hay tiendas sin zona o sin geografía válida")
        resultado = crear_dimension_clave(datos, "cod_tienda", "tienda_sk", logger)
    except Exception as error:
        logger.error(f"crear_dimension_tienda: fallo: {error}")
        raise
    logger.info("crear_dimension_tienda: ok")
    return resultado


# Relaciona los horarios con la tienda y valida su llave.
def crear_dimension_horario(horarios, dim_tienda, logger):
    logger.info("crear_dimension_horario: inicio")
    try:
        resultado = (horarios.select("cod_tienda", "dia_semana", "vigente_desde", "vigente_hasta",
                                     "es_24h", "hora_apertura", "hora_cierre")
                     .join(dim_tienda.select("cod_tienda", "tienda_sk"), "cod_tienda", "left"))
        if resultado.filter(F.col("tienda_sk").isNull()).limit(1).count():
            raise ValueError("Hay horarios sin tienda en la dimensión")
        if resultado.groupBy("tienda_sk", "dia_semana", "vigente_desde").count().filter(F.col("count") > 1).limit(1).count():
            raise ValueError("Hay horarios repetidos para una tienda, día y vigencia")
    except Exception as error:
        logger.error(f"crear_dimension_horario: fallo: {error}")
        raise
    logger.info("crear_dimension_horario: ok")
    return resultado


# Agrupa ventas emitidas por los granos diario y horario del dw.
def crear_agregados_ventas(ventas, logger):
    """Agrupa hechos a los granos del esquema dw sin duplicar facturas multilinea."""
    logger.info("crear_agregados_ventas: inicio")
    try:
        activas = ventas.filter(F.col("estado") == "E")
        factura = F.struct("cod_tienda", "prefijo", "numero")
        diario = (activas.groupBy("fecha_sk", "tienda_sk", "canal_sk")
                  .agg(F.countDistinct(factura).alias("num_facturas"), F.count(F.lit(1)).alias("num_lineas"),
                       F.sum("cantidad").alias("unidades"), F.sum("venta_bruta").alias("venta_bruta"),
                       F.sum("descuento").alias("descuento"), F.sum("venta_neta").alias("venta_neta"),
                       F.sum("iva").alias("iva"), F.sum("venta_total").alias("venta_total")))
        horario = (activas.groupBy("anio", "mes", "tienda_sk", "dia_semana", "hora_sk", "es_festivo")
                   .agg(F.countDistinct(factura).alias("num_facturas"), F.sum("venta_neta").alias("venta_neta")))
    except Exception as error:
        logger.error(f"crear_agregados_ventas: fallo: {error}")
        raise
    logger.info("crear_agregados_ventas: ok (evaluación diferida)")
    return diario, horario


# Agrupa ventas emitidas por categoría/tienda y por marca/zona/departamento/formato al mes.
def crear_agregados_productos(ventas, dim_producto, dim_tienda, logger):
    """Genera los agregados mensuales de productos (P8) solo con facturas emitidas."""
    logger.info("crear_agregados_productos: inicio")
    try:
        activas = ventas.filter(F.col("estado") == "E")
        con_prod = activas.join(
            F.broadcast(dim_producto.select("producto_sk", "cod_categoria", "categoria",
                                            "cod_marca", "marca", "es_marca_propia")),
            "producto_sk", "left",
        )
        categorias = (con_prod.groupBy("anio", "mes", "tienda_sk", "cod_categoria", "categoria")
                      .agg(F.count(F.lit(1)).alias("num_lineas"),
                           F.sum("cantidad").alias("unidades"),
                           F.sum("venta_neta").alias("venta_neta")))
        marcas = (con_prod.join(
            F.broadcast(dim_tienda.select("tienda_sk", "cod_zona", "nombre_zona",
                                          "cod_departamento", "departamento", "formato")),
            "tienda_sk", "left",
        ).groupBy("anio", "mes", "cod_zona", "nombre_zona", "cod_departamento", "departamento",
                  "formato", "cod_marca", "marca", "es_marca_propia")
          .agg(F.count(F.lit(1)).alias("num_lineas"),
               F.sum("cantidad").alias("unidades"),
               F.sum("venta_neta").alias("venta_neta")))
    except Exception as error:
        logger.error(f"crear_agregados_productos: fallo: {error}")
        raise
    logger.info("crear_agregados_productos: ok (evaluación diferida)")
    return categorias, marcas


# Agrupa pagos de facturas emitidas por fecha, tienda y medio de pago.
def crear_agregado_pagos(pagos, logger):
    """Agrupa los pagos de facturas emitidas por día, tienda y medio de pago."""
    logger.info("crear_agregado_pagos: inicio")
    try:
        resultado = (pagos.filter(F.col("estado") == "E")
                     .groupBy("fecha_sk", "tienda_sk", "medio_pago_sk")
                     .agg(F.count(F.lit(1)).alias("num_pagos"), F.sum("valor").alias("valor")))
    except Exception as error:
        logger.error(f"crear_agregado_pagos: fallo: {error}")
        raise
    logger.info("crear_agregado_pagos: ok (evaluación diferida)")
    return resultado


# Une líneas y dimensiones para producir una fila por línea de factura.
def crear_hecho_ventas(facturas, detalles, dim_cliente, dim_tienda, dim_producto, dim_canal, dim_fecha, logger):
    """Crea una fila por línea; fecha_hora de silver ya está en hora colombiana."""
    logger.info("crear_hecho_ventas: inicio")
    try:
        llaves = ["cod_tienda", "prefijo", "numero"]
        cabecera = facturas.select(*llaves, "fecha_hora", "cod_canal", "cliente_hash", "estado")
        cabecera = asignar_cliente_factura(cabecera, dim_cliente, logger)
        lineas = detalles.select(*llaves, "linea", "sku", "cantidad", "precio_unitario",
                                 "descuento_linea", "iva_linea", "total_linea")
        resultado = (lineas.join(cabecera, llaves, "left")
                     .join(F.broadcast(dim_tienda.select("cod_tienda", "tienda_sk")), "cod_tienda", "left")
                     .join(F.broadcast(dim_producto.select("sku", "producto_sk")), "sku", "left")
                     .join(F.broadcast(dim_canal.select("cod_canal", "canal_sk")), "cod_canal", "left")
                     .withColumn("fecha_sk", F.date_format("fecha_hora", "yyyyMMdd").cast("int"))
                     .join(F.broadcast(dim_fecha.select("fecha_sk", "dia_semana", "es_festivo")), "fecha_sk", "left")
                     .withColumn("hora_sk", F.hour("fecha_hora"))
                     .withColumn("anio", F.year("fecha_hora"))
                     .withColumn("mes", F.month("fecha_hora"))
                     .withColumn("venta_bruta", (F.col("cantidad") * F.col("precio_unitario")).cast("decimal(16,2)"))
                     .withColumn("descuento", F.coalesce(F.col("descuento_linea"), F.lit(0)).cast("decimal(16,2)"))
                     .withColumn("iva", F.col("iva_linea").cast("decimal(16,2)"))
                     .withColumn("venta_total", F.col("total_linea").cast("decimal(16,2)"))
                     .withColumn("venta_neta", (F.col("total_linea") - F.col("iva_linea")).cast("decimal(16,2)")))
        obligatorias = ["fecha_sk", "hora_sk", "tienda_sk", "producto_sk", "canal_sk", "cliente_sk", "dia_semana", "estado", "linea", "cantidad", "precio_unitario", "iva_linea", "total_linea"]
        invalidos = F.lit(False)
        for columna in obligatorias:
            invalidos = invalidos | F.col(columna).isNull()
        if resultado.filter(invalidos).limit(1).count():
            raise ValueError("Hay líneas sin factura o sin referencia a una dimensión")
        if resultado.count() != lineas.count():
            raise ValueError("Las uniones alteraron la cantidad de líneas de venta")
    except Exception as error:
        logger.error(f"crear_hecho_ventas: fallo: {error}")
        raise
    logger.info("crear_hecho_ventas: ok")
    return resultado


# Une pagos y dimensiones para producir una fila por pago de factura.
def crear_hecho_pagos(facturas, pagos, dim_tienda, dim_medio_pago, dim_fecha, logger):
    """Crea una fila por pago conservando el estado y la fecha de su factura."""
    logger.info("crear_hecho_pagos: inicio")
    try:
        llaves = ["cod_tienda", "prefijo", "numero"]
        cabecera = facturas.select(*llaves, "fecha_hora", "estado")
        lineas = pagos.select(*llaves, "secuencia", "cod_medio_pago", "valor")
        resultado = (lineas.join(cabecera, llaves, "left")
                     .join(F.broadcast(dim_tienda.select("cod_tienda", "tienda_sk")), "cod_tienda", "left")
                     .join(F.broadcast(dim_medio_pago.select("cod_medio_pago", "medio_pago_sk")), "cod_medio_pago", "left")
                     .withColumn("fecha_sk", F.date_format("fecha_hora", "yyyyMMdd").cast("int"))
                     .join(F.broadcast(dim_fecha.select("fecha_sk", F.lit(True).alias("_fecha_valida"))), "fecha_sk", "left")
                     .withColumn("anio", F.year("fecha_hora"))
                     .withColumn("mes", F.month("fecha_hora")))
        # Las dimensiones deben conservar exactamente una fila por pago.
        if resultado.count() != lineas.count():
            raise ValueError("Hay pagos sin fecha o con referencias duplicadas")
        if resultado.filter(F.col("tienda_sk").isNull() | F.col("medio_pago_sk").isNull() | F.col("estado").isNull() | F.col("_fecha_valida").isNull() | F.col("valor").isNull() | F.col("secuencia").isNull()).limit(1).count():
            raise ValueError("Hay pagos sin factura o sin referencia a una dimensión")
        resultado = resultado.drop("_fecha_valida")
    except Exception as error:
        logger.error(f"crear_hecho_pagos: fallo: {error}")
        raise
    logger.info("crear_hecho_pagos: ok")
    return resultado


# Convierte las columnas mensuales de metas en filas por tienda y mes.
def crear_hecho_metas(metas, dim_tienda, logger):
    """Convierte columnas mensuales en filas tienda × mes."""
    logger.info("crear_hecho_metas: inicio")
    try:
        nombres = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
        columnas = []
        for columna in metas.columns:
            coincidencia = re.fullmatch(r"([a-z]{3})_([0-9]{2})", columna)
            if coincidencia and coincidencia.group(1) in nombres:
                columnas.append(F.struct(F.lit(2000 + int(coincidencia.group(2))).alias("anio"),
                                         F.lit(nombres.index(coincidencia.group(1)) + 1).alias("mes"),
                                         F.col(columna).cast("decimal(16,2)").alias("meta_venta")))
        if not columnas:
            raise ValueError("El catálogo de metas no contiene meses reconocidos")
        filas = (metas.select(F.col("codigo_tienda").alias("cod_tienda"), F.explode(F.array(*columnas)).alias("meta"))
                 .select("cod_tienda", "meta.*").filter(F.col("meta_venta").isNotNull()))
        resultado = filas.join(dim_tienda.select("cod_tienda", "tienda_sk"), "cod_tienda", "left")
        if resultado.filter(F.col("meta_venta") < 0).limit(1).count():
            raise ValueError("Hay metas negativas")
        sin_tienda = [r.cod_tienda for r in resultado.filter(F.col("tienda_sk").isNull())
                      .select("cod_tienda").distinct().orderBy("cod_tienda").collect()]
        if sin_tienda:
            logger.info(f"crear_hecho_metas: se omiten metas de tiendas que aún no existen: {sin_tienda}")
            resultado = resultado.filter(F.col("tienda_sk").isNotNull())
        if resultado.groupBy("tienda_sk", "anio", "mes").count().filter(F.col("count") > 1).limit(1).count():
            raise ValueError("Hay metas duplicadas para una tienda y mes")
    except Exception as error:
        logger.error(f"crear_hecho_metas: fallo: {error}")
        raise
    logger.info("crear_hecho_metas: ok")
    return resultado
