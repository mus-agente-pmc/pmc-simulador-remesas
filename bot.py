#!/usr/bin/env python3
"""
PMC Simulador de Remesas — bot de Telegram.

Modo polling (sin webhook). El token se lee SOLO de la variable de entorno
TELEGRAM_BOT_TOKEN: nunca va escrito en el código ni en archivos.

    export TELEGRAM_BOT_TOKEN="123456:ABC..."   # token de BotFather
    python3 bot.py

Todas las tarifas salen de datos_rutas.json y los cálculos de calculos.py.
"""
import logging
import os
import sys

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from calculos import cargar_datos, formatear_resultado, simular

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
logger = logging.getLogger("pmc-simulador")

DATOS = cargar_datos()

ELEGIR_GRUPO, ELEGIR_RUTA, ESCRIBIR_IMPORTE, ELEGIR_MODO = range(4)

TEXTO_AYUDA = (
    "🤖 *PMC Simulador de Remesas*\n\n"
    "Simula envíos internacionales con las tarifas que maneja PMC: cuánto "
    "pagas, qué se va en fees y comisiones, y cuánto recibe tu familiar.\n\n"
    "Comandos:\n"
    "/start — empezar y ver las rutas\n"
    "/simular — ir directo a simular\n"
    "/tasas — tasas PMC de Drive (Brasil, Europa, Zelle, XLM→USDT)\n"
    "/ayuda — esta ayuda\n"
    "/cancelar — salir de la simulación en curso\n\n"
    "Flujo: eliges la ruta → escribes el importe → dices si ese importe es "
    "lo que ENVÍAS o lo que quieres que RECIBAN → te doy el desglose "
    "completo con los pasos de la transacción.\n\n"
    "Las simulaciones son orientativas: verifica la tarifa el día del envío."
)


def teclado_grupos() -> InlineKeyboardMarkup:
    botones = [
        [InlineKeyboardButton(g["nombre"], callback_data=f"grupo:{g['id']}")]
        for g in DATOS["grupos"]
    ]
    botones.append([InlineKeyboardButton("💱 Ver tasas PMC (/tasas)", callback_data="tasas")])
    return InlineKeyboardMarkup(botones)


def teclado_rutas(grupo_id: str) -> InlineKeyboardMarkup:
    grupo = next(g for g in DATOS["grupos"] if g["id"] == grupo_id)
    botones = [
        [InlineKeyboardButton(DATOS["rutas"][rid]["nombre"], callback_data=f"ruta:{rid}")]
        for rid in grupo["rutas"]
    ]
    botones.append([InlineKeyboardButton("⬅️ Volver a los grupos", callback_data="volver")])
    return InlineKeyboardMarkup(botones)


def texto_tasas() -> str:
    bloque = DATOS["tasas_pmc_drive"]
    lineas = ["💱 *TASAS PMC (de Drive)*", ""]
    for tasa in bloque["tasas"]:
        lineas.append(f"*{tasa['nombre']}*")
        lineas.append(tasa["detalle"])
        lineas.append("")
    lineas.append(f"⚠️ Estado: {bloque['estado']}")
    lineas.append(f"Fuente: {bloque['fuente']}.")
    return "\n".join(lineas)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    texto = (
        "👋 Soy el *PMC Simulador de Remesas*.\n\n"
        "Dime por qué ruta quieres enviar y te calculo el desglose completo: "
        "fee de la plataforma, intermediarios, comisión PMC, total a pagar y "
        "neto que recibe tu familiar.\n\nElige un grupo de rutas:"
    )
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(
            texto, reply_markup=teclado_grupos(), parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            texto, reply_markup=teclado_grupos(), parse_mode="Markdown"
        )
    return ELEGIR_GRUPO


async def elegir_grupo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    if query.data == "tasas":
        await query.edit_message_text(
            texto_tasas(), reply_markup=teclado_grupos(), parse_mode="Markdown"
        )
        return ELEGIR_GRUPO
    grupo_id = query.data.split(":", 1)[1]
    context.user_data["grupo_id"] = grupo_id
    grupo = next(g for g in DATOS["grupos"] if g["id"] == grupo_id)
    await query.edit_message_text(
        f"*{grupo['nombre']}*\n\nElige la ruta exacta:",
        reply_markup=teclado_rutas(grupo_id),
        parse_mode="Markdown",
    )
    return ELEGIR_RUTA


