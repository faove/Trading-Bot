/* TradingView Lightweight Charts helpers for the local dashboard. */

const chartState = {
  pnlUnit: "sol",
  priceMode: "line",
  selectedPositionId: "",
  pnlChart: null,
  pnlSeries: null,
  priceChart: null,
  priceSeries: null,
  priceLines: [],
  lastSnapshot: null,
};

function chartTheme() {
  return {
    layout: {
      background: { color: "#10171e" },
      textColor: "#93a4b3",
    },
    grid: {
      vertLines: { color: "#1c2833" },
      horzLines: { color: "#1c2833" },
    },
    rightPriceScale: { borderColor: "#2a3844" },
    timeScale: { borderColor: "#2a3844", timeVisible: true, secondsVisible: true },
    crosshair: { mode: 0 },
  };
}

function ensureCharts() {
  if (typeof LightweightCharts === "undefined") {
    const emptyPnl = document.getElementById("pnl-chart-empty");
    const emptyPrice = document.getElementById("price-chart-empty");
    if (emptyPnl) emptyPnl.textContent = "No se pudo cargar Lightweight Charts.";
    if (emptyPrice) emptyPrice.textContent = "No se pudo cargar Lightweight Charts.";
    return false;
  }
  const pnlBox = document.getElementById("pnl-chart");
  const priceBox = document.getElementById("price-chart");
  if (!chartState.pnlChart && pnlBox) {
    chartState.pnlChart = LightweightCharts.createChart(pnlBox, {
      ...chartTheme(),
      width: pnlBox.clientWidth,
      height: pnlBox.clientHeight,
    });
    chartState.pnlSeries = chartState.pnlChart.addLineSeries({
      color: "#6cb6ff",
      lineWidth: 2,
      priceLineVisible: false,
    });
  }
  if (!chartState.priceChart && priceBox) {
    chartState.priceChart = LightweightCharts.createChart(priceBox, {
      ...chartTheme(),
      width: priceBox.clientWidth,
      height: priceBox.clientHeight,
    });
  }
  return true;
}

function resizeCharts() {
  const pnlBox = document.getElementById("pnl-chart");
  const priceBox = document.getElementById("price-chart");
  if (chartState.pnlChart && pnlBox) {
    chartState.pnlChart.applyOptions({
      width: pnlBox.clientWidth,
      height: pnlBox.clientHeight,
    });
  }
  if (chartState.priceChart && priceBox) {
    chartState.priceChart.applyOptions({
      width: priceBox.clientWidth,
      height: priceBox.clientHeight,
    });
  }
}

function convertPnlPoints(points, solPrice) {
  const useUsdt =
    chartState.pnlUnit === "usdt" &&
    solPrice &&
    solPrice.available &&
    solPrice.usdt != null;
  const factor = useUsdt ? Number(solPrice.usdt) : 1;
  return (points || []).map((point) => ({
    time: Number(point.time),
    value: Number(point.value || 0) * factor,
  }));
}

function uniqueSorted(points) {
  const seen = new Map();
  for (const point of points) {
    if (!Number.isFinite(point.time) || !Number.isFinite(point.value)) continue;
    seen.set(point.time, point);
  }
  return Array.from(seen.values()).sort((a, b) => a.time - b.time);
}

function renderPnlChart(snapshot) {
  if (!ensureCharts() || !chartState.pnlSeries) return;
  const points = uniqueSorted(convertPnlPoints(snapshot.charts?.pnl || [], snapshot.sol_price));
  const empty = document.getElementById("pnl-chart-empty");
  if (!points.length) {
    chartState.pnlSeries.setData([]);
    if (empty) empty.hidden = false;
    return;
  }
  if (empty) empty.hidden = true;
  const last = points[points.length - 1].value;
  chartState.pnlSeries.applyOptions({
    color: last >= 0 ? "#3dd68c" : "#ff6b7a",
  });
  chartState.pnlSeries.setData(points);
  chartState.pnlChart.timeScale().fitContent();
}

function clearPriceLines() {
  if (!chartState.priceSeries) return;
  for (const line of chartState.priceLines) {
    chartState.priceSeries.removePriceLine(line);
  }
  chartState.priceLines = [];
}

function ensurePriceSeries(mode) {
  if (!chartState.priceChart) return;
  if (chartState.priceSeries) {
    chartState.priceChart.removeSeries(chartState.priceSeries);
    chartState.priceSeries = null;
  }
  if (mode === "candles") {
    chartState.priceSeries = chartState.priceChart.addCandlestickSeries({
      upColor: "#3dd68c",
      downColor: "#ff6b7a",
      borderVisible: false,
      wickUpColor: "#3dd68c",
      wickDownColor: "#ff6b7a",
    });
  } else {
    chartState.priceSeries = chartState.priceChart.addLineSeries({
      color: "#f5c451",
      lineWidth: 2,
    });
  }
}

function renderPositionSelect(positions) {
  const select = document.getElementById("position-chart-select");
  if (!select) return;
  const current = chartState.selectedPositionId;
  const options = ['<option value="">Sin posición</option>'].concat(
    (positions || []).map((position) => {
      const label = `${position.symbol || "?"} · ${position.name || position.mint}`;
      return `<option value="${position.position_id}">${label}</option>`;
    })
  );
  select.innerHTML = options.join("");
  if (current && (positions || []).some((p) => p.position_id === current)) {
    select.value = current;
  } else if ((positions || []).length) {
    chartState.selectedPositionId = positions[0].position_id;
    select.value = chartState.selectedPositionId;
  } else {
    chartState.selectedPositionId = "";
    select.value = "";
  }
}

