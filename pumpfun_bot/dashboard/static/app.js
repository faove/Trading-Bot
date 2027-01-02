const REFRESH_MS = 1500;

function fmtSol(value) {
  const number = Number(value || 0);
  return `${number.toFixed(6)} SOL`;
}

function fmtUsdt(value, solPrice, { signed = false } = {}) {
  if (!solPrice || !solPrice.available || solPrice.usdt == null) {
    return "USDT n/d";
  }
  const usdt = Number(value || 0) * Number(solPrice.usdt);
  let prefix = "";
  if (signed && usdt > 0) prefix = "+";
  return `${prefix}${usdt.toFixed(2)} USDT`;
}

function fmtSolWithUsdt(value, solPrice, { signed = false } = {}) {
  return `${fmtSol(value)}<br><small class="usdt">${fmtUsdt(value, solPrice, { signed })}</small>`;
}

function fmtMetricSolUsdt(value, solPrice) {
  const solLine = fmtSol(value);
  const usdtLine = fmtUsdt(value, solPrice, { signed: true });
  return `${solLine}<span class="usdt-line">${usdtLine}</span>`;
}

function fmtTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleTimeString("es-ES");
}

function pnlClass(value) {
  const number = Number(value || 0);
  if (number > 0) return "pos";
  if (number < 0) return "neg";
  return "";
}

function shortMint(mint) {
  if (!mint) return "—";
  return `${mint.slice(0, 4)}…${mint.slice(-4)}`;
}

function renderSolPrice(solPrice) {
  const pill = document.getElementById("sol-price-pill");
  if (!solPrice || !solPrice.available || solPrice.usdt == null) {
    pill.textContent = "SOL/USDT: n/d";
    pill.className = "pill pill-muted";
    pill.title = solPrice && solPrice.error ? String(solPrice.error) : "Precio no disponible";
    return;
  }
  pill.textContent = `SOL/USDT: ${Number(solPrice.usdt).toFixed(2)}`;
  pill.className = "pill pill-price";
  const source = solPrice.source || "?";
  const updated = solPrice.updated_at ? fmtTime(solPrice.updated_at) : "—";
  pill.title = `Fuente: ${source} · Actualizado ${updated}`;
}

function renderBots(bots, solPrice) {
  const body = document.getElementById("bots-body");
  if (!bots.length) {
    body.innerHTML = `<tr><td colspan="8">No hay bots registrados.</td></tr>`;
    return;
  }
  body.innerHTML = bots.map((bot) => `
    <tr>
      <td>${bot.name || bot.id}<br><small>${bot.id}</small></td>
      <td>${bot.strategy || "—"}</td>
      <td>${bot.status || "—"}</td>
      <td>${bot.dry_run ? "SIMULACIÓN" : "REAL"}</td>
      <td>${bot.source || "—"}</td>
      <td>${bot.open_positions ?? 0}</td>
      <td>${fmtSolWithUsdt(bot.exposure_sol, solPrice)}</td>
      <td class="${pnlClass(bot.total_pnl_sol)}">${fmtSolWithUsdt(bot.total_pnl_sol, solPrice, { signed: true })}</td>
    </tr>
  `).join("");
}

function feedActionLabel(action) {
  switch (action) {
    case "buy":
      return { text: "COMPRA", className: "tag-buy" };
    case "paper_buy":
      return { text: "PAPER BUY", className: "tag-buy" };
    case "paper_sell":
      return { text: "PAPER SELL", className: "tag-buy" };
    case "buy_fail":
      return { text: "COMPRA FALLIDA", className: "tag-fail" };
    case "sell_fail":
      return { text: "VENTA FALLIDA", className: "tag-fail" };
    case "reconcile":
      return { text: "RECONCILIA", className: "tag-warn" };
    default:
      return { text: "OMITE", className: "tag-skip" };
  }
}

function sellStatusLabel(position) {
  if (!position.last_sell_error) return "—";
  const attempts = Number(position.sell_attempts || 0);
  const retry = position.next_sell_after ? fmtTime(position.next_sell_after) : "—";
  return `Reintento #${attempts} · ${retry}<br><small>${position.last_sell_error}</small>`;
}

function renderFeed(feed) {
  const body = document.getElementById("feed-body");
  if (!feed.length) {
    body.innerHTML = `<tr><td colspan="5">Aún no hay eventos.</td></tr>`;
    return;
  }
  body.innerHTML = feed.map((item) => {
    const label = feedActionLabel(item.action);
    return `
    <tr>
      <td>${fmtTime(item.ts)}</td>
      <td>${item.symbol || "?"} · ${item.name || ""}<br><small>${shortMint(item.mint)}</small></td>
      <td><span class="tag ${label.className}">${label.text}</span></td>
      <td>${item.reason || "—"}</td>
      <td>${Number(item.market_cap_sol || 0).toFixed(3)}</td>
    </tr>
  `;
  }).join("");
}

