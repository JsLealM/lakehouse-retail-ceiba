"""Transformaciones Spark de silver; no ejecuta jobs ni accede a AWS al importarse."""

import re
import json

from pyspark.sql import Window
from pyspark.sql import functions as F


def leer_configuracion_json(spark, ruta, logger):
    """Lee un único archivo JSON, tanto en el sistema local como en S3."""
    logger.info(f"leer_configuracion_json: inicio ruta={ruta}")
    try:
        archivos = spark.sparkContext.wholeTextFiles(ruta, minPartitions=1).collect()
        if len(archivos) != 1:
            raise ValueError("Se esperaba exactamente un archivo de configuración")
        resultado = json.loads(archivos[0][1])
    except Exception as error:
        logger.error(f"leer_configuracion_json: fallo ruta={ruta}: {error}")
        raise
    logger.info(f"leer_configuracion_json: ok ruta={ruta}")
    return resultado


def leer_fuente_bronze(spark, raiz, especificacion, logger):
    """Lee la ruta exacta de la fuente y lote definidos por el catálogo de bronze."""
    tabla = especificacion["tabla"]
    fuente = especificacion["fuente"]
    lote = especificacion["lote"]
    ruta = f"{raiz}/bronze/{tabla}/fuente={fuente}/lote={lote}/"
    logger.info(f"leer_fuente_bronze: inicio tabla={tabla} fuente={fuente} lote={lote}")
    try:
        df = spark.read.parquet(ruta)
    except Exception as error:
        logger.error(f"leer_fuente_bronze: fallo tabla={tabla} fuente={fuente} lote={lote}: {error}")
        raise
    logger.info(f"leer_fuente_bronze: ok tabla={tabla} fuente={fuente} lote={lote}")
    return df


def normalizar_nombres_columnas(df, equivalencias, logger):
    """Convierte camelCase y mayúsculas a snake_case y aplica alias por fuente."""
    logger.info("normalizar_nombres_columnas: inicio")
    try:
        nombres = []
        for original in df.columns:
            nombre = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", original).lower()
            nombres.append(equivalencias.get(nombre, nombre))
        if len(nombres) != len(set(nombres)):
            raise ValueError("Hay columnas que se convierten al mismo nombre")
        resultado = df.toDF(*nombres)
    except Exception as error:
        logger.error(f"normalizar_nombres_columnas: fallo: {error}")
        raise
    logger.info("normalizar_nombres_columnas: ok")
    return resultado


def expandir_arreglo_ventas(df, arreglo, logger):
    """Expande detalle o pagos de forma independiente y conserva la llave de factura."""
    logger.info(f"expandir_arreglo_ventas: inicio arreglo={arreglo}")
    try:
        llaves = ["cod_tienda", "prefijo", "numero"]
        # updated_at pertenece a la factura, no a cada detalle o pago.
        control = [c for c in ("_lote", "_fecha_ingesta") if c in df.columns]
        resultado = (df.select(*llaves, *control, F.explode(F.col(arreglo)).alias("elemento"))
                     .select(*llaves, *control, "elemento.*"))
    except Exception as error:
        logger.error(f"expandir_arreglo_ventas: fallo arreglo={arreglo}: {error}")
        raise
    logger.info(f"expandir_arreglo_ventas: ok arreglo={arreglo}")
    return resultado


def anonimizar_documento_cliente(df, tipo, numero, logger):
    """Genera el mismo hash para cliente y factura; elimina el documento y su tipo."""
    logger.info("anonimizar_documento_cliente: inicio")
    try:
        if tipo not in df.columns or numero not in df.columns:
            raise ValueError("Faltan las columnas de identificación del cliente")
        tipo_col = F.trim(F.col(tipo).cast("string"))
        numero_col = F.trim(F.col(numero).cast("string"))
        incompleto = (tipo_col.isNull() | (tipo_col == "")) != (numero_col.isNull() | (numero_col == ""))
        if df.filter(incompleto).limit(1).count():
            raise ValueError("Hay documentos de cliente incompletos")
        resultado = (df.withColumn("cliente_hash", F.when(
            tipo_col.isNotNull() & (tipo_col != "") & numero_col.isNotNull() & (numero_col != ""),
            F.sha2(F.concat(tipo_col, numero_col), 256)))
            .drop(tipo, numero))
    except Exception as error:
        logger.error(f"anonimizar_documento_cliente: fallo: {error}")
        raise
    logger.info("anonimizar_documento_cliente: ok")
    return resultado


