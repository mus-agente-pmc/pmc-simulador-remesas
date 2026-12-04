#!/usr/bin/env python3
"""
Modo prueba SIN Telegram: simula casos por terminal.

Uso:
    python3 simulador_cli.py
        Ejecuta los 3 casos de verificación por defecto.

    python3 simulador_cli.py <ruta_id> <importe> <envia|recibe>
        Ejecuta un caso suelto. Las rutas están en datos_rutas.json.

Ejemplos:
    python3 simulador_cli.py tp_intermediario_pmc 300 recibe
    python3 simulador_cli.py br_cu_pix_pmc 540 envia
"""
import sys

from calculos import cargar_datos, formatear_resultado, simular

CASOS_POR_DEFECTO = [
    # (ruta_id, importe, modo, título)
    ("tp_intermediario_pmc", 300, "recibe",
     "CASO (a) Europa -> Cuba, intermediario PMC TropiPay, que reciban 300 € en MLC"),
    ("cu_br_wu_p2p", 300, "recibe",
     "CASO (b) Cuba -> EE.UU. -> Brasil por WU a Pix, que llegue el equivalente a 300 USD"),
    ("br_cu_pix_pmc", 540, "envia",
     "CASO (c) Brasil -> Cuba por PIX PMC, se envían 540 BRL a 170 CUP/BRL"),
]


def main(argv: list[str]) -> int:
    datos = cargar_datos()
    if len(argv) == 4:
        ruta_id, importe, modo = argv[1], float(argv[2].replace(",", ".")), argv[3]
        try:
            res = simular(datos, ruta_id, importe, modo)
        except (ValueError, KeyError) as exc:
            print(f"No se pudo simular: {exc}")
            return 1
        print(formatear_resultado(res, datos["rutas"][ruta_id]))
        return 0
    if len(argv) != 1:
        print(__doc__)
        return 2

    for ruta_id, importe, modo, titulo in CASOS_POR_DEFECTO:
        print("=" * 78)
        print(titulo)
        print("=" * 78)
        res = simular(datos, ruta_id, importe, modo)
        print(formatear_resultado(res, datos["rutas"][ruta_id]))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
