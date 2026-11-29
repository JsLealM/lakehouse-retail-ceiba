#!/usr/bin/env bash
# Construye la capa (layer) de la Lambda ceiba-api-kpis: psycopg[binary] de api/requirements.txt,
# compilado para Linux x86_64 y Python 3.12, que es lo que usa Lambda (no lo de tu PC).
# Deja build/capa_psycopg.zip, que Terraform sube como capa. Correrlo antes del primer plan y cada vez
# que cambie api/requirements.txt. build/ no se sube a Git.
set -euo pipefail
cd "$(dirname "$0")"

rm -rf build/capa build/venv build/capa_psycopg.zip
mkdir -p build/capa
python3 -m venv build/venv   # pip aislado, sin tocar el Python del sistema
# typing_extensions va explícito: psycopg la pide solo en Python < 3.13, y pip decide eso con el Python
# de tu PC (p. ej. 3.14), no con el 3.12 de Lambda. Sin ella, "import psycopg" falla en Lambda.
build/venv/bin/pip install --quiet --disable-pip-version-check --platform manylinux2014_x86_64 --implementation cp \
  --python-version 3.12 --only-binary=:all: -t build/capa/python -r ../../../api/requirements.txt typing_extensions
# Lambda busca las librerías de una capa en python/: por eso el zip lleva esa carpeta en la raíz.
(cd build/capa && python3 -m zipfile -c ../capa_psycopg.zip python)
rm -rf build/venv build/capa
echo "Listo: $(pwd)/build/capa_psycopg.zip"