async def volver(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    return await start(update, context)


async def elegir_ruta(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    ruta_id = query.data.split(":", 1)[1]
    context.user_data["ruta_id"] = ruta_id
    ruta = DATOS["rutas"][ruta_id]
    avisos = "".join(f"\n⚠️ {a}" for a in ruta.get("avisos", []))
    await query.edit_message_text(
        f"*{ruta['nombre']}*\n\n"
        f"Escríbeme el importe (solo el número, ej.: 300). "
        f"En el siguiente paso me dices si es lo que envías o lo que quieres "
        f"que reciban.{avisos}",
        parse_mode="Markdown",
    )
    return ESCRIBIR_IMPORTE


async def escribir_importe(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    bruto = (update.message.text or "").strip().replace(" ", "")
    # Acepta "300", "300,50" (decimal con coma) y "300.50" (decimal con punto);
    # con ambos separadores, el punto se trata como separador de miles.
    if "." in bruto and "," in bruto:
        bruto = bruto.replace(".", "").replace(",", ".")
    elif "," in bruto:
        bruto = bruto.replace(",", ".")
    try:
        importe = float(bruto)
    except ValueError:
        await update.message.reply_text(
            "Eso no parece un número. Escríbeme solo el importe, ej.: 300"
        )
        return ESCRIBIR_IMPORTE
    if importe <= 0:
        await update.message.reply_text("El importe tiene que ser mayor que cero.")
        return ESCRIBIR_IMPORTE
    context.user_data["importe"] = importe
    ruta = DATOS["rutas"][context.user_data["ruta_id"]]
    if ruta.get("recibe_en_origen_equivalente"):
        pregunta_recibe = (
            f"quiero que a destino llegue el equivalente a {importe:,.2f} "
            f"{ruta['moneda_origen']} (y que me calculen los {ruta['moneda_destino']})"
        )
    else:
        pregunta_recibe = (
            f"quiero que reciban {importe:,.2f} {ruta['moneda_destino']}"
        )
    teclado = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(
                f"📤 Ese importe es lo que ENVÍO ({ruta['moneda_origen']})",
                callback_data="modo:envia",
            )],
            [InlineKeyboardButton(
                f"📥 {pregunta_recibe}", callback_data="modo:recibe"
            )],
        ]
    )
    await update.message.reply_text("¿Cómo interpreto ese importe?", reply_markup=teclado)
    return ELEGIR_MODO


async def elegir_modo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    modo = query.data.split(":", 1)[1]
    ruta_id = context.user_data["ruta_id"]
    importe = context.user_data["importe"]
    ruta = DATOS["rutas"][ruta_id]
    try:
        res = simular(DATOS, ruta_id, importe, modo)
    except ValueError as exc:
        await query.edit_message_text(
            f"No se pudo simular: {exc}\n\nUsa /start para intentarlo de nuevo."
        )
        return ConversationHandler.END
    await query.edit_message_text(formatear_resultado(res, ruta))
    await query.message.reply_text(
        "¿Otra simulación?", reply_markup=teclado_grupos()
    )
    return ELEGIR_GRUPO


async def tasas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(texto_tasas(), parse_mode="Markdown")


async def ayuda(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(TEXTO_AYUDA, parse_mode="Markdown")


async def cancelar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if update.message:
        await update.message.reply_text("Simulación cancelada. Usa /start para empezar de nuevo.")
    return ConversationHandler.END


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print(
            "Falta la variable de entorno TELEGRAM_BOT_TOKEN.\n"
            "Crea el bot con @BotFather (/newbot), copia el token y arranca así:\n"
            '  export TELEGRAM_BOT_TOKEN="123456:ABC..."\n'
            "  python3 bot.py\n"
            "Para probar los cálculos sin Telegram: python3 simulador_cli.py",
            file=sys.stderr,
        )
        return 1

    app = Application.builder().token(token).build()

    conversacion = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CommandHandler("simular", start),
            CallbackQueryHandler(start, pattern="^volver$"),
        ],
        states={
            ELEGIR_GRUPO: [
                CallbackQueryHandler(elegir_grupo, pattern="^(grupo:|tasas)"),
            ],
            ELEGIR_RUTA: [
                CallbackQueryHandler(elegir_ruta, pattern="^ruta:"),
                CallbackQueryHandler(volver, pattern="^volver$"),
            ],
            ESCRIBIR_IMPORTE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, escribir_importe)
            ],
            ELEGIR_MODO: [
                CallbackQueryHandler(elegir_modo, pattern="^modo:"),
            ],
        },
        fallbacks=[CommandHandler("cancelar", cancelar)],
        allow_reentry=True,
    )
    app.add_handler(conversacion)
    app.add_handler(CommandHandler("tasas", tasas))
    app.add_handler(CommandHandler("ayuda", ayuda))
    app.add_handler(CommandHandler("help", ayuda))

    logger.info("PMC Simulador de Remesas arrancado (polling). Ctrl+C para parar.")
    app.run_polling()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
