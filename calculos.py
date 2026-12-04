"""
Motor de cálculo del PMC Simulador de Remesas.

No depende de Telegram: lo usan bot.py y simulador_cli.py.
Todos los números vienen de datos_rutas.json (nada quemado en el código).

Modelo
------
Cada ruta trabaja con un "principal": el importe en moneda de origen que
efectivamente entra a la conversión/envío. El resto son capas encima:

    subtotal   = principal + fee_plataforma + comision_pmc
    intermediario (si es gross_up, p. ej. tramo cripto):
                 = subtotal * p / (1 - p)   -> lo que hay que añadir para
                   que tras descontar el p% llegue el subtotal completo
    fondeo (si es gross_up, p. ej. PayLink/tarjeta):
                 el total se resuelve para que, tras la retención, quede
                 el subtotal
    TOTAL a pagar = subtotal + intermediario + costo_fondeo
    Neto recibido = principal * tasa_destino_por_origen

Modos:
- "envia"   (directo):   el usuario da el TOTAL a pagar; se despeja el
                         principal por bisección.
- "recibe"  (revertido): el usuario da el NETO que debe llegar. Si la ruta
                         tiene "recibe_en_origen_equivalente": true, el
                         importe se interpreta como principal (p. ej.
                         equivalente a 300 USD que deben llegar a Brasil)
                         y el neto sale en la moneda de destino.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

AQUI = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_DATOS = os.path.join(AQUI, "datos_rutas.json")


def cargar_datos(ruta_archivo: str = ARCHIVO_DATOS) -> dict:
    with open(ruta_archivo, encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# Especificaciones de costo (fee plataforma / intermediario / comisión PMC)
# ---------------------------------------------------------------------------

def _interpolar_tabla(puntos: list[dict], base: float) -> float:
    """Interpolación lineal sobre puntos {base, valor}; (0,0) implícito."""
    pts = sorted([(0.0, 0.0)] + [(float(p["base"]), float(p["valor"])) for p in puntos])
    if base <= 0:
        return 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if base <= x1:
            if x1 == x0:
                return y1
            return y0 + (y1 - y0) * (base - x0) / (x1 - x0)
    # Extrapola con la pendiente del último tramo
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    pendiente = (y1 - y0) / (x1 - x0) if x1 != x0 else 0.0
    return y1 + pendiente * (base - x1)


def calcular_costo(spec: dict | None, principal: float) -> float:
    """Evalúa una especificación de costo sobre el principal."""
    if not spec:
        return 0.0
    tipo = spec.get("tipo", "cero")
    if tipo == "cero":
        return 0.0
    if tipo == "fijo":
        return float(spec["valor"])
    if tipo == "porcentaje":
        return principal * float(spec["valor"])
    if tipo == "porcentaje_minimo":
        return max(float(spec.get("minimo", 0.0)), principal * float(spec["valor"]))
    if tipo == "fijo_mas_porcentaje":
        return float(spec.get("fijo", 0.0)) + principal * float(spec.get("porcentaje", 0.0))
    if tipo == "tramos":
        for tramo in spec["tramos"]:
            hasta = tramo.get("hasta")
            if hasta is None or principal <= float(hasta):
                return float(tramo["valor"])
        return float(spec["tramos"][-1]["valor"])
    if tipo == "tabla_costo":
        return _interpolar_tabla(spec["puntos"], principal)
    if tipo == "margen_fx":
        # No es un costo que se sume: es margen implícito en el cambio.
        return 0.0
    raise ValueError(f"Tipo de costo no soportado: {tipo}")


# ---------------------------------------------------------------------------
# Simulación
# ---------------------------------------------------------------------------

@dataclass
class Resultado:
    ruta_id: str
    nombre_ruta: str
    modo: str                      # "envia" | "recibe"
    importe_usuario: float
    moneda_origen: str
    moneda_destino: str
    principal: float               # lo que entra a conversión, moneda origen
    fee_plataforma: float          # moneda origen
    costo_intermediario: float     # moneda origen
    costo_fondeo: float            # moneda origen
    comision_pmc: float            # moneda origen (0 si es margen_fx)
    margen_pmc_destino: float      # solo rutas margen_fx, moneda destino
    total_pagar: float             # moneda origen
    neto_recibido: float           # moneda destino
    costo_efectivo_pct: float      # (total - principal) / principal * 100
    pasos: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    fuente: str = ""
    fecha: str = ""


def _total_para_principal(ruta: dict, principal: float):
    """Devuelve (total, fee, intermediario, fondeo, comision) de un principal."""
    fee = calcular_costo(ruta.get("fee_plataforma"), principal)
    comision = calcular_costo(ruta.get("comision_pmc"), principal)

    inter_spec = ruta.get("costo_intermediario")
    if inter_spec and inter_spec.get("gross_up") and inter_spec.get("tipo") == "porcentaje":
        p = float(inter_spec["valor"])
        subtotal_previo = principal + fee + comision
        intermediario = subtotal_previo * p / (1 - p) if p < 1 else 0.0
    else:
        intermediario = calcular_costo(inter_spec, principal)

    subtotal = principal + fee + comision + intermediario

    fondeo_spec = ruta.get("costo_fondeo")
    if fondeo_spec and fondeo_spec.get("gross_up"):
        tipo = fondeo_spec.get("tipo")
        if tipo == "porcentaje":
            p = float(fondeo_spec["valor"])
            total = subtotal / (1 - p) if p < 1 else subtotal
            fondeo = total - subtotal
        elif tipo == "fijo_mas_porcentaje":
            p = float(fondeo_spec.get("porcentaje", 0.0))
            fijo = float(fondeo_spec.get("fijo", 0.0))
            total = (subtotal + fijo) / (1 - p) if p < 1 else subtotal
            fondeo = total - subtotal
        else:
            fondeo = calcular_costo(fondeo_spec, principal)
            total = subtotal + fondeo
    else:
        fondeo = calcular_costo(ruta.get("costo_fondeo"), principal)
        total = subtotal + fondeo

    return total, fee, intermediario, fondeo, comision


def simular(datos: dict, ruta_id: str, importe: float, modo: str) -> Resultado:
    """Simula una ruta. modo: 'envia' (importe = total a pagar) o
    'recibe' (importe = neto que debe llegar)."""
    if modo not in ("envia", "recibe"):
        raise ValueError("modo debe ser 'envia' o 'recibe'")
    if importe <= 0:
        raise ValueError("El importe debe ser mayor que cero.")

    ruta = datos["rutas"][ruta_id]
    tasa = float(ruta.get("tasa_destino_por_origen", 1.0))
    moneda_origen = ruta["moneda_origen"]
    moneda_destino = ruta["moneda_destino"]

    minimo = ruta.get("importe_minimo_origen")
    if modo == "recibe" and not ruta.get("recibe_en_origen_equivalente"):
        principal = importe / tasa
    elif modo == "recibe":
        principal = float(importe)
    else:
        # Directo: despejar el principal tal que total(principal) = importe
        lo, hi = 0.0, float(importe)
        for _ in range(100):
            mid = (lo + hi) / 2
            total_mid, *_ = _total_para_principal(ruta, mid)
            if total_mid < importe:
                lo = mid
            else:
                hi = mid
        principal = (lo + hi) / 2

    total, fee, intermediario, fondeo, comision = _total_para_principal(ruta, principal)

    if minimo and principal < float(minimo):
        raise ValueError(
            f"Esta ruta tiene un importe mínimo de operación de "
            f"{float(minimo):,.2f} {moneda_origen} y tu importe queda en "
            f"{principal:,.2f} {moneda_origen}."
        )

    neto = principal * tasa

    margen_destino = 0.0
    comision_spec = ruta.get("comision_pmc") or {}
    if comision_spec.get("tipo") == "margen_fx":
        # €X cobrados a paridad 1:1 contra un mercado de 1,08:
        # margen = principal * (tasa_mercado - tasa_entrega), en moneda destino
        margen_destino = principal * (
            float(comision_spec["tasa_mercado"]) - float(comision_spec["tasa_entrega"])
        )

    costo_pct = ((total - principal) / principal * 100) if principal > 0 else 0.0

    return Resultado(
        ruta_id=ruta_id,
        nombre_ruta=ruta["nombre"],
        modo=modo,
        importe_usuario=float(importe),
        moneda_origen=moneda_origen,
        moneda_destino=moneda_destino,
        principal=round(principal, 2),
        fee_plataforma=round(fee, 2),
        costo_intermediario=round(intermediario, 2),
        costo_fondeo=round(fondeo, 2),
        comision_pmc=round(comision, 2),
        margen_pmc_destino=round(margen_destino, 2),
        total_pagar=round(total, 2),
        neto_recibido=round(neto, 2),
        costo_efectivo_pct=round(costo_pct, 2),
        pasos=ruta.get("pasos", []),
        avisos=ruta.get("avisos", []),
        fuente=ruta.get("fuente", ""),
        fecha=ruta.get("fecha", ""),
    )


# ---------------------------------------------------------------------------
# Formato de texto (lo comparten el bot y el CLI)
# ---------------------------------------------------------------------------

def fmt(numero: float, moneda: str = "") -> str:
    texto = f"{numero:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{texto} {moneda}".strip()


def formatear_resultado(res: Resultado, datos_ruta: dict) -> str:
    mo, md = res.moneda_origen, res.moneda_destino
    lineas = [f"🧮 SIMULACIÓN — {res.nombre_ruta}", ""]
    if res.modo == "recibe":
        if datos_ruta.get("recibe_en_origen_equivalente"):
            lineas.append(
                f"Quieres que lleguen el equivalente a: {fmt(res.importe_usuario, mo)}"
            )
        else:
            lineas.append(f"Quieres que reciban: {fmt(res.importe_usuario, md)}")
    else:
        lineas.append(f"Envías en total: {fmt(res.importe_usuario, mo)}")
    lineas += [
        "",
        f"• Importe que entra a la operación: {fmt(res.principal, mo)}",
        f"• Fee de la plataforma: {fmt(res.fee_plataforma, mo)}",
    ]
    if res.costo_intermediario:
        nombre_inter = (datos_ruta.get("costo_intermediario") or {}).get(
            "nombre", "Costo de intermediarios"
        )
        lineas.append(f"• {nombre_inter}: {fmt(res.costo_intermediario, mo)}")
    if res.costo_fondeo:
        nombre_fondeo = (datos_ruta.get("costo_fondeo") or {}).get(
            "nombre", "Costo de fondeo"
        )
        lineas.append(f"• {nombre_fondeo}: {fmt(res.costo_fondeo, mo)}")
    if res.comision_pmc:
        lineas.append(f"• Comisión PMC: {fmt(res.comision_pmc, mo)}")
    if res.margen_pmc_destino:
        lineas.append(
            f"• Margen PMC implícito en el cambio: {fmt(res.margen_pmc_destino, md)}"
            " (no es un fee extra: ya va dentro de la paridad)"
        )
    lineas += [
        f"💰 TOTAL A PAGAR: {fmt(res.total_pagar, mo)}",
        f"✅ NETO QUE RECIBE: {fmt(res.neto_recibido, md)}",
        f"📉 Costo efectivo sobre el importe: {res.costo_efectivo_pct:.2f}%",
    ]
    if res.pasos:
        lineas += ["", "Pasos de la transacción:"]
        for i, paso in enumerate(res.pasos, 1):
            lineas.append(f"{i}. {paso}")
    for aviso in res.avisos:
        lineas += ["", f"⚠️ {aviso}"]
    if res.fuente:
        lineas += ["", f"Fuente: {res.fuente} (dato de {res.fecha})."]
    lineas.append("Simulación sin compromiso: verifica la tarifa el día del envío.")
    return "\n".join(lineas)
