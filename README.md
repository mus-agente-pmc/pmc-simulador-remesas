# PMC Simulador de Remesas — bot de Telegram

Bot que simula transacciones internacionales a todas las escalas que maneja
PMC Services: rutas lineales a Cuba, rutas inversas desde Cuba con salto en
EE.UU., y referencias EE.UU./Europa -> Mundo. Para cada simulación da el
desglose completo: importe enviado, fee de la plataforma, costo de
intermediarios, comisión PMC, total a pagar, neto recibido, costo efectivo %
y los pasos de la transacción.

**El bot NO mueve dinero.** Solo simula con las tarifas guardadas en
`datos_rutas.json`.

## Archivos

| Archivo | Qué es |
|---|---|
| `bot.py` | El bot de Telegram (python-telegram-bot v21+, polling, sin webhook) |
| `calculos.py` | Motor de cálculo puro, sin dependencia de Telegram |
| `datos_rutas.json` | **Única fuente de tarifas.** Grupos, rutas, fees, comisiones, pasos, fuentes y fechas |
| `simulador_cli.py` | Modo prueba por terminal, sin Telegram ni token |
| `requirements.txt` | Dependencias (`python-telegram-bot>=21,<23`) |
| `pmc-simulador-bot.service` | Unidad systemd de ejemplo para dejarlo corriendo en la VM |
| `.env.example` | Plantilla de la variable de entorno del token (sin token real) |

## 1. Crear el bot en BotFather

1. En Telegram, abre **@BotFather** y envía `/newbot`.
2. Nombre visible sugerido: `PMC Simulador de Remesas`.
3. Usuario (debe terminar en `bot`): el que esté libre, p. ej. `PMCSimuladorRemesasBot`.
4. BotFather devuelve un **token** con forma `123456789:AA...`. Ese token es
   una llave: no lo pegues en chats, archivos del repo ni en Drive.
5. Opcional, en el mismo BotFather:
   - `/setdescription` — qué hace el bot.
   - `/setcommands` — pega esto:
     ```
     start - Empezar y ver las rutas
     simular - Simular un envío
     tasas - Tasas PMC de Drive
     ayuda - Ayuda
     cancelar - Cancelar la simulación en curso
     ```

## 2. Poner el token y arrancar

El código lee el token **solo** de la variable de entorno
`TELEGRAM_BOT_TOKEN`. Sin esa variable, `bot.py` se niega a arrancar y te
dice cómo hacerlo.

```bash
cd pmc-simulador-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

export TELEGRAM_BOT_TOKEN="123456789:AA..."   # el token de BotFather
.venv/bin/python bot.py
```

Abre el bot en Telegram, pulsa **Start** y simula.

### Dejarlo corriendo en la VM (systemd, opcional)

```bash
# 1. Guarda el token fuera del repo:
mkdir -p ~/.config
printf 'TELEGRAM_BOT_TOKEN=123456789:AA...\n' > ~/.config/pmc-simulador-bot.env
chmod 600 ~/.config/pmc-simulador-bot.env

# 2. Ajusta las rutas de pmc-simulador-bot.service a tu VM y actívalo:
sudo cp pmc-simulador-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pmc-simulador-bot
sudo systemctl status pmc-simulador-bot
```

## 3. Probar sin Telegram (CLI)

```bash
python3 simulador_cli.py
```

Ejecuta y muestra los 3 casos de verificación:

- **(a)** Europa -> Cuba, intermediario PMC TropiPay, que reciban 300 €:
  fee TropiPay 15,40 € + comisión PMC 15 € = **total 330,40 €**, recibe 300 €.
- **(b)** Cuba -> EE.UU. -> Brasil por WU a Pix, equivalente a 300 USD:
  fee WU lista 0,99 USD + tramo cripto P2P 4,81 USD + comisión PMC 15 USD =
  **total a entregar en Cuba 320,80 USD**, recibe **1.709,97 BRL**.
- **(c)** Brasil -> Cuba por PIX PMC enviando 540 BRL a 170 CUP/BRL:
  **recibe 91.800 CUP**, costo explícito 0 %.

Caso suelto:

```bash
python3 simulador_cli.py tp_directo_mlc 100 recibe
python3 simulador_cli.py zelle_pmc 103 envia
```

## 4. Cómo funciona el cálculo

Cada ruta trabaja con un **principal** (lo que entra a la operación) y capas
encima: fee de plataforma + comisión PMC + intermediarios. Los costos con
`gross_up` (tramo cripto, PayLink, recarga con tarjeta) se calculan para que,
tras la retención, llegue el importe completo.

