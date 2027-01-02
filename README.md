# Bot de trading para pump.fun

Bot en Python, modular, para vigilar lanzamientos nuevos en [pump.fun](https://pump.fun) (Solana), aplicar filtros, simular o ejecutar compras pequeñas y cerrar cada posición por take-profit, stop-loss o tiempo máximo.

Incluye un **panel web local en español** para ver el bot en pantalla: estado, modo simulación, feed de decisiones, posiciones abiertas, historial y P&amp;L.

**Por defecto opera en `DRY_RUN` (simulación).** No envía transacciones reales salvo que lo desactives de forma explícita.

---

## Aviso de riesgo (léelo antes de usar nada)

Esto **no es un consejo financiero**. Los memecoins de pump.fun son extremadamente especulativos: la mayoría pierde valor muy rápido, hay rugs, liquidez mínima y bots más rápidos que este.

- Puedes perder **todo** el SOL de la wallet de trading.
- El modo simulación **no reproduce** el deslizamiento real, los fallos de transacción ni la competencia de otros bots.
- PumpPortal cobra comisión en operaciones reales (API local: 0,5 % por trade, más fees de Solana y de pump.fun).
- El autor y este software no se hacen responsables de pérdidas, claves filtradas ni wallets vaciadas.

Usa el bot solo si entiendes el riesgo y solo con dinero que puedas permitirte perder.

---

## Wallet: usa una nueva y dedicada

1. Crea una wallet **nueva** solo para este bot (Phantom, o la cuenta Solana de MetaMask).
2. **Nunca** uses tu wallet principal ni una wallet con ahorros.
3. Fondea esa wallet con una cantidad **pequeña** de SOL.
4. Exporta la clave privada de **esa** wallet dedicada y guárdala solo en `.env`.
5. No pegues la clave en el chat, en capturas ni en el repositorio.

La clave se lee **únicamente** de la variable de entorno `SOLANA_PRIVATE_KEY`. El bot no la escribe en logs ni en el panel.

---

## Qué hace

1. Escucha tokens nuevos en tiempo real con el websocket público de PumpPortal (`subscribeNewToken`, gratuito). Como alternativa puede usar `logsSubscribe` del programa de pump.fun (`6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P`).
2. Aplica filtros configurables: market cap / liquidez virtual mínima, lista de creadores bloqueados, palabras clave de nombre o símbolo, modo mayhem, compra inicial del creador.
3. Compra un importe pequeño de SOL por token, con tope de posiciones abiertas y de exposición total.
4. Vende solo por take-profit %, stop-loss % o tiempo máximo de tenencia.
5. Registra cada decisión y guarda el historial con P&amp;L en SQLite. Por defecto usa un archivo por modo (`data/trades.dry_run.sqlite` / `data/trades.live.sqlite`); si ya existe un `data/trades.sqlite` compartido, se reutiliza y cada lectura se filtra por `dry_run` para no mezclar simulación y real.

La arquitectura permite añadir más estrategias en `pumpfun_bot/strategies/` y más bots en el panel.

---

## Requisitos

- Python 3.11 o superior
- Conexión a internet para el modo en vivo
- En modo real: wallet dedicada y un RPC de Solana fiable (el público puede limitar peticiones)

---

## Instalación

```bash
cd /ruta/al/proyecto
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edita `.env` solo si vas a operar en real. En simulación puedes dejar `SOLANA_PRIVATE_KEY` vacío.

Revisa `config.yaml`. Los valores importantes:

| Clave | Significado | Valor por defecto |
| --- | --- | --- |
| `dry_run` | Simulación. Pon `false` solo para trades reales | `true` |
| `trading.buy_amount_sol` | SOL por compra | `0.01` |
| `trading.max_open_positions` | Máximo de posiciones a la vez | `3` |
| `trading.max_total_exposure_sol` | Tope de SOL comprometido | `0.03` |
| `trading.take_profit_pct` | Venta si el P&amp;L llega a este % | `25` |
| `trading.stop_loss_pct` | Venta si el P&amp;L cae este % | `15` |
| `trading.max_hold_seconds` | Venta por tiempo | `90` |
| `trading.slippage_pct` | Tolerancia máxima enviada a PumpPortal (no es coste simulado) | `15` |
| `fees.extra_slippage_pct` | Haircut extra del dry-run sobre el impacto real de la curva | `1` |
| `trading.priority_fee_sol` | Priority fee | `0.00005` |
| `trading.skip_preflight` | Si `true`, salta la simulación previa al envío (más rápido, más fallos silenciosos). Por defecto `false` en modo real | `false` |
| `trading.confirm_timeout_seconds` | Espera máxima a confirmación on-chain tras enviar | `60` |
| `trading.reconcile_wallet_on_start` | En modo real, alinear posiciones abiertas con el saldo de tokens de la wallet | `true` |
| `fees.pump_protocol_fee_bps` | Fee del protocolo pump.fun (Global ≈ 95 bps) | `95` |
| `fees.pumpportal_local_fee_bps` | Fee PumpPortal Local API (0,5 %) | `50` |
| `fees.base_network_fee_sol` | Fee base de red por tx | `0.000005` |
| `pricing.max_virtual_sol_reserves` | Rechaza cotizaciones SOL imposibles (p. ej. quote_mint no-SOL) | `150` |
| `dashboard.host` | Interfaz del panel | `127.0.0.1` |
| `dashboard.port` | Puerto del panel | `8787` |
| `dashboard.sol_price_refresh_seconds` | Cada cuánto refrescar SOL/USDT | `45` |

---

## Cómo ejecutarlo

Simulación en vivo (recomendado para empezar):

```bash
source .venv/bin/activate
python -m pumpfun_bot
```

El bot escribe logs en español en la terminal y en `logs/bot.log`.

### Ver el panel en pantalla

Con el bot en marcha, abre el navegador en:

**[http://127.0.0.1:8787](http://127.0.0.1:8787)**

El panel:

- muestra si `DRY_RUN` está activado
- muestra el precio vivo **SOL/USDT** (Binance, con respaldo CoinGecko/Jupiter; se renueva ~cada 45 s)
- lista los bots (hoy uno; el diseño admite varios)
- enseña el feed de tokens detectados y la decisión de compra u omisión
- muestra posiciones abiertas con P&amp;L actual en SOL y el equivalente en USDT
- muestra el historial cerrado y el P&amp;L total en SOL + USDT (totales = todo el historial guardado del modo actual)
- grafica el **P&amp;L acumulado** del historial completo del modo (SOL o USDT) y el **precio** de la posición seleccionada, con líneas de entrada, take-profit y stop-loss
- si el precio no se puede obtener, sigue mostrando SOL y marca USDT como no disponible
- se actualiza solo cada 1,5 segundos

El panel escucha **solo en localhost** (`127.0.0.1`) por defecto. No lo publiques en internet. Si cambias `dashboard.host` a `0.0.0.0`, cualquiera en tu red podría ver el estado del bot.

Para usar otro puerto:

```bash
python -m pumpfun_bot --dashboard-port 8790
```

Luego abre `http://127.0.0.1:8790`.

### Reproducir una muestra grabada (sin depender del directo)

```bash
python -m pumpfun_bot --replay data/sample_new_tokens.jsonl --duration 20
```

### Fuente alternativa por RPC de Solana

En `config.yaml` cambia `source.kind` a `solana_logs`, o:

```bash
python -m pumpfun_bot --source solana_logs
```

Esa vía usa un websocket RPC público y decodifica el evento `CreateEvent` del programa de pump.fun. El RPC público puede cortar la conexión; PumpPortal es la fuente por defecto.

---

## Docker (local y servidor DevNodo)

En el servidor el panel va detrás de Traefik con **basic auth**. Además puedes activar **auth básica en la app** (`DASHBOARD_USER` + `DASHBOARD_PASSWORD_HASH`, o reutilizar `TRADING_DASHBOARD_AUTH`) para que otros contenedores en `devnodo_net` no lean `trading-bot:8787` a pelo. `/api/health` queda abierto. `DRY_RUN` sigue activo por defecto en `config.yaml`.

### Generar la contraseña del panel (Traefik)

```bash
# Instala apache2-utils si hace falta: sudo apt install apache2-utils
htpasswd -nbB usuario 'tu-clave-segura'
```

Copia la salida a `.env` como `TRADING_DASHBOARD_AUTH`, escapando cada `$` como `$$`:

```bash
# Ejemplo (no uses este hash):
TRADING_DASHBOARD_AUTH=usuario:$$2y$$05$$xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TRADING_HOST=xbot.devnodo.com
DASHBOARD_HOST=0.0.0.0
```

### Ejecutar en local (sin Traefik)

```bash
cp .env.example .env
chmod 600 .env
# Edita .env si quieres; en simulación puedes dejar SOLANA_PRIVATE_KEY vacío.
docker compose -f docker-compose-local.yml up -d --build
```

Panel: [http://127.0.0.1:8787](http://127.0.0.1:8787)

Logs y parada:

```bash
docker compose -f docker-compose-local.yml logs -f trading-bot
docker compose -f docker-compose-local.yml down
```

### Desplegar en el servidor (Traefik + `devnodo_net`)

Requisitos en el host: Docker, Compose, red externa `devnodo_net` (la misma que Traefik), DNS **A** de `xbot.devnodo.com` (o el valor de `TRADING_HOST`) apuntando al servidor.

```bash
git clone https://github.com/faove/Trading-Bot.git
cd Trading-Bot
cp .env.example .env
chmod 600 .env
# Rellena TRADING_DASHBOARD_AUTH (con $$), TRADING_HOST y, si operas en real, SOLANA_PRIVATE_KEY
# + LIVE_TRADING_CONFIRM=yes. Revisa config.yaml (deja dry_run: true hasta que quieras riesgo real).
docker compose up -d --build
```

Panel: `https://xbot.devnodo.com` (pedirá usuario/clave del basic auth).

```bash
docker compose logs -f trading-bot
docker compose down
```

Volúmenes: `./data` (SQLite) y `./logs` persisten en el host; `config.yaml` se monta en el contenedor. `.env` **nunca** se mete en la imagen.

El contenedor arranca como root solo para ajustar dueño de `data/` y `logs/` (usuario `bot`, uid 10001) y luego baja privilegios. Si prefieres fijarlo a mano en el host:

```bash
sudo chown -R 10001:10001 data logs
```

---

## Pasar a operaciones reales (opcional y peligroso)

1. Deja el bot varios días en `DRY_RUN` y revisa el historial.
2. Crea la wallet dedicada y fondea poco SOL.
3. Pon la clave **solo** en `.env`:

```bash
SOLANA_PRIVATE_KEY=pega_aqui_la_clave_base58_de_la_wallet_dedicada
```

4. En `config.yaml` cambia `dry_run: true` a `dry_run: false`.
5. En `.env` añade `LIVE_TRADING_CONFIRM=yes` (obligatorio; sin esto no arranca en vivo).
6. Arranca de nuevo: `python -m pumpfun_bot`.

Si `dry_run` es `false` y falta la clave **o** `LIVE_TRADING_CONFIRM=yes`, el bot se niega a arrancar.

Las compras y ventas reales se construyen con la API local de PumpPortal (`/api/trade-local`). La transacción se firma **en tu máquina** y se envía por tu RPC. PumpPortal no recibe la clave privada.

---

## Paper screening (trending pump.fun, solo simulación)

Módulo **paper-only** (activado por defecto): descubre tokens trending de pump.fun (Jupiter), confirma con DexScreener, aplica filtros de riesgo, puntúa y simula entradas/salidas. **No firma transacciones ni usa wallet.**

No cambia el bot de lanzamientos ni el modo live. Por defecto `screening.enabled: true`, así que al ejecutar `python -m pumpfun_bot` corre como sidecar junto al launch sniper. Pon `screening.enabled: false` (o `SCREENING_ENABLED=false`) para desactivarlo.

### Cómo ejecutarlo

```bash
source .venv/bin/activate
# Bot normal: launch sniper + paper screener (activado por defecto)
python -m pumpfun_bot

# Solo paper screener (sin sniper / dashboard por defecto del modo standalone):
python -m pumpfun_bot --paper-screen --duration 90

# O el entrypoint dedicado:
python -m pumpfun_bot.screening --duration 90

# Ventana Jupiter 24h:
python -m pumpfun_bot --paper-screen --screening-window 24h
```

Variables opcionales en `.env` (nunca pongas secretos en el YAML):

| Variable | Efecto |
| --- | --- |
| `SCREENING_ENABLED` | Sobrescribe `screening.enabled` (`true` por defecto; `false` lo apaga) |
| `SCREENING_WINDOW` | `1h` / `24h` / etc. |
| `SCREENING_POSITION_SIZE_SOL` | Tamaño simulado por entrada |
| `SCREENING_PAPER_ONLY` | Forzado a `true` por el cargador de config |

### Umbrales (config.yaml → `screening`)

| Clave | Default | Significado |
| --- | --- | --- |
| `filters.min_liquidity_usd` | `30000` | Liquidez mínima USD |
| `filters.min_liquidity_mcap_pct` | `5` | Liquidez mínima como % del mcap |
| `filters.max_volume_liquidity_ratio_24h` | `30` | Rechaza volumen 24h absurdo vs liquidez |
| `filters.max_top10_holders_pct` | `30` | Concentración de holders (Jupiter audit) |
| `filters.max_dev_prior_launches` | `10` | `audit.devMints` del creador |
| `filters.min_pair_age_minutes` | `30` | Edad mínima del par DexScreener |
| `scoring.min_score_to_enter` | `45` | Score mínimo para abrir paper |
| `exits.take_profit_pct` | `50` | TP; vende `take_profit_sell_fraction` (0.5) |
| `exits.stop_loss_pct` | `25` | Stop loss |
| `exits.trailing_stop_pct` | `20` | Trailing desde el máximo |
| `sqlite_path` | `data/screening.paper.sqlite` | Historial paper + rechazos + resúmenes |

Cada token descartado se registra con motivo. Los resúmenes periódicos incluyen win rate, P&amp;L medio y total.

Las peticiones HTTP van **en serie** con backoff ante 429/5xx. DexScreener a veces no incluye `boosts.active`; si falta, se trata como 0 y solo se penaliza cuando aparece.

---

## Tests

Los tests de filtros, riesgo, salidas, curva, estrategia y **screening paper** **no usan red**:

```bash
pip install -r requirements-dev.txt
pytest -q
```

---

## Estructura

```
pumpfun_bot/
  sources/         # PumpPortal, logs de Solana, replay
  strategies/      # launch_sniper; añade más aquí
  execution/       # dry_run y live
  screening/       # paper trending screener (Jupiter + DexScreener)
  dashboard/       # panel local en español + gráficos Lightweight Charts
  engine.py        # bucle principal
  exits.py         # take-profit, stop-loss, tiempo
  filters.py
  history.py       # SQLite
config.yaml
data/sample_new_tokens.jsonl
```

Para añadir una estrategia: crea una clase en `strategies/`, regístrala en `strategies/__init__.py` y apunta `bot.strategy` en `config.yaml`. El panel ya lee una lista de bots, así que más adelante se pueden publicar varios en el mismo estado.

---

## Notas de seguridad

- `DRY_RUN` está activo por defecto.
- `.env` está en `.gitignore`. No lo subas a git. En el host: `chmod 600 .env`.
- El panel no muestra claves.
- Auth del panel: Traefik + opcional auth aiohttp (`DASHBOARD_USER` / `DASHBOARD_PASSWORD_HASH` o `TRADING_DASHBOARD_AUTH`).
- Live requiere `dry_run: false` + `SOLANA_PRIVATE_KEY` + `LIVE_TRADING_CONFIRM=yes`.
- Slippage y priority fee tienen valores por defecto moderados; súbelos solo si entiendes el efecto.
- En modo real el bot **espera confirmación** (`confirmed`/`finalized`) antes de abrir o cerrar una posición. Si una venta falla o no confirma, la posición **sigue abierta** y se reintenta con backoff; no se marca como cerrada.
- Los montos de P&amp;L reales salen del saldo SOL/token de la transacción confirmada (incluye fees de red/priority y el efecto de la comisión PumpPortal ~0,5 %). Si no se pueden leer, se usa la estimación de curva y se marca como estimado.
- `skip_preflight: false` (por defecto) simula la tx antes de enviarla: menos fees tirados a txs inviables, a cambio de algo más de latencia y posibles rechazos por simulación. `true` puede ayudar a aterrizar en congestión, pero el fallo puede aparecer solo al confirmar.
- Si una tx se envía y **agota el timeout** de confirmación, el bot no abre/cierra la posición: revisa la firma en un explorador por si aterrizó tarde.
- Las curvas con `quote_mint` distinto de SOL (create_v2 / pares custom) o modo mayhem **no se cotizan** con la fórmula clásica: el bot no abre ni marca P&amp;L con esos datos (evita PnL imposibles).
- En DRY_RUN se descuentan fees configurables (protocolo + PumpPortal local + priority + red) más el impacto real de la curva y un `extra_slippage_pct` pequeño (~1 %). `trading.slippage_pct` solo es tolerancia live hacia PumpPortal.
- Para marcar outliers históricos sin borrarlos: `python -m pumpfun_bot --recompute-history` (o `python -m pumpfun_bot.recompute_history`). Usa `--recompute-history-dry-run` para solo ver el informe.
- Cierra el bot con `Ctrl+C`. Por defecto **no** vende las posiciones abiertas al apagar; en modo real revísalas a mano.

---

## Licencia y uso

Úsalo bajo tu responsabilidad. Vuelve a leer el aviso de riesgo antes de desactivar `DRY_RUN`.
