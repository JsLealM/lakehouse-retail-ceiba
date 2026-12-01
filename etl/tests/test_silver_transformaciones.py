"""Pruebas locales con spark-submit; no utiliza servicios de AWS."""
import sys
import json
import tempfile
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))
from job_transform_silver import transformar_tablas, seleccionar_lotes_disponibles
from silver_transformaciones import (anonimizar_documento_cliente, deduplicar_llaves_negocio,
                                    expandir_arreglo_ventas, normalizar_nombres_columnas,
                                    validar_codigos_dane, convertir_importes_decimales,
                                    convertir_fecha_hora_bogota, normalizar_estado_factura,
                                    normalizar_fuente_bronze, extraer_componentes_ventas,
                                    reconciliar_lotes_bronze, procesar_lote_transaccional,
                                    leer_configuracion_json, preparar_particiones_silver,
                                    escribir_parquet_temporal, publicar_parquet_silver,
                                    normalizar_catalogo_bronze)


class Logger:
    def info(self, mensaje):
        pass

    def error(self, mensaje):
        pass


def main():
    spark = SparkSession.builder.master("local[2]").appName("pruebas_silver").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    logger = Logger()
    try:
        entrada = spark.createDataFrame([("CC", "123"), (None, None)], "tipoDocumento string, numeroDocumento string")
        cliente = normalizar_nombres_columnas(entrada, {}, logger)
        cliente = anonimizar_documento_cliente(cliente, "tipo_documento", "numero_documento", logger)
        assert "numero_documento" not in cliente.columns and "tipo_documento" not in cliente.columns
        assert cliente.filter(F.col("cliente_hash").isNotNull()).count() == 1
        factura = spark.createDataFrame([("CC", "123")], "cliente_tipo_doc string, cliente_num_doc string")
        factura = anonimizar_documento_cliente(factura, "cliente_tipo_doc", "cliente_num_doc", logger)
        assert factura.first().cliente_hash == cliente.filter(F.col("cliente_hash").isNotNull()).first().cliente_hash

        datos = spark.createDataFrame([("5001",), ("99999",), ("123456",), (None,)], "dane string")
        catalogo = spark.createDataFrame([("5001",), ("5001",), ("123456",)], "codigo string")
        revisado = validar_codigos_dane(datos, catalogo, "dane", "codigo", logger)
        estados = {r.estado_dane: r.dane for r in revisado.collect()}
        assert estados == {"valido": "05001", "no_encontrado": "99999", "formato_invalido": None, "ausente": None}

        versiones = spark.createDataFrame([("T", 1, "2026-01-01", "E"), ("T", 1, "2026-01-02", "A")],
                                          "tienda string, numero int, updated_at string, estado string")
        assert deduplicar_llaves_negocio(versiones, ["tienda", "numero"], ["updated_at"], logger).first().estado == "A"
        ventas = spark.createDataFrame([("T", "FV", 1, [1, 2], [1, 2, 3])],
                                       "cod_tienda string, prefijo string, numero int, detalle array<int>, pagos array<int>")
        # Los arreglos reales contienen estructuras; esta prueba comprueba que se expanden por separado.
        ventas = ventas.select("cod_tienda", "prefijo", "numero", F.transform("detalle", lambda x: F.struct(x.alias("linea"))).alias("detalle"),
                               F.transform("pagos", lambda x: F.struct(x.alias("secuencia"))).alias("pagos"))
        assert expandir_arreglo_ventas(ventas, "detalle", logger).count() == 2
        assert expandir_arreglo_ventas(ventas, "pagos", logger).count() == 3
        regional = spark.createDataFrame([("EMITIDA", "12,50", "01/09/2026 20:16:55")],
                                         "estado string, total string, fecha string")
        regional = normalizar_estado_factura(regional, logger)
        regional = convertir_importes_decimales(regional, {"total": "decimal(14,2)"}, True, logger)
        regional = convertir_fecha_hora_bogota(regional, "fecha", "dd/MM/yyyy HH:mm:ss", "local", logger)
        fila = regional.first()
        assert fila.estado == "E" and str(fila.total) == "12.50" and fila.fecha.hour == 20
        utc = spark.createDataFrame([("2026-09-02T01:16:55Z",)], "fecha string")
        utc = convertir_fecha_hora_bogota(utc, "fecha", None, "utc", logger)
        assert utc.first().fecha.hour == 20
        reglas = json.loads((Path(__file__).resolve().parents[1] / "config" / "reglas_silver.json").read_text(encoding="utf-8"))
        metas = spark.createDataFrame([("BOG001", "Tienda", "12500.50", "18000")],
                                      "codigo_tienda string, tienda string, ene_25 string, feb_25 string")
        metas = normalizar_catalogo_bronze(metas, "metas_venta", reglas, logger)
        assert str(metas.first().ene_25) == "12500.50" and "feb_25" in metas.columns
        festivos = spark.createDataFrame([("2026-01-01", "Año Nuevo", "Fijo")],
                                         "fecha string, nombre_del_festivo string, tipo string")
        festivos = normalizar_catalogo_bronze(festivos, "festivos_colombia", reglas, logger)
        assert str(festivos.first().fecha) == "2026-01-01"
        regional = spark.createDataFrame([("BOG", "FV", "12", "01/09/2026", "20:00:00", "02/09/2026 08:00:00", "ANULADA", "10,50", "CC", "123")],
                                         "TIENDA string, PREFIJO string, NRO_FACTURA string, FECHA string, HORA string, FECHA_MODIFICACION string, ESTADO string, VR_TOTAL string, TIPO_DOC_CLIENTE string, DOC_CLIENTE string")
        regional = normalizar_fuente_bronze(regional, "factura", "lote_03", reglas, logger)
        fila = regional.first()
        assert fila.numero == 12 and fila.estado == "A" and str(fila.total) == "10.50" and fila.cliente_hash
        assert "cliente_num_doc" not in regional.columns and "cliente_tipo_doc" not in regional.columns
        json_ventas = spark.read.json(spark.sparkContext.parallelize(['{"codTienda":"BOG","prefijo":"FV","numero":12,"fechaHora":"2026-09-02T01:00:00Z","updatedAt":"2026-09-02T01:00:00Z","estado":"E","clienteTipoDoc":"CC","clienteNumDoc":"123","detalle":[{"linea":1,"precioUnitario":5},{"linea":2,"precioUnitario":5}],"pagos":[{"secuencia":1,"valor":4},{"secuencia":2,"valor":6}]}']))
        partes = extraer_componentes_ventas(json_ventas, reglas, logger)
        assert partes["factura"].count() == 1 and partes["detalle_factura"].count() == 2 and partes["pago_factura"].count() == 2
        assert "precio_unitario" in partes["detalle_factura"].columns
        anterior = spark.createDataFrame([("BOG", "FV", 12, "2026-09-03 08:00:00", "A")],
                                         "cod_tienda string, prefijo string, numero long, updated_at string, estado string")
        reciente = spark.createDataFrame([("BOG", "FV", 12, "2026-09-02 08:00:00", "E")],
                                        "cod_tienda string, prefijo string, numero long, updated_at string, estado string")
        reconciliado = reconciliar_lotes_bronze([("lote_01", anterior), ("lote_02", reciente)], "factura", reglas, logger)
        assert reconciliado.count() == 1 and reconciliado.first().estado == "A"
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta)
            config = ruta / "config.json"
            config.write_text(json.dumps(reglas), encoding="utf-8")
            assert leer_configuracion_json(spark, str(config), logger)["llaves"]["factura"] == reglas["llaves"]["factura"]
            json_ventas.write.parquet(str(ruta / "bronze/factura/fuente=ventas/lote=lote_02"))
            fuentes = [{"lote": "lote_02", "tabla": "factura", "fuente": "ventas"}]
            resultado = procesar_lote_transaccional(spark, str(ruta), "lote_02", fuentes, reglas, None, logger)
            assert resultado["factura"].count() == 1
            assert resultado["detalle_factura"].count() == 2 and resultado["pago_factura"].count() == 2
            particionado = preparar_particiones_silver(resultado["factura"], "factura", reglas, logger)
            destino = ruta / "temporal/factura"
            escribir_parquet_temporal(particionado, str(destino), "factura", logger)
            escrito = spark.read.parquet(str(destino))
            assert escrito.first().anio == 2026 and escrito.first().mes == 9
            try:
                escribir_parquet_temporal(particionado, str(destino), "factura", logger)
                raise AssertionError("La escritura no debe sobrescribir la ruta temporal")
            except AssertionError:
                raise
            except Exception:
                pass
            final = ruta / "silver/factura"
            final.parent.mkdir(parents=True, exist_ok=True)
            publicar_parquet_silver(spark, str(destino), str(final), str(ruta / "respaldo/factura"), logger)
            assert spark.read.parquet(str(final)).count() == 1
            segundo = ruta / "temporal/factura_2"
            escribir_parquet_temporal(particionado, str(segundo), "factura", logger)
            publicar_parquet_silver(spark, str(segundo), str(final), str(ruta / "respaldo/factura"), logger)
            assert spark.read.parquet(str(final)).count() == 1
            try:
                publicar_parquet_silver(spark, str(ruta / "temporal/inexistente"), str(final), str(ruta / "respaldo/factura"), logger)
                raise AssertionError("Debe fallar la promoción de una ruta inexistente")
            except AssertionError:
                raise
            except Exception:
                assert spark.read.parquet(str(final)).count() == 1
        geografias = spark.createDataFrame([("5001", "Medellín")], "codigo_municipio string, nombre_municipio string")
        df = spark.createDataFrame([("5001",)], "cod_municipio_dane string")
        unido = validar_codigos_dane(df, geografias, "cod_municipio_dane", "codigo_municipio", logger).first()
        assert unido.divipola_nombre_municipio == "Medellín" and unido.cod_municipio_dane == "05001"
        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            from datetime import datetime
            catalogo = spark.createDataFrame([("5", "5001", "Medellín", datetime(2026, 6, 1))], "codigo_departamento string, codigo_municipio string, nombre_municipio string, _fecha_ingesta timestamp")
            catalogo.write.parquet(str(raiz / "bronze/divipola_geografia/fuente=divipola_geografia/lote=catalogos"))
            esquema = "cod_tienda string, prefijo string, numero long, fecha_hora string, updated_at string, estado string, cliente_tipo_doc string, cliente_num_doc string, _fecha_ingesta timestamp"
            full = spark.createDataFrame([("BOG", "FV", 1, "2026-06-01T12:00:00Z", "2026-06-01T12:00:00Z", "E", "CC", "123", datetime(2026, 6, 1))], esquema)
            full.write.parquet(str(raiz / "bronze/factura/fuente=neon_factura/lote=full"))
            fuentes = [{"tabla": "divipola_geografia", "fuente": "divipola_geografia", "lote": "catalogos"},
                       {"tabla": "factura", "fuente": "neon_factura", "lote": "full"}]
            tablas = transformar_tablas(spark, str(raiz), "full", fuentes, reglas, logger)
            assert tablas["factura"].count() == 1
            assert "cliente_num_doc" not in tablas["factura"].columns
            (raiz / "bronze/factura/fuente=ventas_sep2026/lote=lote_03").mkdir(parents=True)
            fuentes.append({"tabla": "factura", "fuente": "ventas_sep2026", "lote": "lote_03"})
            assert seleccionar_lotes_disponibles(spark, str(raiz), "full", fuentes, reglas, logger) == ["full"]
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
