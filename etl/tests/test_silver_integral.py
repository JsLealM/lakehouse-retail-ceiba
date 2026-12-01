"""Escenario local full + lote 1 + lote 2 con archivos Parquet sintéticos."""
import json
import sys
import tempfile
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))
from job_transform_silver import transformar_tablas
from silver_transformaciones import escribir_parquet_silver, reconciliar_lotes_bronze


class Logger:
    def info(self, mensaje):
        pass

    def error(self, mensaje):
        pass


def main():
    spark = SparkSession.builder.master("local[2]").appName("silver_integral").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    reglas = json.loads((Path(__file__).resolve().parents[1] / "config/reglas_silver.json").read_text(encoding="utf-8"))
    try:
        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            fuentes = []

            def guardar(tabla, fuente, lote, df):
                df = df.withColumn("_lote", F.lit(lote)).withColumn("_fecha_ingesta", F.to_timestamp(F.lit("2026-11-30 12:00:00")))
                df.write.parquet(str(raiz / f"bronze/{tabla}/fuente={fuente}/lote={lote}"))
                fuentes.append({"tabla": tabla, "fuente": fuente, "lote": lote})

            guardar("divipola_geografia", "divipola_geografia", "catalogos",
                    spark.createDataFrame([("5", "5001", "Medellín")], "codigo_departamento string, codigo_municipio string, nombre_municipio string"))
            guardar("festivos_colombia", "festivos_colombia", "catalogos",
                    spark.createDataFrame([("2025-06-30", "Sagrado Corazón de Jesús", "Trasladable"),
                                           ("2025-06-30", "San Pedro y San Pablo", "Trasladable")],
                                          "fecha string, nombre_del_festivo string, tipo string"))
            guardar("metas_venta", "metas_venta", "catalogos",
                    spark.createDataFrame([("BOG001", "Tienda", "1000")], "codigo_tienda string, tienda string, ene_25 string"))
            esquema_factura = "cod_tienda string, prefijo string, numero long, fecha_hora string, updated_at string, estado string, cliente_tipo_doc string, cliente_num_doc string, total string"
            guardar("factura", "neon_factura", "full", spark.createDataFrame([
                ("BOG001", "FV", 1, "2026-06-01T12:00:00Z", "2026-06-01T12:00:00Z", "E", "CC", "123", "10.00")], esquema_factura))
            guardar("factura", "facturas", "lote_01", spark.createDataFrame([
                ("BOG001", "FV", 1, "2026-06-01T07:00:00-05:00", "2026-07-01T12:00:00Z", "A", "CC", "123", "10.00")], esquema_factura))
            ventas = spark.read.json(spark.sparkContext.parallelize(['{"codTienda":"BOG001","prefijo":"FV","numero":2,"fechaHora":"2026-08-01T12:00:00Z","updatedAt":"2026-08-01T12:00:00Z","estado":"E","clienteTipoDoc":"CC","clienteNumDoc":"123","total":20,"detalle":[{"linea":1,"sku":"A","cantidad":1,"precioUnitario":20,"totalLinea":20}],"pagos":[{"secuencia":1,"codMedioPago":"EFE","valor":20}]}']))
            guardar("factura", "ventas", "lote_02", ventas)
            guardar("cliente", "neon_cliente", "full", spark.createDataFrame([
                ("CC", "123", "Nombre", "correo@ejemplo.com", "5001", "2026-06-01T12:00:00Z")],
                "tipo_documento string, numero_documento string, nombres string, email string, cod_municipio_dane string, updated_at string"))
            tablas = transformar_tablas(spark, str(raiz), "lote_02", fuentes, reglas, Logger())
            facturas = {r.numero: r for r in tablas["factura"].collect()}
            assert len(facturas) == 2 and facturas[1].estado == "A"
            assert facturas[1].cliente_hash == facturas[2].cliente_hash
            assert tablas["detalle_factura"].count() == 1 and tablas["pago_factura"].count() == 1
            clientes = tablas["cliente"]
            assert clientes.count() == 1 and clientes.first().cod_municipio_dane == "05001"
            assert not {"nombres", "email", "numero_documento"}.intersection(clientes.columns)
            assert {"festivos_colombia", "divipola_geografia", "metas_venta"}.issubset(tablas)
            festivos = tablas["festivos_colombia"].collect()
            assert len(festivos) == 2 and len({r.nombre_del_festivo for r in festivos}) == 2
            assert all(r.anio == 2026 and r.mes == 11 for r in festivos)
            esquema_linea = "cod_tienda string, prefijo string, numero long, linea int, sku string"
            lineas_anteriores = spark.createDataFrame([("BOG001", "FV", 3, 1, "A"), ("BOG001", "FV", 3, 2, "B")], esquema_linea)
            lineas_nuevas = spark.createDataFrame([("BOG001", "FV", 3, 1, "C")], esquema_linea)
            lineas = reconciliar_lotes_bronze([("lote_01", lineas_anteriores), ("lote_02", lineas_nuevas)], "detalle_factura", reglas, Logger())
            assert {r.linea: r.sku for r in lineas.collect()} == {1: "C", 2: "B"}
            salida = str(raiz / "silver/factura")
            for _ in (1, 2):  # reejecutar no duplica: el overwrite reemplaza la tabla
                escribir_parquet_silver(tablas["factura"], salida, "factura", Logger())
                resultado = spark.read.parquet(salida)
                assert resultado.count() == 2 and resultado.select("cod_tienda", "prefijo", "numero").distinct().count() == 2
            solo_catalogos = transformar_tablas(spark, str(raiz), "catalogos", fuentes, reglas, Logger())
            assert set(solo_catalogos) == {"festivos_colombia", "divipola_geografia", "metas_venta"}
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
