"""User-facing log and dashboard strings in Spanish."""

STARTING = "Arrancando el bot {bot_name} ({bot_id}) con la estrategia {strategy}."
DRY_RUN_ON = "Modo SIMULACIÓN (DRY_RUN) ACTIVADO. No se enviará ninguna transacción real."
DRY_RUN_OFF = (
    "ATENCIÓN: DRY_RUN está DESACTIVADO. El bot enviará transacciones REALES "
    "con la wallet dedicada."
)
DASHBOARD_READY = "Panel local disponible en {url} (ábrelo en el navegador)."
DASHBOARD_PUBLIC_WARN = (
    "El panel está escuchando en {host}. Por seguridad, déjalo en 127.0.0.1 "
    "salvo que sepas lo que haces."
)
SOURCE_CONNECTING = "Conectando a la fuente de tokens nuevos: {source}."
SOURCE_SUBSCRIBED = "Suscrito a lanzamientos nuevos en {source}."
SOURCE_RECONNECT = "La fuente {source} se desconectó. Reintentando en {seconds:.0f}s."
SOURCE_REPLAY = "Reproduciendo {count} eventos grabados desde {path}."
TOKEN_DETECTED = (
    "Nuevo token detectado: {name} ({symbol}) mint={mint} "
    "creador={creator} mcap={market_cap_sol:.4f} SOL compra_inicial={initial_buy_sol:.4f} SOL"
)
SKIP = "Omitido {symbol} ({mint}): {reason}"
BUY_SIM = "COMPRA SIMULADA {amount_sol:.4f} SOL de {symbol} ({mint}) tokens≈{token_amount:.4f}"
BUY_LIVE = (
    "COMPRA REAL confirmada {amount_sol:.4f} SOL de {symbol} ({mint}) "
    "firma={signature} estimado={estimated}"
)
BUY_FAIL = "No se pudo comprar {symbol} ({mint}): {reason}"
SELL_SIM = (
    "VENTA SIMULADA {symbol} ({mint}) motivo={reason} "
    "recibido≈{exit_sol:.6f} SOL P&L={pnl_sol:.6f} SOL ({pnl_pct:.2f}%)"
)
SELL_LIVE = (
    "VENTA REAL confirmada {symbol} ({mint}) motivo={reason} firma={signature} "
    "P&L={pnl_sol:.6f} SOL ({pnl_pct:.2f}%) estimado={estimated}"
)
SELL_FAIL = "No se pudo vender {symbol} ({mint}): {reason}"
SELL_RETRY = (
    "Venta fallida de {symbol} ({mint}); se reintenta en {retry_in:.0f}s "
    "(intento {attempt}): {reason}"
)
RECONCILE_ZERO = (
    "Reconciliación: la wallet no tiene tokens de {symbol} ({mint}); "
    "se cierra la posición local sin vender."
)
RECONCILE_UPDATE = (
    "Reconciliación: saldo on-chain de {symbol} ({mint}) "
    "ajustado a {token_amount:.6f} tokens."
)
POSITION_UPDATE = (
    "Posición {symbol}: valor≈{value_sol:.6f} SOL P&L={pnl_sol:.6f} SOL ({pnl_pct:.2f}%)"
)
LIMIT_POSITIONS = "Límite de posiciones abiertas alcanzado ({max_open})."
LIMIT_EXPOSURE = "Límite de exposición total alcanzado ({exposure:.4f}/{max_exposure:.4f} SOL)."
KEY_LOADED = "Clave privada leída desde el entorno. No se mostrará ni se registrará."
KEY_MISSING = (
    "DRY_RUN está desactivado, pero falta SOLANA_PRIVATE_KEY en el entorno. "
    "El bot no arrancará en modo real."
)
KEY_INVALID = "SOLANA_PRIVATE_KEY no tiene un formato válido. Revisa el archivo .env."
SHUTDOWN = "Deteniendo el bot. Posiciones abiertas: {open_positions}."
SHUTDOWN_KEEP = "Las posiciones abiertas se mantienen. Ciérralas a mano si operas en real."
PRICE_FAIL = "No se pudo leer el precio de {mint}: {reason}"
HISTORY_READY = "Historial SQLite listo en {path}."
CONFIG_LOADED = "Configuración cargada desde {path}."
LIVE_WALLET = "Wallet pública de trading: {pubkey}"
REPLAY_DONE = "Fin de la muestra grabada."
ENGINE_STOPPED = "Bot detenido."
INVALID_EVENT = "Evento ignorado: no parece un lanzamiento válido."