function renderPositions(positions, solPrice) {
  const body = document.getElementById("positions-body");
  if (!positions.length) {
    body.innerHTML = `<tr><td colspan="5">No hay posiciones abiertas.</td></tr>`;
    return;
  }
  const selected = (window.chartStateSelectedId && window.chartStateSelectedId()) || "";
  body.innerHTML = positions.map((position) => `
    <tr class="selectable ${position.position_id === selected ? "selected" : ""}" data-position-id="${position.position_id}">
      <td>${position.symbol || "?"} · ${position.name || ""}<br><small>${shortMint(position.mint)}</small></td>
      <td>${fmtSolWithUsdt(position.entry_sol, solPrice)}</td>
      <td>${fmtSolWithUsdt(position.current_value_sol, solPrice)}</td>
      <td class="${pnlClass(position.unrealized_pnl_sol)}">${fmtSolWithUsdt(position.unrealized_pnl_sol, solPrice, { signed: true })} (${Number(position.unrealized_pnl_pct || 0).toFixed(2)}%)</td>
      <td class="${position.last_sell_error ? "neg" : ""}">${sellStatusLabel(position)}</td>
    </tr>
  `).join("");
  body.querySelectorAll("tr.selectable").forEach((row) => {
    row.addEventListener("click", () => {
      if (typeof window.selectChartPosition === "function") {
        window.selectChartPosition(row.dataset.positionId);
      }
    });
  });
}

function renderTrades(trades, solPrice) {
  const body = document.getElementById("trades-body");
  if (!trades.length) {
    body.innerHTML = `<tr><td colspan="6">Todavía no hay operaciones cerradas.</td></tr>`;
    return;
  }
  body.innerHTML = trades.map((trade) => {
    const invalid = Boolean(Number(trade.invalid) || trade.invalid);
    const reason = trade.exit_reason || "—";
    const label = invalid
      ? `${reason}<br><small class="neg">INVÁLIDA: ${trade.invalid_reason || "outlier"}</small>`
      : reason;
    const fees = Number(trade.fees_sol || 0);
    return `
    <tr class="${invalid ? "row-invalid" : ""}">
      <td>${fmtTime(trade.closed_at)}</td>
      <td>${trade.symbol || "?"} · ${trade.name || ""}<br><small>${shortMint(trade.mint)}</small></td>
      <td>${label}</td>
      <td>${fmtSolWithUsdt(trade.entry_sol, solPrice)}</td>
      <td>${fmtSolWithUsdt(trade.exit_sol, solPrice)}${fees ? `<br><small>fees ${fees.toFixed(6)} SOL</small>` : ""}</td>
      <td class="${pnlClass(trade.pnl_sol)}">${fmtSolWithUsdt(trade.pnl_sol, solPrice, { signed: true })} (${Number(trade.pnl_pct || 0).toFixed(2)}%)</td>
    </tr>
  `;
  }).join("");
}

async function refresh() {
  try {
    const response = await fetch("/api/snapshot", { cache: "no-store" });
    if (!response.ok) throw new Error("snapshot failed");
    const data = await response.json();
    const solPrice = data.sol_price || { available: false };
    const dryRun = Boolean(data.dry_run);
    const dryPill = document.getElementById("dry-run-pill");
    dryPill.textContent = dryRun ? "DRY_RUN: ACTIVADO" : "DRY_RUN: DESACTIVADO";
    dryPill.className = dryRun ? "pill pill-safe" : "pill pill-live";
    document.getElementById("updated-pill").textContent = `Actualizado ${fmtTime(data.updated_at)}`;
    renderSolPrice(solPrice);

    const scope = data.history_scope || {};
    const modeLabel = scope.mode_label || (dryRun ? "simulación" : "real");
    const closedTotal = Number(scope.closed_trades_total ?? data.totals.closed_trades ?? 0);
    const scopeNote = document.getElementById("history-scope-note");
    if (scopeNote) {
      scopeNote.textContent =
        `Todo el historial guardado del modo ${modeLabel}` +
        (closedTotal ? ` · ${closedTotal} cierres` : "");
    }

    const totalEl = document.getElementById("total-pnl");
    totalEl.innerHTML = fmtMetricSolUsdt(data.totals.total_pnl_sol, solPrice);
    totalEl.className = `metric ${pnlClass(data.totals.total_pnl_sol)}`;
    document.getElementById("realized-pnl").innerHTML = fmtMetricSolUsdt(
      data.totals.realized_pnl_sol,
      solPrice
    );
    document.getElementById("unrealized-pnl").innerHTML = fmtMetricSolUsdt(
      data.totals.unrealized_pnl_sol,
      solPrice
    );
    document.getElementById("open-count").textContent = String(data.totals.open_positions || 0);
    const feesEl = document.getElementById("fees-paid");
    if (feesEl) {
      feesEl.innerHTML = fmtMetricSolUsdt(data.totals.fees_paid_sol || 0, solPrice);
    }
    renderBots(data.bots || [], solPrice);
    renderFeed(data.feed || []);
    renderPositions(data.positions || [], solPrice);
    renderTrades(data.trades || [], solPrice);
    if (typeof renderCharts === "function") {
      renderCharts(data);
    }
  } catch (error) {
    document.getElementById("updated-pill").textContent = "Sin conexión con el bot";
  }
}

refresh();
setInterval(refresh, REFRESH_MS);
