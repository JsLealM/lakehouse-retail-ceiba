"""Sustituto vacío de awsglue para correr las pruebas fuera de Glue (CI y local).

La librería real solo existe dentro de Glue y su imagen Docker. Las pruebas no usan
GlueContext, Job ni getResolvedOptions: solo importan los scripts que los nombran.
"""