def validar_codigos_dane(df, divipola, columna, columna_catalogo, logger):
    """Normaliza códigos y marca los nulos, inválidos o ausentes del catálogo."""
    logger.info("validar_codigos_dane: inicio")
    try:
        valor = F.trim(F.col(columna).cast("string"))
        valido = valor.rlike(r"^[0-9]{1,5}$")
        normalizado = F.when(valido, F.lpad(valor, 5, "0"))
        valor_catalogo = F.trim(F.col(columna_catalogo).cast("string"))
        atributos = [c for c in divipola.columns if c != columna_catalogo and not c.startswith("_")]
        catalogo = (divipola.where(valor_catalogo.rlike(r"^[0-9]{1,5}$"))
                    .select(F.lpad(valor_catalogo, 5, "0").alias("_dane_catalogo"),
                            *[F.col(c).alias(f"divipola_{c}") for c in atributos]).dropDuplicates())
        if catalogo.groupBy("_dane_catalogo").count().filter(F.col("count") > 1).limit(1).count():
            raise ValueError("DIVIPOLA contiene atributos distintos para un mismo código")
        resultado = (df.withColumn("_dane_original", valor)
                     .withColumn(columna, normalizado)
                     .join(catalogo, F.col(columna) == F.col("_dane_catalogo"), "left")
                     .withColumn("estado_dane", F.when(F.col("_dane_original").isNull() | (F.col("_dane_original") == ""), "ausente")
                                 .when(F.col(columna).isNull(), "formato_invalido")
                                 .when(F.col("_dane_catalogo").isNull(), "no_encontrado")
                                 .otherwise("valido"))
                     .drop("_dane_original", "_dane_catalogo"))
    except Exception as error:
        logger.error(f"validar_codigos_dane: fallo: {error}")
        raise
    logger.info("validar_codigos_dane: ok")
    return resultado


def deduplicar_llaves_negocio(df, llaves, orden, logger):
    """Selecciona una versión por llave usando criterios de orden explícitos."""
    logger.info(f"deduplicar_llaves_negocio: inicio llaves={llaves}")
    try:
        faltantes = set(llaves + orden) - set(df.columns)
        if faltantes:
            raise ValueError(f"Faltan columnas para deduplicar: {sorted(faltantes)}")
        condicion_nula = None
        for llave in llaves:
            condicion_nula = F.col(llave).isNull() if condicion_nula is None else condicion_nula | F.col(llave).isNull()
        if df.filter(condicion_nula).limit(1).count():
            raise ValueError("Hay llaves de negocio nulas")
        columnas_dato = sorted(c for c in df.columns if c not in {"_hash_registro", "_fecha_ingesta"})
        huella = F.sha2(F.to_json(F.struct(*[F.col(c) for c in columnas_dato]), {"ignoreNullFields": "false"}), 256)
        ventana = Window.partitionBy(*llaves).orderBy(*[F.col(c).desc_nulls_last() for c in orden], F.col("_huella_silver").desc())
        resultado = (df.withColumn("_huella_silver", huella)
                     .withColumn("_posicion", F.row_number().over(ventana))
                     .filter(F.col("_posicion") == 1).drop("_posicion", "_huella_silver"))
    except Exception as error:
        logger.error(f"deduplicar_llaves_negocio: fallo: {error}")
        raise
    logger.info("deduplicar_llaves_negocio: ok (evaluación diferida)")
    return resultado


def convertir_importes_decimales(df, tipos, coma_decimal, logger):
    """Convierte las columnas indicadas; rechaza valores no vacíos que no se puedan tipar."""
    logger.info("convertir_importes_decimales: inicio")
    try:
        resultado = df
        conversiones = {}
        invalidos = None
        for columna, tipo in tipos.items():
            if columna not in resultado.columns:
                continue
            original = F.trim(F.col(columna).cast("string"))
            texto = F.regexp_replace(original, ",", ".") if coma_decimal else original
            convertido = texto.cast(tipo)
            invalido = original.isNotNull() & (original != "") & convertido.isNull()
            invalidos = invalido if invalidos is None else invalidos | invalido
            conversiones[columna] = convertido
        if invalidos is not None and resultado.filter(invalidos).limit(1).count():
            raise ValueError("Hay valores decimales inválidos")
        resultado = resultado.withColumns(conversiones) if conversiones else resultado
    except Exception as error:
        logger.error(f"convertir_importes_decimales: fallo: {error}")
        raise
    logger.info("convertir_importes_decimales: ok")
    return resultado


