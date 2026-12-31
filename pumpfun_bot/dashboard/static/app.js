const REFRESH_MS = 1500;

function fmtSol(value) {
  const number = Number(value || 0);
  return `${number.toFixed(6)} SOL`;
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

function renderBots(bots) {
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
      <td>${fmtSol(bot.exposure_sol)}</td>
      <td class="${pnlClass(bot.total_pnl_sol)}">${fmtSol(bot.total_pnl_sol)}</td>
    </tr>
  `).join("");
}

function renderFeed(feed) {
  const body = document.getElementById("feed-body");
  if (!feed.length) {
    body.innerHTML = `<tr><td colspan="5">Aún no hay eventos.</td></tr>`;
    return;
  }
  body.innerHTML = feed.map((item) => `
    <tr>
      <td>${fmtTime(item.ts)}</td>
      <td>${item.symbol || "?"} · ${item.name || ""}<br><small>${shortMint(item.mint)}</small></td>
      <td><span class="tag ${item.action === "buy" ? "tag-buy" : "tag-skip"}">${item.action === "buy" ? "COMPRA" : "OMITE"}</span></td>
      <td>${item.reason || "—"}</td>
      <td>${Number(item.market_cap_sol || 0).toFixed(3)}</td>
    </tr>
  `).join("");
}

function renderPositions(positions) {
  const body = document.getElementById("positions-body");
  if (!positions.length) {
    body.innerHTML = `<tr><td colspan="4">No hay posiciones abiertas.</td></tr>`;
    return;
  }
  body.innerHTML = positions.map((position) => `
    <tr>
      <td>${position.symbol || "?"} · ${position.name || ""}<br><small>${shortMint(position.mint)}</small></td>
      <td>${fmtSol(position.entry_sol)}</td>
      <td>${fmtSol(position.current_value_sol)}</td>
      <td class="${pnlClass(position.unrealized_pnl_sol)}">${fmtSol(position.unrealized_pnl_sol)} (${Number(position.unrealized_pnl_pct || 0).toFixed(2)}%)</td>
    </tr>
  `).join("");
}

function renderTrades(trades) {
  const body = document.getElementById("trades-body");
  if (!trades.length) {
    body.innerHTML = `<tr><td colspan="6">Todavía no hay operaciones cerradas.</td></tr>`;
    return;
  }
  body.innerHTML = trades.map((trade) => `
    <tr>
      <td>${fmtTime(trade.closed_at)}</td>
      <td>${trade.symbol || "?"} · ${trade.name || ""}<br><small>${shortMint(trade.mint)}</small></td>
      <td>${trade.exit_reason || "—"}</td>
      <td>${fmtSol(trade.entry_sol)}</td>
      <td>${fmtSol(trade.exit_sol)}</td>
      <td class="${pnlClass(trade.pnl_sol)}">${fmtSol(trade.pnl_sol)} (${Number(trade.pnl_pct || 0).toFixed(2)}%)</td>
    </tr>
  `).join("");
}

async function refresh() {
  try {
    const response = await fetch("/api/snapshot", { cache: "no-store" });
    if (!response.ok) throw new Error("snapshot failed");
    const data = await response.json();
    const dryRun = Boolean(data.dry_run);
    const dryPill = document.getElementById("dry-run-pill");
    dryPill.textContent = dryRun ? "DRY_RUN: ACTIVADO" : "DRY_RUN: DESACTIVADO";
    dryPill.className = dryRun ? "pill pill-safe" : "pill pill-live";
    document.getElementById("updated-pill").textContent = `Actualizado ${fmtTime(data.updated_at)}`;
    document.getElementById("total-pnl").textContent = fmtSol(data.totals.total_pnl_sol);
    document.getElementById("total-pnl").className = `metric ${pnlClass(data.totals.total_pnl_sol)}`;
    document.getElementById("realized-pnl").textContent = fmtSol(data.totals.realized_pnl_sol);
    document.getElementById("unrealized-pnl").textContent = fmtSol(data.totals.unrealized_pnl_sol);
    document.getElementById("open-count").textContent = String(data.totals.open_positions || 0);
    renderBots(data.bots || []);
    renderFeed(data.feed || []);
    renderPositions(data.positions || []);
    renderTrades(data.trades || []);
  } catch (error) {
    document.getElementById("updated-pill").textContent = "Sin conexión con el bot";
  }
}

refresh();
setInterval(refresh, REFRESH_MS);
