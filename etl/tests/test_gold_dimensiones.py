"""Comprobaciones locales de las primeras dimensiones de gold."""
import sys
import tempfile
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))
from job_transform_gold import transformar_modelo_estrella, escribir_tablas_gold, validar_totales_gold, obtener_rango_anios
from gold_transformaciones import (asignar_cliente_factura, crear_dimension_cliente, crear_dimension_fecha,
                                   crear_dimension_clave, crear_dimension_hora, crear_agregados_ventas,
                                   crear_agregados_productos, crear_agregado_pagos, crear_hecho_ventas,
                                   crear_hecho_pagos, crear_hecho_metas, crear_dimension_producto,
                                   crear_dimension_tienda)


class Logger:
    def __init__(self):
        self.mensajes = []

    def info(self, mensaje):
        self.mensajes.append(mensaje)

    def error(self, mensaje):
        pass


def main():
    spark = SparkSession.builder.master("local[2]").appName("gold_dimensiones").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    try:
        festivos = spark.createDataFrame([("2025-06-30", "San Pedro y San Pablo"),
                                          ("2025-06-30", "Sagrado Corazón de Jesús")],
                                         "fecha string, nombre_del_festivo string").withColumn("fecha", F.to_date("fecha"))
        fechas = crear_dimension_fecha(spark, "2025-06-30", "2025-07-01", festivos, Logger())
        assert fechas.count() == 2
        dia = fechas.filter(F.col("fecha_sk") == 20250630).first()
        assert dia.dia_semana == 1 and dia.es_festivo and " / " in dia.nombre_festivo
        clientes = spark.createDataFrame([("abc", "F", None, None, None)],
                                         "cliente_hash string, genero string, fecha_nacimiento date, cod_municipio_dane string, divipola_nombre_municipio string")
        dim = crear_dimension_cliente(clientes, Logger())
        assert dim.count() == 2 and dim.filter(F.col("cliente_sk") == -1).count() == 1
        assert dim.filter(F.col("cliente_hash") == "abc").first().municipio == "Sin dato"
        assert crear_dimension_cliente(clientes, Logger()).filter(F.col("cliente_hash") == "abc").first().cliente_sk == dim.filter(F.col("cliente_hash") == "abc").first().cliente_sk
        assert crear_dimension_cliente(clientes.limit(0), Logger()).filter(F.col("cliente_sk") == -1).count() == 1
        try:
            crear_dimension_cliente(clientes.unionByName(clientes), Logger())
            raise AssertionError("Debe fallar una clave de cliente repetida")
        except ValueError:
            pass
        clientes_distribuidos = spark.range(5000, numPartitions=4).select(
            F.concat(F.lit("cliente-"), F.col("id")).alias("cliente_hash"),
            F.lit(None).cast("string").alias("genero"), F.lit(None).cast("date").alias("fecha_nacimiento"),
            F.lit(None).cast("string").alias("cod_municipio_dane"),
            F.lit(None).cast("string").alias("divipola_nombre_municipio"))
        dim_distribuida = crear_dimension_cliente(clientes_distribuidos, Logger())
        assert dim_distribuida.select("cliente_sk").distinct().count() == 5001
        facturas = spark.createDataFrame([("abc",), (None,)], "cliente_hash string")
        asignadas = asignar_cliente_factura(facturas, dim, Logger())
        assert asignadas.filter(F.col("cliente_hash").isNull()).first().cliente_sk == -1
        assert asignadas.filter(F.col("cliente_hash") == "abc").first().cliente_sk > 0
        try:
            asignar_cliente_factura(spark.createDataFrame([("desconocido",)], "cliente_hash string"), dim, Logger())
            raise AssertionError("Debe fallar si la referencia no existe")
        except ValueError:
            pass
        assert crear_dimension_hora(spark, Logger()).count() == 24
        tiendas = spark.createDataFrame([("BOG",), ("MED",)], "cod_tienda string")
        assert crear_dimension_clave(tiendas, "cod_tienda", "tienda_sk", Logger()).count() == 2
        producto = spark.createDataFrame([("SKU", "Producto", "C1", "M1")], "sku string, descripcion string, cod_categoria string, cod_marca string")
        categorias = spark.createDataFrame([("C1", "Categoría")], "cod_categoria string, nombre string")
        marcas = spark.createDataFrame([("M1", "Marca", True)], "cod_marca string, nombre string, es_marca_propia boolean")
        assert crear_dimension_producto(producto, categorias, marcas, Logger()).first().marca == "Marca"
        tiendas_silver = spark.createDataFrame([("BOG", "Tienda", "SUPER", "Z1", "11001", None, None, None, "A", None, None, "Bogotá", "11", "Bogotá D.C.", "Andina")],
            "cod_tienda string, nombre string, formato string, cod_zona string, cod_municipio_dane string, latitud double, longitud double, area_venta_m2 double, estado string, fecha_apertura date, fecha_cierre date, divipola_nombre_municipio string, divipola_codigo_departamento string, divipola_nombre_departamento string, divipola_region string")
        zonas = spark.createDataFrame([("Z1", "Zona")], "cod_zona string, nombre string")
        assert crear_dimension_tienda(tiendas_silver, zonas, Logger()).first().nombre_zona == "Zona"
        esquema = "cod_tienda string, prefijo string, numero int, estado string, fecha_sk int, tienda_sk int, canal_sk int, anio int, mes int, dia_semana int, hora_sk int, es_festivo boolean, cantidad int, venta_bruta int, descuento int, venta_neta int, iva int, venta_total int"
        ventas = spark.createDataFrame([
            ("BOG", "FV", 1, "E", 20250630, 1, 1, 2025, 6, 1, 8, True, 1, 100, 0, 90, 10, 100),
            ("BOG", "FV", 1, "E", 20250630, 1, 1, 2025, 6, 1, 8, True, 1, 200, 0, 180, 20, 200),
            ("BOG", "FV", 2, "A", 20250630, 1, 1, 2025, 6, 1, 8, True, 1, 500, 0, 450, 50, 500),
        ], esquema)
        diario, horario = crear_agregados_ventas(ventas, Logger())
        assert diario.first().num_facturas == 1 and diario.first().num_lineas == 2
        assert diario.first().venta_neta == 270 and horario.first().num_facturas == 1
        ventas_prod = ventas.withColumn("producto_sk", F.lit(1))
        dim_prod_agg = spark.createDataFrame([(1, "C1", "Categoría", "M1", "Marca", True)],
                                             "producto_sk int, cod_categoria string, categoria string, cod_marca string, marca string, es_marca_propia boolean")
        dim_tienda_agg = spark.createDataFrame([(1, "Z1", "Zona", "11", "Bogotá D.C.", "SUPER")],
                                               "tienda_sk int, cod_zona string, nombre_zona string, cod_departamento string, departamento string, formato string")
        cat_mes, marca_mes = crear_agregados_productos(ventas_prod, dim_prod_agg, dim_tienda_agg, Logger())
        fila_cat, fila_marca = cat_mes.first(), marca_mes.first()
        assert fila_cat.num_lineas == 2 and fila_cat.unidades == 2 and fila_cat.venta_neta == 270
        assert fila_cat.tienda_sk == 1 and fila_cat.cod_categoria == "C1"
        assert fila_marca.num_lineas == 2 and fila_marca.unidades == 2 and fila_marca.venta_neta == 270
        assert fila_marca.cod_zona == "Z1" and fila_marca.cod_departamento == "11" and fila_marca.formato == "SUPER"
        assert fila_marca.cod_marca == "M1" and fila_marca.es_marca_propia is True
        pagos = spark.createDataFrame([("E", 20250630, 1, 2, 300), ("A", 20250630, 1, 2, 500)],
                                      "estado string, fecha_sk int, tienda_sk int, medio_pago_sk int, valor int")
        assert crear_agregado_pagos(pagos, Logger()).first().valor == 300
        facturas = spark.createDataFrame([("BOG", "FV", 1, "2025-06-30 08:00:00", "TIE", None, "E")],
            "cod_tienda string, prefijo string, numero int, fecha_hora string, cod_canal string, cliente_hash string, estado string").withColumn("fecha_hora", F.to_timestamp("fecha_hora"))
        detalles = spark.createDataFrame([("BOG", "FV", 1, 1, "SKU", 1, 990, None, 158.07, 990)],
            "cod_tienda string, prefijo string, numero int, linea int, sku string, cantidad int, precio_unitario int, descuento_linea int, iva_linea double, total_linea int")
        dim_tienda = spark.createDataFrame([("BOG", 1)], "cod_tienda string, tienda_sk int")
        dim_producto = spark.createDataFrame([("SKU", 1)], "sku string, producto_sk int")
        dim_canal = spark.createDataFrame([("TIE", 1)], "cod_canal string, canal_sk int")
        hecho = crear_hecho_ventas(facturas, detalles, dim, dim_tienda, dim_producto, dim_canal, fechas, Logger())
        linea = hecho.first()
        assert linea.cliente_sk == -1 and str(linea.venta_neta) == "831.93" and linea.fecha_sk == 20250630
        pagos_fuente = spark.createDataFrame([("BOG", "FV", 1, 1, "EFE", 990)],
            "cod_tienda string, prefijo string, numero int, secuencia int, cod_medio_pago string, valor int")
        medios = spark.createDataFrame([("EFE", 1)], "cod_medio_pago string, medio_pago_sk int")
        hecho_pagos = crear_hecho_pagos(facturas, pagos_fuente, dim_tienda, medios, fechas, Logger())
        assert hecho_pagos.count() == 1 and hecho_pagos.first().medio_pago_sk == 1
        metas = spark.createDataFrame([("BOG", 100, 200)], "codigo_tienda string, ene_25 int, feb_25 int")
        metas_gold = crear_hecho_metas(metas, dim_tienda, Logger())
        assert {(r.anio, r.mes, int(r.meta_venta)) for r in metas_gold.collect()} == {(2025, 1, 100), (2025, 2, 200)}
        logger_metas = Logger()
        metas_incluyen_tienda_futura = metas.unionByName(
            spark.createDataFrame([("BOG025", 300, 400)], metas.schema))
        assert crear_hecho_metas(metas_incluyen_tienda_futura, dim_tienda, logger_metas).count() == 2
        assert any("se omiten metas" in mensaje and "BOG025" in mensaje for mensaje in logger_metas.mensajes)
        dim_con_tienda_futura = dim_tienda.unionByName(spark.createDataFrame([("BOG025", 2)], dim_tienda.schema))
        assert crear_hecho_metas(metas_incluyen_tienda_futura, dim_con_tienda_futura, Logger()).count() == 4
        try:
            metas_negativas = spark.createDataFrame([("BOG025", -1, 0)], metas.schema)
            crear_hecho_metas(metas_negativas, dim_tienda, Logger())
            raise AssertionError("Una meta negativa debe causar error incluso si la tienda no existe")
        except ValueError as error:
            assert "metas negativas" in str(error)
        horarios = spark.createDataFrame([("BOG", 1, "2025-01-01", None, False, "08:00", "18:00")],
            "cod_tienda string, dia_semana int, vigente_desde string, vigente_hasta string, es_24h boolean, hora_apertura string, hora_cierre string").withColumn("vigente_desde", F.to_date("vigente_desde"))
        datos = {"factura": facturas, "detalle_factura": detalles, "pago_factura": pagos_fuente,
                 "cliente": clientes, "tienda": tiendas_silver, "horario_tienda": horarios, "zona_comercial": zonas,
                 "producto": producto, "categoria": categorias, "marca": marcas,
                 "canal_venta": spark.createDataFrame([("TIE", "Tienda")], "cod_canal string, nombre string"),
                 "medio_pago": spark.createDataFrame([("EFE", "Efectivo")], "cod_medio_pago string, nombre string"),
                 "festivos_colombia": festivos, "metas_venta": metas}
        datos_rango = dict(datos)
        datos_rango["metas_venta"] = metas.withColumn("ene_28", F.lit(500))
        assert obtener_rango_anios(datos_rango, Logger()) == (2025, 2028)
        tablas = transformar_modelo_estrella(spark, datos, Logger())
        assert len(tablas) == 16 and tablas["agg_ventas_dia"].first().num_facturas == 1
        validar_totales_gold(datos, tablas, Logger())
        for nombre, columnas in {"fact_ventas": ["fecha_sk", "hora_sk", "tienda_sk", "cliente_sk", "producto_sk", "canal_sk"],
                                 "fact_pagos": ["fecha_sk", "tienda_sk", "medio_pago_sk"],
                                 "fact_metas": ["tienda_sk"]}.items():
            for columna in columnas:
                assert tablas[nombre].filter(F.col(columna).isNull()).count() == 0
        assert tablas["fact_metas"].count() == 2 and tablas["fact_pagos"].count() == 1
        contratos = {
            "dim_fecha": "fecha_sk fecha anio trimestre mes nombre_mes dia dia_semana nombre_dia es_fin_semana es_festivo nombre_festivo",
            "dim_hora": "hora_sk franja",
            "dim_tienda": "tienda_sk cod_tienda nombre formato cod_zona nombre_zona cod_municipio_dane municipio cod_departamento departamento region latitud longitud area_venta_m2 estado fecha_apertura fecha_cierre",
            "dim_tienda_horario": "tienda_sk dia_semana vigente_desde vigente_hasta es_24h hora_apertura hora_cierre",
            "dim_producto": "producto_sk sku nombre cod_categoria categoria cod_marca marca es_marca_propia",
            "dim_canal": "canal_sk cod_canal nombre",
            "dim_medio_pago": "medio_pago_sk cod_medio_pago nombre",
            "fact_metas": "tienda_sk anio mes meta_venta",
            "agg_ventas_dia": "fecha_sk tienda_sk canal_sk num_facturas num_lineas unidades venta_bruta descuento venta_neta iva venta_total",
            "agg_ventas_hora": "anio mes tienda_sk dia_semana hora_sk es_festivo num_facturas venta_neta",
            "agg_pagos_dia": "fecha_sk tienda_sk medio_pago_sk num_pagos valor",
            "agg_ventas_categoria_mes": "anio mes tienda_sk cod_categoria categoria num_lineas unidades venta_neta",
            "agg_ventas_marca_mes": "anio mes cod_zona nombre_zona cod_departamento departamento formato cod_marca marca es_marca_propia num_lineas unidades venta_neta",
        }
        for tabla, columnas in contratos.items():
            assert not set(columnas.split()) - set(tablas[tabla].columns), tabla
        with tempfile.TemporaryDirectory() as carpeta:
            escribir_tablas_gold(tablas, carpeta, Logger())
            assert spark.read.parquet(str(Path(carpeta) / "gold/fact_ventas")).count() == 1
            for nombre in ("fact_ventas", "fact_pagos", "fact_metas"):
                destino = Path(carpeta) / "gold" / nombre
                particiones = list(destino.glob("anio=*/mes=*"))
                assert particiones and all(len(list(particion.glob("*.parquet"))) == 1 for particion in particiones)
                assert spark.read.parquet(str(destino)).count() == tablas[nombre].count()
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
