"""Prueba la Lambda en tu PC con un evento de ejemplo, contra Neon dw real.

Uso:
    python api/probar_local.py api/eventos/resumen.json

En local no se usa Secrets Manager: el secreto se lee de un archivo JSON que está
FUERA del repo (por defecto ~/.ceiba_neon_dw.json, con los mismos campos que
ceiba/neon-dw). Se puede cambiar con la variable SECRETO_LOCAL.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import handler  # noqa: E402


def main():
    if len(sys.argv) != 2:
        sys.exit("Uso: python api/probar_local.py <evento.json>")

    ruta_secreto = Path(os.environ.get("SECRETO_LOCAL", "~/.ceiba_neon_dw.json")).expanduser()
    if not ruta_secreto.exists():
        sys.exit(f"No existe {ruta_secreto}. Créalo con los datos de ceiba/neon-dw (ver api/README.md).")

    # Se llena la caché del handler: así no llama a Secrets Manager.
    handler._secreto = json.loads(ruta_secreto.read_text())

    evento = json.loads(Path(sys.argv[1]).read_text())
    resultado = handler.handler(evento, None)
    print("statusCode:", resultado["statusCode"])
    print(json.dumps(json.loads(resultado["body"]), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