def normalizar_estado_factura(df, logger):
    """Convierte los estados conocidos y falla ante un estado desconocido."""
    logger.info("normalizar_estado_factura: inicio")
    try:
        estado = F.upper(F.trim(F.col("estado")))
        if df.filter(estado.isNull() | ~estado.isin("EMITIDA", "ANULADA", "E", "A")).limit(1).count():
            raise ValueError("Estado de factura desconocido o nulo")
        resultado = df.withColumn("estado", F.when(estado == "EMITIDA", "E")
                                  .when(estado == "ANULADA", "A").otherwise(estado))
    except Exception as error:
        logger.error(f"normalizar_estado_factura: fallo: {error}")
        raise
    logger.info("normalizar_estado_factura: ok")
    return resultado


def convertir_fecha_hora_bogota(df, columna, formato, zona_origen, logger):
    """Requiere sesión Spark UTC; interpreta timestamps con offset o valores locales sin offset."""
    logger.info(f"convertir_fecha_hora_bogota: inicio columna={columna}")
    try:
        original = F.trim(F.col(columna).cast("string"))
        fecha = F.to_timestamp(original, formato) if formato else F.to_timestamp(original)
        if zona_origen == "utc":
            fecha = F.from_utc_timestamp(fecha, "America/Bogota")
        elif zona_origen != "local":
            raise ValueError("Zona de origen no admitida")
        if df.filter(original.isNotNull() & (original != "") & fecha.isNull()).limit(1).count():
            raise ValueError(f"Fecha inválida en {columna}")
        resultado = df.withColumn(columna, fecha)
    except Exception as error:
        logger.error(f"convertir_fecha_hora_bogota: fallo columna={columna}: {error}")
        raise
    logger.info(f"convertir_fecha_hora_bogota: ok columna={columna}")
    return resultado


def convertir_tipos_basicos(df, tabla, reglas, logger):
    """Unifica las fechas y los booleanos de archivos y tablas de Neon."""
    logger.info(f"convertir_tipos_basicos: inicio tabla={tabla}")
    try:
        resultado = df
        especificaciones = [(c, "date") for c in reglas.get("fechas", {}).get(tabla, [])]
        especificaciones += [(c, "boolean") for c in reglas.get("booleanos", {}).get(tabla, [])]
        invalidos = None
        conversiones = {}
        for columna, tipo in especificaciones:
            if columna not in resultado.columns:
                continue
            original = F.trim(F.col(columna).cast("string"))
            convertido = original.cast(tipo)
            invalido = original.isNotNull() & (original != "") & convertido.isNull()
            invalidos = invalido if invalidos is None else invalidos | invalido
            conversiones[columna] = convertido
        if invalidos is not None and resultado.filter(invalidos).limit(1).count():
            raise ValueError(f"Fecha o booleano inválido en {tabla}")
        resultado = resultado.withColumns(conversiones) if conversiones else resultado
    except Exception as error:
        logger.error(f"convertir_tipos_basicos: fallo tabla={tabla}: {error}")
        raise
    logger.info(f"convertir_tipos_basicos: ok tabla={tabla}")
    return resultado