function addLevelLine(price, color, title) {
  if (!chartState.priceSeries || !Number.isFinite(price) || price <= 0) return;
  const line = chartState.priceSeries.createPriceLine({
    price,
    color,
    lineWidth: 1,
    lineStyle: 2,
    axisLabelVisible: true,
    title,
  });
  chartState.priceLines.push(line);
}

function renderPriceChart(snapshot) {
  if (!ensureCharts()) return;
  const empty = document.getElementById("price-chart-empty");
  const legend = document.getElementById("price-chart-legend");
  const prices = snapshot.charts?.prices || {};
  const selected = chartState.selectedPositionId;
  const meta = selected ? prices[selected] : null;
  if (!meta) {
    if (chartState.priceSeries) {
      clearPriceLines();
      chartState.priceSeries.setData([]);
    }
    if (empty) {
      empty.hidden = false;
      empty.textContent = "Abre una posición para ver su precio.";
    }
    if (legend) legend.textContent = "";
    return;
  }
  ensurePriceSeries(chartState.priceMode);
  clearPriceLines();
  const mode = chartState.priceMode;
  let data;
  if (mode === "candles") {
    data = uniqueSorted(
      (meta.candles || []).map((candle) => ({
        time: Number(candle.time),
        open: Number(candle.open),
        high: Number(candle.high),
        low: Number(candle.low),
        close: Number(candle.close),
        value: Number(candle.close),
      }))
    ).map(({ value, ...candle }) => candle);
  } else {
    data = uniqueSorted(
      (meta.line || []).map((point) => ({
        time: Number(point.time),
        value: Number(point.value),
      }))
    );
  }
  if (!data.length) {
    if (empty) {
      empty.hidden = false;
      empty.textContent = "Aún no hay precios rastreados para esta posición.";
    }
    chartState.priceSeries.setData([]);
    return;
  }
  if (empty) empty.hidden = true;
  chartState.priceSeries.setData(data);
  if (Number(meta.entry_price_sol) > 0) {
    addLevelLine(Number(meta.entry_price_sol), "#6cb6ff", "Entrada");
  }
  if (Number(meta.take_profit_price_sol) > 0) {
    addLevelLine(Number(meta.take_profit_price_sol), "#3dd68c", "Take-profit");
  }
  if (Number(meta.stop_loss_price_sol) > 0) {
    addLevelLine(Number(meta.stop_loss_price_sol), "#ff6b7a", "Stop-loss");
  }
  chartState.priceChart.timeScale().fitContent();
  if (legend) {
    legend.textContent =
      `Entrada ${Number(meta.entry_price_sol || 0).toFixed(10)} SOL · ` +
      `TP ${Number(meta.take_profit_price_sol || 0).toFixed(10)} SOL · ` +
      `SL ${Number(meta.stop_loss_price_sol || 0).toFixed(10)} SOL`;
  }
}

function renderCharts(snapshot) {
  chartState.lastSnapshot = snapshot;
  renderPositionSelect(snapshot.positions || []);
  renderPnlChart(snapshot);
  renderPriceChart(snapshot);
}

function bindChartControls() {
  const solBtn = document.getElementById("pnl-unit-sol");
  const usdtBtn = document.getElementById("pnl-unit-usdt");
  const lineBtn = document.getElementById("price-mode-line");
  const candlesBtn = document.getElementById("price-mode-candles");
  const select = document.getElementById("position-chart-select");

  function setPnlUnit(unit) {
    chartState.pnlUnit = unit;
    solBtn?.classList.toggle("btn-active", unit === "sol");
    usdtBtn?.classList.toggle("btn-active", unit === "usdt");
    if (chartState.lastSnapshot) renderPnlChart(chartState.lastSnapshot);
  }

  function setPriceMode(mode) {
    chartState.priceMode = mode;
    lineBtn?.classList.toggle("btn-active", mode === "line");
    candlesBtn?.classList.toggle("btn-active", mode === "candles");
    if (chartState.lastSnapshot) renderPriceChart(chartState.lastSnapshot);
  }

  solBtn?.addEventListener("click", () => setPnlUnit("sol"));
  usdtBtn?.addEventListener("click", () => setPnlUnit("usdt"));
  lineBtn?.addEventListener("click", () => setPriceMode("line"));
  candlesBtn?.addEventListener("click", () => setPriceMode("candles"));
  select?.addEventListener("change", (event) => {
    chartState.selectedPositionId = event.target.value;
    if (chartState.lastSnapshot) renderPriceChart(chartState.lastSnapshot);
  });
  window.addEventListener("resize", resizeCharts);
}

bindChartControls();
ensureCharts();
window.selectChartPosition = function selectChartPosition(positionId) {
  chartState.selectedPositionId = positionId || "";
  const select = document.getElementById("position-chart-select");
  if (select) select.value = chartState.selectedPositionId;
  if (chartState.lastSnapshot) {
    renderPriceChart(chartState.lastSnapshot);
    if (typeof renderPositions === "function") {
      renderPositions(chartState.lastSnapshot.positions || [], chartState.lastSnapshot.sol_price);
    }
  }
};
window.chartStateSelectedId = function chartStateSelectedId() {
  return chartState.selectedPositionId;
};
