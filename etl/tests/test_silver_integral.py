"""Escenario local full + lote 1 + lote 2 + lote 3 (novedades e idempotencia)."""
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

            # Escenario lote_03: CSV regional (; coma decimal, dd/MM/yyyy, windows-1252) y novedades.
            div_l3 = spark.createDataFrame(
                [("5", "5001", "Medellín"), ("11", "11001", "Bogotá D.C."), ("41", "41001", "Neiva")],
                "codigo_departamento string, codigo_municipio string, nombre_municipio string",
            )
            div_l3 = div_l3.withColumn("_lote", F.lit("catalogos")).withColumn("_fecha_ingesta", F.to_timestamp(F.lit("2026-11-30 12:00:00")))
            div_l3.write.mode("overwrite").parquet(str(raiz / "bronze/divipola_geografia/fuente=divipola_geografia/lote=catalogos"))

            guardar("tienda", "neon_tienda", "full", spark.createDataFrame([
                ("NEI002", "Ceiba Súper La Floresta", "SUPER", "ZCEN", "41001", 2.937871, -75.295484, 1652.74, "A", "2009-06-20", None, "2026-06-01T12:00:00Z"),
            ], "cod_tienda string, nombre string, formato string, cod_zona string, cod_municipio_dane string, latitud double, longitud double, area_venta_m2 double, estado string, fecha_apertura string, fecha_cierre string, updated_at string"))
            guardar("horario_tienda", "neon_horario_tienda", "full", spark.createDataFrame([
                ("NEI002", 1, "2025-01-01", None, "07:00:00", "21:00:00", False),
            ], "cod_tienda string, dia_semana int, vigente_desde string, vigente_hasta string, hora_apertura string, hora_cierre string, es_24h boolean"))
            guardar("caja", "neon_caja", "full", spark.createDataFrame([
                ("NEI002", 1, "POS", True),
            ], "cod_tienda string, num_caja int, tipo string, activa boolean"))

            def guardar_csv_lote_03(tabla, fuente, nombre, contenido, encoding):
                ruta_csv = raiz / "landing_lote_03" / nombre
                ruta_csv.parent.mkdir(parents=True, exist_ok=True)
                ruta_csv.write_bytes(contenido.encode(encoding))
                df_csv = spark.read.option("header", True).option("sep", ";").option("encoding", encoding).csv(str(ruta_csv))
                guardar(tabla, fuente, "lote_03", df_csv)

            guardar_csv_lote_03(
                "factura", "ventas_sep2026", "VENTAS_SEP2026.csv",
                "TIENDA;PREFIJO;NRO_FACTURA;CUFE;FECHA;HORA;CAJA;CANAL;TIPO_DOC_CLIENTE;DOC_CLIENTE;VR_BRUTO;VR_DESCUENTO;VR_IVA;VR_TOTAL;ESTADO;FECHA_MODIFICACION\n"
                "BOG025;FV02;10;cufe10;05/09/2026;14:30:00;1;TIE;CC;123;1000,50;100,50;143,70;900,00;EMITIDA;05/09/2026 14:35:00\n"
                "BOG025;FV02;11;cufe11;06/09/2026;10:00:00;1;TIE;CC;123;500,00;0,00;79,83;500,00;ANULADA;06/09/2026 10:05:00\n",
                "utf-8",
            )
            guardar_csv_lote_03(
                "detalle_factura", "detalle_sep2026", "DETALLE_SEP2026.csv",
                "TIENDA;PREFIJO;NRO_FACTURA;LINEA;SKU;CANTIDAD;PRECIO_UNITARIO;DESCUENTO;IVA;TOTAL\n"
                "BOG025;FV02;10;1;SKU1;2,500;400,20;100,50;143,70;900,00\n",
                "utf-8",
            )
            guardar_csv_lote_03(
                "pago_factura", "pagos_sep2026", "PAGOS_SEP2026.csv",
                "TIENDA;PREFIJO;NRO_FACTURA;SECUENCIA;MEDIO_PAGO;VALOR;FRANQUICIA;CUOTAS;AUTORIZACION\n"
                "BOG025;FV02;10;1;TDB;900,00;VISA;;890003\n",
                "utf-8",
            )
            guardar_csv_lote_03(
                "cliente", "clientes_sep2026", "CLIENTES_SEP2026.csv",
                "TIPO_DOCUMENTO;NUMERO_DOCUMENTO;NOMBRES;APELLIDOS;RAZON_SOCIAL;EMAIL;CELULAR;FECHA_NACIMIENTO;GENERO;COD_MUNICIPIO_DANE;AUTORIZA_DATOS;FECHA_REGISTRO;UPDATED_AT\n"
                "CC;999;Yuliana;Suárez Díaz;;a@b.co;300;1990-05-01;F;11001;True;2026-09-01 10:00:00-05;2026-09-07 03:54:34-05\n",
                "cp1252",
            )
            guardar_csv_lote_03(
                "tienda", "novedades_tiendas_sep2026", "NOVEDADES_TIENDAS_SEP2026.csv",
                "COD_TIENDA;NOMBRE;FORMATO;COD_ZONA;COD_MUNICIPIO_DANE;DIRECCION;BARRIO;LATITUD;LONGITUD;AREA_VENTA_M2;ESTADO;FECHA_APERTURA;FECHA_CIERRE;TELEFONO;UPDATED_AT\n"
                "BOG025;Ceiba Súper Marsella;SUPER;ZBOG;11001;Cra 69B;Marsella;4.631874;-74.128613;1450.0;A;2026-09-05;;;2026-09-05 06:00:00-05\n"
                "NEI002;Ceiba Súper La Floresta;SUPER;ZCEN;41001;Calle 82;La Floresta;2.937871;-75.295484;1652.74;C;2009-06-20;2026-09-12;;2026-09-12 21:30:00-05\n",
                "cp1252",
            )
            guardar_csv_lote_03(
                "horario_tienda", "novedades_horarios_sep2026", "NOVEDADES_HORARIOS_SEP2026.csv",
                "COD_TIENDA;DIA_SEMANA;VIGENTE_DESDE;HORA_APERTURA;HORA_CIERRE;ES_24H;VIGENTE_HASTA\n"
                "BOG025;1;2026-09-05;07:00:00;21:00:00;False;\n",
                "utf-8",
            )
            guardar_csv_lote_03(
                "caja", "novedades_cajas_sep2026", "NOVEDADES_CAJAS_SEP2026.csv",
                "COD_TIENDA;NUM_CAJA;TIPO;SERIAL_EQUIPO;ACTIVA\n"
                "BOG025;1;POS;SN-1;True\n",
                "utf-8",
            )

            tablas_l3 = transformar_tablas(spark, str(raiz), "lote_03", fuentes, reglas, Logger())
            fact_l3 = {r.numero: r for r in tablas_l3["factura"].collect()}
            assert len(fact_l3) == 4 and fact_l3[10].estado == "E" and fact_l3[11].estado == "A"
            assert str(fact_l3[10].total) == "900.00" and fact_l3[10].anio == 2026 and fact_l3[10].mes == 9
            tiendas_l3 = {r.cod_tienda: r for r in tablas_l3["tienda"].collect()}
            assert set(tiendas_l3) == {"BOG025", "NEI002"}
            assert tiendas_l3["BOG025"].nombre == "Ceiba Súper Marsella" and tiendas_l3["BOG025"].estado == "A"
            assert tiendas_l3["NEI002"].estado == "C" and str(tiendas_l3["NEI002"].fecha_cierre) == "2026-09-12"
            assert tablas_l3["horario_tienda"].count() == 2 and tablas_l3["caja"].count() == 2
            assert tablas_l3["cliente"].count() == 2 and not {"nombres", "apellidos", "email"}.intersection(tablas_l3["cliente"].columns)
            # Idempotencia: repetir la corrida de lote_03 mantiene exactamente los mismos conteos.
            tablas_l3_repetido = transformar_tablas(spark, str(raiz), "lote_03", fuentes, reglas, Logger())
            for nombre in ("factura", "detalle_factura", "pago_factura", "cliente", "tienda", "horario_tienda", "caja"):
                assert tablas_l3_repetido[nombre].count() == tablas_l3[nombre].count(), nombre
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