def normalizar_fuente_bronze(df, tabla, lote, reglas, logger):
    """Adapta una fuente de bronze a nombres y tipos relacionales conocidos."""
    logger.info(f"normalizar_fuente_bronze: inicio tabla={tabla} lote={lote}")
    try:
        alias = reglas["alias_lote_03"].get(tabla, {}) if lote == "lote_03" else {}
        resultado = normalizar_nombres_columnas(df, alias, logger)
        if tabla == "factura" and lote == "lote_03":
            resultado = (resultado.withColumn("fecha_hora", F.concat_ws(" ", "fecha", "hora"))
                         .drop("fecha", "hora"))
        if tabla == "factura":
            resultado = resultado.drop("detalle", "pagos")
            resultado = normalizar_estado_factura(resultado, logger)
        resultado = convertir_importes_decimales(resultado, reglas["decimales"].get(tabla, {}), lote == "lote_03", logger)
        resultado = convertir_tipos_basicos(resultado, tabla, reglas, logger)
        if tabla == "factura":
            if lote == "lote_03":
                resultado = convertir_fecha_hora_bogota(resultado, "fecha_hora", "dd/MM/yyyy HH:mm:ss", "local", logger)
                resultado = convertir_fecha_hora_bogota(resultado, "updated_at", "dd/MM/yyyy HH:mm:ss", "local", logger)
            else:
                for nombre in ("fecha_hora", "updated_at"):
                    resultado = convertir_fecha_hora_bogota(resultado, nombre, None, "utc", logger)
            resultado = anonimizar_documento_cliente(resultado, "cliente_tipo_doc", "cliente_num_doc", logger)
        elif tabla == "cliente":
            for nombre in ("updated_at", "fecha_registro"):
                if nombre in resultado.columns:
                    resultado = convertir_fecha_hora_bogota(resultado, nombre, None, "utc", logger)
            resultado = anonimizar_documento_cliente(resultado, "tipo_documento", "numero_documento", logger)
        elif tabla == "tienda" and "updated_at" in resultado.columns:
            resultado = convertir_fecha_hora_bogota(resultado, "updated_at", None, "utc", logger)
        for columna in reglas.get("enteros", {}).get(tabla, []):
            if columna in resultado.columns:
                texto = F.trim(F.col(columna).cast("string"))
                convertido = texto.cast("int")
                if resultado.filter(texto.isNotNull() & (texto != "") & convertido.isNull()).limit(1).count():
                    raise ValueError(f"Valor entero inválido en {columna}")
                resultado = resultado.withColumn(columna, convertido)
        if "numero" in resultado.columns:
            valor = F.trim(F.col("numero").cast("string"))
            numero = valor.cast("long")
            if resultado.filter(valor.isNotNull() & (valor != "") & numero.isNull()).limit(1).count():
                raise ValueError("Número de factura inválido")
            resultado = resultado.withColumn("numero", numero)
    except Exception as error:
        logger.error(f"normalizar_fuente_bronze: fallo tabla={tabla} lote={lote}: {error}")
        raise
    logger.info(f"normalizar_fuente_bronze: ok tabla={tabla} lote={lote}")
    return resultado


def extraer_componentes_ventas(df, reglas, logger):
    """Separa cabeceras, líneas y pagos de ventas JSON antes de cualquier unión."""
    logger.info("extraer_componentes_ventas: inicio")
    try:
        cabeceras = normalizar_nombres_columnas(df, {}, logger)
        detalle = expandir_arreglo_ventas(cabeceras, "detalle", logger)
        pagos = expandir_arreglo_ventas(cabeceras, "pagos", logger)
        resultado = {
            "factura": normalizar_fuente_bronze(cabeceras, "factura", "lote_02", reglas, logger),
            "detalle_factura": normalizar_fuente_bronze(detalle, "detalle_factura", "lote_02", reglas, logger),
            "pago_factura": normalizar_fuente_bronze(pagos, "pago_factura", "lote_02", reglas, logger),
        }
    except Exception as error:
        logger.error(f"extraer_componentes_ventas: fallo: {error}")
        raise
    logger.info("extraer_componentes_ventas: ok")
    return resultado


def reconciliar_lotes_bronze(fuentes, tabla, reglas, logger):
    """Reconcilia versiones ya normalizadas; updated_at prevalece sobre el orden del lote."""
    logger.info(f"reconciliar_lotes_bronze: inicio tabla={tabla}")
    try:
        if not fuentes or tabla not in reglas["llaves"]:
            raise ValueError(f"No hay fuentes o llaves configuradas para {tabla}")
        acumulado = None
        for lote, df in fuentes:
            if lote not in reglas["orden_lotes"]:
                raise ValueError(f"Lote no configurado: {lote}")
            df = df.withColumn("_prioridad_lote", F.lit(reglas["orden_lotes"][lote]))
            acumulado = df if acumulado is None else acumulado.unionByName(df, allowMissingColumns=True)
        orden = []
        if "updated_at" in acumulado.columns:
            orden.append("updated_at")
        orden.append("_prioridad_lote")
        resultado = deduplicar_llaves_negocio(acumulado, reglas["llaves"][tabla], orden, logger)
        resultado = resultado.drop("_prioridad_lote")
    except Exception as error:
        logger.error(f"reconciliar_lotes_bronze: fallo tabla={tabla}: {error}")
        raise
    logger.info(f"reconciliar_lotes_bronze: ok tabla={tabla} (evaluación diferida)")
    return resultado