- **Directo ("es lo que ENVÍO")**: el importe del usuario es el TOTAL a
  pagar; el motor despeja el principal y calcula el neto que recibe.
- **Revertido ("es lo que quiero que RECIBAN")**: el importe es el neto en
  destino y el motor calcula el total a pagar. En las rutas inversas
  Cuba -> Mundo el importe revertido se interpreta como el **equivalente en
  USD/EUR que debe llegar** (el neto sale convertido, p. ej. en BRL).

Tipos de costo soportados en `datos_rutas.json`: `fijo`, `porcentaje`,
`porcentaje_minimo`, `fijo_mas_porcentaje`, `tramos` (fee por tramo de
importe), `tabla_costo` (puntos del Excel interpolados) y `margen_fx`
(margen implícito en el cambio, p. ej. la paridad €1 = $1 de la ruta
histórica IBAN).

## 5. Actualizar tarifas

1. Edita **solo** `datos_rutas.json`: cambia el fee/comisión/tasa, y
   actualiza los campos `fuente` y `fecha` de esa ruta.
2. Verifica con `python3 simulador_cli.py <ruta_id> <importe> recibe`.
3. Reinicia el bot (`systemctl restart pmc-simulador-bot` o Ctrl+C y
   arrancar de nuevo). No hace falta tocar código.

## 6. Fuentes y diferencias con el Excel

Fuentes: `simulaciones-remesas-pmc.xlsx` y su CSV resumen (57 filas),
`tarifas-remesas-europa-cuba-mundo.csv`, las tasas PMC de Drive
(`02 PMC Services`: `remesas-opciones-difusion.md` del 03/10/2026 y
`guia-xlm-a-usdt.pdf` v1.0 del 07/10/2026) y la verificación en simuladores
oficiales del **26-nov-2026**.

Diferencias importantes (manda el dato del simulador oficial del 26-nov-2026):

- **TropiPay a Cuba**: el Excel usaba payout fijo de 13 / 15 / 16 € para
  100 / 300 / 1.000 €. La tabla oficial de `tropipay.com/precios` es por
  tramos: hasta 100 € = **13,40 €**; 100–200 = 14,40 €; 200–300 = **15,40 €**;
  300–1.000 = **16,40 €**; 1.000–5.000 = 17,40 €. Por eso el caso (a) da
  330,40 € y no los 330,00 € del Excel. Mínimo a Cuba: **21 €**. TropiPay no
  tiene simulador público: su calculadora exige iniciar sesión. Entre
  usuarios TropiPay la transferencia es **0 €**.
- **Western Union USA -> Brasil**: el Excel modelaba fee WU de 9,99 USD y
  tasa 5,40 BRL/USD. El simulador oficial del 26-nov-2026 dio, a Pix, tasa
  **5,6999** y fee de lista **0,99 USD** (ese día había promo 100% OFF, fee
  cobrado 0 USD; el bot calcula con el fee de lista). A cuenta: 5,7926 y
  5,99 USD. En efectivo: 5,5879. USA -> España: 300 USD -> **268,77 €**
  (tasa 0,8959, fee lista 2,99 USD).
- **Western Union hacia Cuba**: a 26-nov-2026 el estimador online de WU
  **no ofrece Cuba como destino** (desde España, Alemania, Francia y EE.UU.
  solo aparece la base militar de EE.UU.). Las rutas WU a Cuba del bot
  quedan con los costos del modelo del Excel y con aviso de verificar en
  agencia/simulador el día del envío.
- **Tasas PMC de Drive** (`/tasas` en el bot): Brasil PIX 170 CUP/BRL;
  Europa IBAN €100 -> $100 cash; Zelle 103 -> 100 (3%); XLM -> USDT por
  FixedFloat 0,5% flotante / 1,0% fija. Están marcadas como **borradores de
  oct-2026 pendientes de aprobación**, tal como están en Drive.
- **México**: en Drive no hay ninguna tasa de México (buscado por nombre y
  por texto "México"/"MXN"). No se inventó ninguna ruta MXN.

## 7. Qué falta para ponerlo en vivo

Solo dos cosas:

1. Crear el bot en BotFather y poner su token en `TELEGRAM_BOT_TOKEN`.
2. Arrancar el proceso (`python bot.py` o la unidad systemd).

Nada más: sin webhook, sin servidor externo, sin base de datos.