def seleccionar_columnas_silver(df, tabla, reglas, logger):
    """Conserva el contrato de silver, trazabilidad y atributos geográficos calculados."""
    logger.info(f"seleccionar_columnas_silver: inicio tabla={tabla}")
    try:
        if tabla not in reglas["columnas_silver"]:
            raise ValueError(f"No hay selección de columnas para {tabla}")
        permitidas = set(reglas["columnas_silver"][tabla])
        permitidas.update({"_origen", "_fuente", "_lote", "_fecha_ingesta", "_hash_registro"})
        patron = reglas.get("patron_columnas_metas", "(?!)")
        columnas = [c for c in df.columns if c in permitidas or c.startswith("divipola_")
                    or (tabla == "metas_venta" and re.fullmatch(patron, c))]
        faltantes = set(reglas["llaves"][tabla]) - set(columnas)
        if faltantes:
            raise ValueError(f"Faltan llaves de negocio en {tabla}: {sorted(faltantes)}")
        resultado = df.select(*columnas)
    except Exception as error:
        logger.error(f"seleccionar_columnas_silver: fallo tabla={tabla}: {error}")
        raise
    logger.info(f"seleccionar_columnas_silver: ok tabla={tabla}")
    return resultado


def normalizar_catalogo_bronze(df, tabla, reglas, logger):
    """Tipa los catálogos que necesita gold, conservando sus claves y trazabilidad."""
    logger.info(f"normalizar_catalogo_bronze: inicio tabla={tabla}")
    try:
        resultado = normalizar_nombres_columnas(df, {}, logger)
        if tabla == "divipola_geografia":
            for columna, longitud in (("codigo_departamento", 2), ("codigo_municipio", 5)):
                valor = F.trim(F.col(columna).cast("string"))
                if resultado.filter(valor.isNull() | ~valor.rlike(f"^[0-9]{{1,{longitud}}}$")).limit(1).count():
                    raise ValueError(f"Código inválido en catálogo: {columna}")
                resultado = resultado.withColumn(columna, F.lpad(valor, longitud, "0"))
            resultado = convertir_importes_decimales(resultado, {"latitud": "decimal(9,6)", "longitud": "decimal(9,6)"}, False, logger)
        elif tabla == "festivos_colombia":
            texto = F.trim(F.col("fecha").cast("string"))
            fecha = F.to_date(texto, "yyyy-MM-dd")
            if resultado.filter(texto.isNull() | fecha.isNull()).limit(1).count():
                raise ValueError("Fecha inválida en catálogo de festivos")
            resultado = resultado.withColumn("fecha", fecha)
        elif tabla == "metas_venta":
            patron = reglas["patron_columnas_metas"]
            columnas = [c for c in resultado.columns if re.fullmatch(patron, c)]
            if not columnas:
                raise ValueError("El catálogo de metas no contiene columnas mensuales")
            invalido = None
            for columna in columnas:
                original = F.trim(F.col(columna).cast("string"))
                expresion = original.isNotNull() & (original != "") & original.cast("decimal(14,2)").isNull()
                invalido = expresion if invalido is None else invalido | expresion
            if resultado.filter(invalido).limit(1).count():
                raise ValueError("El catálogo de metas contiene importes inválidos")
            resultado = resultado.select(*[F.col(c).cast("decimal(14,2)").alias(c) if c in columnas else F.col(c)
                                            for c in resultado.columns])
        else:
            raise ValueError(f"Catálogo no soportado: {tabla}")
        resultado = seleccionar_columnas_silver(resultado, tabla, reglas, logger)
    except Exception as error:
        logger.error(f"normalizar_catalogo_bronze: fallo tabla={tabla}: {error}")
        raise
    logger.info(f"normalizar_catalogo_bronze: ok tabla={tabla}")
    return resultado


def procesar_lote_transaccional(spark, raiz, lote, fuentes_bronze, reglas, divipola, logger):
    """Lee y normaliza las fuentes transaccionales de un lote sin escribir resultados."""
    logger.info(f"procesar_lote_transaccional: inicio lote={lote}")
    try:
        if lote not in reglas["orden_lotes"]:
            raise ValueError(f"Lote transaccional no configurado: {lote}")
        fuentes = [f for f in fuentes_bronze if f["lote"] == lote]
        if not fuentes:
            raise ValueError(f"No hay fuentes configuradas para {lote}")
        resultado = {}
        for spec in fuentes:
            tabla = spec["tabla"]
            if tabla not in reglas["llaves"]:
                raise ValueError(f"Tabla sin llave configurada: {tabla}")
            df = leer_fuente_bronze(spark, raiz, spec, logger)
            if tabla == "factura" and lote == "lote_02":
                tablas = extraer_componentes_ventas(df, reglas, logger)
            else:
                tablas = {tabla: normalizar_fuente_bronze(df, tabla, lote, reglas, logger)}
            for destino, transformado in tablas.items():
                if destino in resultado:
                    raise ValueError(f"Más de una fuente para {destino} en {lote}")
                if destino in ("cliente", "tienda"):
                    if divipola is None:
                        raise ValueError("DIVIPOLA es obligatorio para cliente y tienda")
                    transformado = validar_codigos_dane(transformado, divipola, "cod_municipio_dane", "codigo_municipio", logger)
                transformado = seleccionar_columnas_silver(transformado, destino, reglas, logger)
                resultado[destino] = transformado
    except Exception as error:
        logger.error(f"procesar_lote_transaccional: fallo lote={lote}: {error}")
        raise
    logger.info(f"procesar_lote_transaccional: ok lote={lote} tablas={len(resultado)}")
    return resultado


def preparar_particiones_silver(df, tabla, reglas, logger):
    """Usa fecha de negocio configurada o, en su defecto, la ingesta de bronze."""
    logger.info(f"preparar_particiones_silver: inicio tabla={tabla}")
    try:
        nombre = reglas.get("fecha_particion", {}).get(tabla)
        if not nombre or nombre not in df.columns:
            nombre = "_fecha_ingesta"
        if nombre not in df.columns:
            raise ValueError(f"No hay fecha de partición ni fecha de ingesta para {tabla}")
        fecha = F.to_timestamp(F.col(nombre))
        if df.filter(fecha.isNull()).limit(1).count():
            raise ValueError(f"Hay fechas de partición nulas o inválidas en {tabla}.{nombre}")
        resultado = df.withColumn("anio", F.year(fecha)).withColumn("mes", F.month(fecha))
    except Exception as error:
        logger.error(f"preparar_particiones_silver: fallo tabla={tabla}: {error}")
        raise
    logger.info(f"preparar_particiones_silver: ok tabla={tabla} columna={nombre}")
    return resultado


def escribir_parquet_temporal(df, ruta, tabla, logger):
    """Escribe una ruta temporal nueva; nunca sobrescribe una ruta existente."""
    logger.info(f"escribir_parquet_temporal: inicio tabla={tabla} ruta={ruta}")
    try:
        df.write.mode("errorifexists").partitionBy("anio", "mes").parquet(ruta)
    except Exception as error:
        logger.error(f"escribir_parquet_temporal: fallo tabla={tabla}: {error}")
        raise
    logger.info(f"escribir_parquet_temporal: ok tabla={tabla}")


def publicar_parquet_silver(spark, temporal, destino, respaldo, logger):
    """Publica una tabla temporal y trata de restaurar la anterior ante fallos de promoción."""
    logger.info(f"publicar_parquet_silver: inicio destino={destino}")
    anterior_movido = False
    try:
        jvm = spark.sparkContext._jvm
        configuracion = spark.sparkContext._jsc.hadoopConfiguration()
        origen = jvm.org.apache.hadoop.fs.Path(temporal)
        actual = jvm.org.apache.hadoop.fs.Path(destino)
        copia = jvm.org.apache.hadoop.fs.Path(respaldo)
        fs = actual.getFileSystem(configuracion)
        if fs.exists(copia):
            raise ValueError("La ruta de respaldo ya existe")
        fs.mkdirs(actual.getParent())
        fs.mkdirs(copia.getParent())
        if fs.exists(actual):
            if not fs.rename(actual, copia):
                raise RuntimeError("No se pudo respaldar la tabla silver anterior")
            anterior_movido = True
        if not fs.rename(origen, actual):
            raise RuntimeError("No se pudo publicar la tabla silver")
        if anterior_movido and not fs.delete(copia, True):
            logger.error(f"publicar_parquet_silver: no se pudo borrar el respaldo {respaldo}")
    except Exception as error:
        if anterior_movido:
            try:
                if not fs.exists(actual) and not fs.rename(copia, actual):
                    logger.error(f"publicar_parquet_silver: no se pudo restaurar {respaldo}")
            except Exception as restauracion:
                logger.error(f"publicar_parquet_silver: fallo al restaurar {respaldo}: {restauracion}")
        logger.error(f"publicar_parquet_silver: fallo destino={destino}: {error}")
        raise
    logger.info(f"publicar_parquet_silver: ok destino={destino}")
