(function () {
  "use strict";

  var exchange = null;
  try {
    exchange = JSON.parse(document.getElementById("dex-exchange-data").textContent || "null");
  } catch (error) {
    exchange = null;
  }
  if (!exchange) return;

  var state = {
    timeframe: exchange.default_timeframe || "1D",
    side: "buy",
    filter: "all",
    summary: null,
    trades: [],
    ohlcv: [],
    loading: false,
    backfillTimer: null,
    pollTimer: null
  };

  var priceChart = null;
  var candleSeries = null;
  var volumeSeries = null;
  var priceLine = null;
  var fallbackChart = null;
  var reserveChart = null;
  var impactChart = null;

  var menuBtn = document.getElementById("dex-menu-btn");
  var nav = document.getElementById("dex-nav");
  if (menuBtn && nav) {
    menuBtn.addEventListener("click", function () {
      var open = nav.classList.toggle("open");
      menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function num(value) {
    var number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function fmtMoney(value, digits) {
    var number = num(value);
    if (number === null) return "—";
    var abs = Math.abs(number);
    var maximum = digits;
    if (maximum === undefined) {
      if (abs === 0) maximum = 2;
      else if (abs < 0.0001) maximum = 8;
      else if (abs < 0.01) maximum = 6;
      else if (abs < 1) maximum = 4;
      else if (abs < 1000) maximum = 2;
      else maximum = 0;
    }
    return "$" + number.toLocaleString(undefined, {
      minimumFractionDigits: 0,
      maximumFractionDigits: maximum
    });
  }

  function fmtCompact(value, prefix) {
    var number = num(value);
    if (number === null) return "—";
    var head = prefix === false ? "" : "$";
    var abs = Math.abs(number);
    if (abs >= 1e9) return head + (number / 1e9).toFixed(2) + "B";
    if (abs >= 1e6) return head + (number / 1e6).toFixed(2) + "M";
    if (abs >= 1e3) return head + (number / 1e3).toFixed(2) + "K";
    return head + number.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }

  function fmtAmount(value, symbol) {
    var number = num(value);
    if (number === null) return "—";
    var abs = Math.abs(number);
    var maximum = abs >= 1000 ? 2 : abs >= 1 ? 4 : 8;
    return number.toLocaleString(undefined, {
      minimumFractionDigits: 0,
      maximumFractionDigits: maximum
    }) + (symbol ? " " + symbol : "");
  }

  function fmtPrice(value) {
    var number = num(value);
    if (number === null) return "—";
    var abs = Math.abs(number);
    var maximum = abs < 0.0001 ? 9 : abs < 0.01 ? 7 : abs < 1 ? 5 : 3;
    return "$" + number.toLocaleString(undefined, {
      minimumFractionDigits: 0,
      maximumFractionDigits: maximum
    });
  }

  function shortAddress(value) {
    var text = String(value || "");
    if (!text) return "—";
    if (text.length <= 14) return text;
    return text.slice(0, 8) + "…" + text.slice(-5);
  }

  function timeAgo(seconds) {
    var ts = Number(seconds);
    if (!ts) return "—";
    var diff = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (diff < 60) return diff + "s ago";
    if (diff < 3600) return Math.floor(diff / 60) + "m ago";
    if (diff < 86400) return Math.floor(diff / 3600) + "h ago";
    if (diff < 86400 * 30) return Math.floor(diff / 86400) + "d ago";
    return new Date(ts * 1000).toLocaleDateString();
  }

  function fullTime(seconds) {
    var ts = Number(seconds);
    if (!ts) return "";
    return new Date(ts * 1000).toLocaleString();
  }

  function setAll(selector, text) {
    document.querySelectorAll(selector).forEach(function (node) {
      node.textContent = text;
    });
  }

  function setChangeAll(value) {
    document.querySelectorAll("[data-change]").forEach(function (node) {
      var number = num(value);
      node.classList.remove("up", "down");
      if (number === null) {
        node.textContent = "Live pool price";
        return;
      }
      var sign = number > 0 ? "+" : "";
      node.textContent = sign + number.toFixed(2) + "% 24h";
      node.classList.toggle("up", number > 0);
      node.classList.toggle("down", number < 0);
    });
  }

  function sourceLabel(source) {
    if (!source) return "live";
    if (source.indexOf("geckoterminal") !== -1) return "GeckoTerminal";
    if (source === "onchain") return "on-chain";
    return source;
  }

  function status(message, isError) {
    var node = document.getElementById("trade-status");
    if (!node) return;
    if (!message) {
      node.hidden = true;
      node.textContent = "";
      node.classList.remove("error");
      return;
    }
    node.hidden = false;
    node.textContent = message;
    node.classList.toggle("error", !!isError);
  }

  function renderSummary() {
    var summary = state.summary || {};
    var reserves = summary.reserves || null;
    var price = num(summary.price);
    setAll("[data-price]", fmtPrice(price));
    setAll("[data-chart-price]", price === null ? "" : fmtPrice(price));
    setChangeAll(summary.change_24h);
    setAll("[data-volume]", summary.volume_24h === null || summary.volume_24h === undefined ? "—" : fmtCompact(summary.volume_24h));
    setAll("[data-liquidity]", summary.liquidity_usd === null || summary.liquidity_usd === undefined ? "—" : fmtCompact(summary.liquidity_usd));
    setAll("[data-fdv]", summary.fdv_usd === null || summary.fdv_usd === undefined ? "—" : fmtCompact(summary.fdv_usd));
    setAll("[data-fee]", ((Number(summary.fee_bps) || 0) / 100).toFixed(2) + "%");
    setAll("[data-base-reserve]", reserves ? fmtAmount(reserves.base, exchange.base.symbol) : "—");
    setAll("[data-quote-reserve]", reserves ? fmtAmount(reserves.quote, exchange.quote.symbol) : "—");
    var txns = summary.txns_24h || {};
    var buys = Number(txns.buys) || 0;
    var sells = Number(txns.sells) || 0;
    setAll("[data-txns]", buys || sells ? buys + " / " + sells : "—");
    var sourcePill = document.querySelector("[data-source-pill]");
    if (sourcePill) sourcePill.textContent = sourceLabel(summary.source);
    var chartSource = document.getElementById("chart-source");
    if (chartSource) {
      chartSource.textContent = "Source: " + sourceLabel(summary.source) + " · updated " + new Date().toLocaleTimeString();
    }
    updateCalculator();
  }

  function ensureLightweightChart() {
    if (priceChart || !window.LightweightCharts) return !!priceChart;
    var container = document.getElementById("price-chart");
    if (!container) return false;
    priceChart = window.LightweightCharts.createChart(container, {
      width: container.clientWidth,
      height: container.clientHeight,
      layout: {
        background: { type: "solid", color: "transparent" },
        textColor: "#8b949e",
        fontFamily: "Inter, sans-serif"
      },
      grid: {
        vertLines: { color: "rgba(48, 54, 61, 0.35)" },
        horzLines: { color: "rgba(48, 54, 61, 0.35)" }
      },
      rightPriceScale: { borderColor: "#30363d" },
      timeScale: {
        borderColor: "#30363d",
        timeVisible: true,
        secondsVisible: false
      },
      crosshair: {
        mode: window.LightweightCharts.CrosshairMode.Normal,
        vertLine: { color: "rgba(88, 166, 255, 0.35)", labelBackgroundColor: "#21262d" },
        horzLine: { color: "rgba(88, 166, 255, 0.35)", labelBackgroundColor: "#21262d" }
      }
    });
    candleSeries = priceChart.addCandlestickSeries({
      upColor: "#3fb950",
      downColor: "#f85149",
      borderVisible: false,
      wickUpColor: "#3fb950",
      wickDownColor: "#f85149",
      priceFormat: { type: "price", precision: 8, minMove: 0.00000001 }
    });
    volumeSeries = priceChart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: ""
    });
    priceChart.priceScale("").applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 }
    });
    priceChart.subscribeCrosshairMove(function (param) {
      var legend = document.getElementById("chart-legend");
      if (!legend) return;
      if (!param || !param.time || !param.seriesData || !candleSeries) {
        legend.hidden = true;
        return;
      }
      var candle = param.seriesData.get(candleSeries);
      var volume = volumeSeries ? param.seriesData.get(volumeSeries) : null;
      if (!candle) {
        legend.hidden = true;
        return;
      }
      legend.hidden = false;
      legend.textContent =
        new Date(param.time * 1000).toLocaleString() +
        "  O " + Number(candle.open).toPrecision(6) +
        "  H " + Number(candle.high).toPrecision(6) +
        "  L " + Number(candle.low).toPrecision(6) +
        "  C " + Number(candle.close).toPrecision(6) +
        (volume ? "  V " + fmtCompact(volume.value, false) : "");
    });
    window.addEventListener("resize", function () {
      if (priceChart) {
        priceChart.applyOptions({
          width: container.clientWidth,
          height: container.clientHeight
        });
      }
    });
    return true;
  }

  function renderFallbackChart(rows) {
    var container = document.getElementById("price-chart");
    if (!container || !window.Chart) return;
    container.innerHTML = "";
    var canvas = document.createElement("canvas");
    container.appendChild(canvas);
    var points = rows.map(function (row) {
      return { x: row[0] * 1000, y: Number(row[4]) };
    });
    if (fallbackChart) fallbackChart.destroy();
    fallbackChart = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        datasets: [{
          data: points,
          borderColor: "#22d3ee",
          borderWidth: 1.5,
          fill: false,
          pointRadius: 0,
          tension: 0.2
        }]
      },
      options: {
        animation: false,
        responsive: true,
        maintainAspectRatio: false,
        parsing: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { type: "linear", ticks: { color: "#8b949e" }, grid: { color: "rgba(48,54,61,0.35)" } },
          y: { ticks: { color: "#8b949e" }, grid: { color: "rgba(48,54,61,0.35)" } }
        }
      }
    });
  }

  function renderChart(ohlcv) {
    var rows = (ohlcv && ohlcv.rows) || [];
    state.ohlcv = rows;
    var empty = document.getElementById("chart-empty");
    var chartSource = document.getElementById("chart-source");
    if (chartSource && ohlcv && ohlcv.source) {
      chartSource.textContent = "Source: " + sourceLabel(ohlcv.source) + " · " + rows.length + " candles";
    }
    if (!rows.length) {
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;

    var candles = rows.map(function (row) {
      return {
        time: Number(row[0]),
        open: Number(row[1]),
        high: Number(row[2]),
        low: Number(row[3]),
        close: Number(row[4])
      };
    }).filter(function (item) {
      return item.time && Number.isFinite(item.close);
    });
    if (!candles.length) {
      if (empty) empty.hidden = false;
      return;
    }

    if (ensureLightweightChart()) {
      candleSeries.setData(candles);
      if (volumeSeries) {
        volumeSeries.setData(rows.map(function (row) {
          return {
            time: Number(row[0]),
            value: Math.max(0, Number(row[5]) || 0),
            color: Number(row[4]) >= Number(row[1]) ? "rgba(63, 185, 80, 0.35)" : "rgba(248, 81, 73, 0.28)"
          };
        }));
      }
      if (priceLine && candleSeries) {
        candleSeries.removePriceLine(priceLine);
        priceLine = null;
      }
      var price = num((state.summary || {}).price);
      if (price !== null && candleSeries) {
        priceLine = candleSeries.createPriceLine({
          price: price,
          color: "rgba(34, 211, 238, 0.7)",
          lineWidth: 1,
          lineStyle: 2,
          axisLabelVisible: true,
          title: "pool"
        });
      }
      priceChart.timeScale().fitContent();
      return;
    }
    renderFallbackChart(rows);
  }

  function renderTrades() {
    var body = document.getElementById("trades-body");
    if (!body) return;
    var filtered = state.trades.filter(function (trade) {
      return state.filter === "all" || trade.side === state.filter;
    });
    var count = document.getElementById("trade-count");
    if (count) {
      count.textContent = state.trades.length
        ? "(" + filtered.length + " of " + state.trades.length + ")"
        : "";
    }
    var source = document.getElementById("trade-source");
    if (source && state.summary) {
      source.textContent = (state.summary.source === "geckoterminal" ? "GeckoTerminal indexed swaps" : "Reconstructed from on-chain transfers") +
        " · pool " + shortAddress(state.summary.pool);
    }
    if (!filtered.length) {
      body.innerHTML = '<tr><td colspan="7" class="table-empty">' +
        (state.trades.length ? "No trades match this filter." : "No swaps indexed for this venue yet.") +
        "</td></tr>";
      return;
    }
    body.innerHTML = filtered.map(function (trade) {
      var side = trade.side === "sell" ? "sell" : "buy";
      var tx = String(trade.tx || "");
      var txUrl = exchange.explorer + "/tx/" + tx;
      return '<tr>' +
        '<td><span class="side-badge ' + side + '">' + side + "</span></td>" +
        '<td><span title="' + esc(fullTime(trade.timestamp)) + '">' + esc(timeAgo(trade.timestamp)) + "</span></td>" +
        '<td class="right mono">' + esc(fmtPrice(trade.price)) + "</td>" +
        '<td class="right mono trade-amount ' + side + '">' + esc(fmtAmount(trade.base_amount, exchange.base.symbol)) + "</td>" +
        '<td class="right mono">' + esc(fmtAmount(trade.quote_amount, exchange.quote.symbol)) + "</td>" +
        '<td class="mono"><a href="' + esc(exchange.explorer + "/address/" + (trade.wallet || "")) + '" target="_blank" rel="noopener">' + esc(shortAddress(trade.wallet)) + "</a></td>" +
        '<td class="mono"><a href="' + esc(txUrl) + '" target="_blank" rel="noopener">' + esc(shortAddress(tx)) + "</a></td>" +
        "</tr>";
    }).join("");
  }

  function renderReserveChart() {
    var canvas = document.getElementById("reserve-chart");
    if (!canvas || !window.Chart) return;
    var reserves = (state.summary || {}).reserves || null;
    var key = document.getElementById("reserve-key");
    if (reserveChart) {
      reserveChart.destroy();
      reserveChart = null;
    }
    if (!reserves) {
      if (key) key.innerHTML = '<div><span>Pool reserves</span><strong>Unavailable</strong></div>';
      return;
    }
    var baseValue = Number(reserves.base_usd);
    var quoteValue = Number(reserves.quote_usd_value);
    var hasUsd = Number.isFinite(baseValue) && Number.isFinite(quoteValue) && (baseValue + quoteValue) > 0;
    var data = hasUsd ? [baseValue, quoteValue] : [Number(reserves.base) || 0, Number(reserves.quote) || 0];
    reserveChart = new Chart(canvas.getContext("2d"), {
      type: "doughnut",
      data: {
        labels: [exchange.base.symbol, exchange.quote.symbol],
        datasets: [{
          data: data,
          backgroundColor: ["rgba(255, 43, 214, 0.65)", "rgba(34, 211, 238, 0.55)"],
          borderColor: ["#ff2bd6", "#22d3ee"],
          borderWidth: 1,
          hoverOffset: 3
        }]
      },
      options: {
        animation: false,
        responsive: true,
        maintainAspectRatio: false,
        cutout: "66%",
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function (context) {
                return context.label + ": " + (hasUsd ? fmtMoney(context.raw, 2) : fmtAmount(context.raw));
              }
            }
          }
        }
      }
    });
    if (key) {
      key.innerHTML =
        "<div><span>" + esc(exchange.base.symbol) + " reserve</span><strong>" + esc(fmtAmount(reserves.base, exchange.base.symbol)) + " · " + esc(hasUsd ? fmtCompact(baseValue) : "—") + "</strong></div>" +
        "<div><span>" + esc(exchange.quote.symbol) + " reserve</span><strong>" + esc(fmtAmount(reserves.quote, exchange.quote.symbol)) + " · " + esc(hasUsd ? fmtCompact(quoteValue) : "—") + "</strong></div>";
    }
  }

  function impactForBuy(amountUsd) {
    var reserves = (state.summary || {}).reserves;
    if (!reserves) return null;
    var reserveIn = Number(reserves.quote);
    var reserveOut = Number(reserves.base);
    if (!(reserveIn > 0) || !(reserveOut > 0) || !(amountUsd > 0)) return null;
    var feeBps = Number((state.summary || {}).fee_bps) || 0;
    var amountWithFee = amountUsd * (10000 - feeBps) / 10000;
    var out = amountWithFee * reserveOut / (reserveIn + amountWithFee);
    if (!(out > 0)) return null;
    var spot = reserveIn / reserveOut;
    var execution = amountUsd / out;
    return Math.max(0, (execution / spot - 1) * 100);
  }

  function renderImpactChart() {
    var canvas = document.getElementById("impact-chart");
    if (!canvas || !window.Chart) return;
    var sizes = [10, 25, 50, 100, 250, 500, 1000, 2500];
    var values = sizes.map(impactForBuy);
    var hasData = values.some(function (value) { return value !== null; });
    if (impactChart) {
      impactChart.destroy();
      impactChart = null;
    }
    impactChart = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        labels: sizes.map(function (size) { return "$" + size; }),
        datasets: [{
          data: values,
          borderColor: "#d2a8ff",
          backgroundColor: "rgba(210, 168, 255, 0.14)",
          borderWidth: 1.6,
          fill: true,
          pointRadius: 2,
          tension: 0.25,
          spanGaps: false
        }]
      },
      options: {
        animation: false,
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function (context) {
                return "Impact: " + (context.raw === null ? "—" : Number(context.raw).toFixed(2) + "%");
              }
            }
          }
        },
        scales: {
          x: { ticks: { color: "#8b949e", font: { size: 9 } }, grid: { display: false } },
          y: {
            ticks: {
              color: "#8b949e",
              font: { size: 9 },
              callback: function (value) { return value + "%"; }
            },
            grid: { color: "rgba(48,54,61,0.35)" }
          }
        }
      }
    });
    if (!hasData) {
      values = sizes.map(function () { return null; });
    }
  }

  function updateQuickSizes() {
    var container = document.getElementById("quick-sizes");
    if (!container) return;
    container.querySelectorAll("button").forEach(function (button) {
      button.textContent = "$" + button.dataset.size;
    });
  }

  function updateCalculator() {
    var summary = state.summary || {};
    var reserves = summary.reserves || null;
    var price = num(summary.price);
    var input = document.getElementById("amount-input");
    var amount = input ? Number(input.value) : 0;
    var outputNode = document.getElementById("swap-output");
    var priceNode = document.getElementById("swap-price");
    var impactNode = document.getElementById("swap-impact");
    var feeNode = document.getElementById("swap-fee");
    var minNode = document.getElementById("swap-min");
    var unitNode = document.getElementById("amount-unit");
    var label = document.getElementById("amount-label");
    var slippage = Number((document.getElementById("slippage-select") || {}).value) || 1;

    var inputSymbol = state.side === "buy" ? exchange.quote.symbol : exchange.base.symbol;
    var outputSymbol = state.side === "buy" ? exchange.base.symbol : exchange.quote.symbol;
    if (unitNode) unitNode.textContent = inputSymbol;
    if (label) label.textContent = "You pay (" + inputSymbol + ")";

    if (!reserves || !(amount > 0) || !(Number(reserves.base) > 0) || !(Number(reserves.quote) > 0)) {
      if (outputNode) outputNode.textContent = "—";
      if (priceNode) priceNode.textContent = "—";
      if (impactNode) impactNode.textContent = "—";
      if (feeNode) feeNode.textContent = "—";
      if (minNode) minNode.textContent = "—";
      return;
    }

    var feeBps = Number(summary.fee_bps) || 0;
    var reserveIn;
    var reserveOut;
    if (state.side === "buy") {
      reserveIn = Number(reserves.quote);
      reserveOut = Number(reserves.base);
    } else {
      reserveIn = Number(reserves.base);
      reserveOut = Number(reserves.quote);
    }
    var amountWithFee = amount * (10000 - feeBps) / 10000;
    var out = amountWithFee * reserveOut / (reserveIn + amountWithFee);
    if (!(out > 0)) {
      if (outputNode) outputNode.textContent = "—";
      return;
    }
    var spot = state.side === "buy"
      ? reserveIn / reserveOut
      : reserveOut / reserveIn;
    var execution = state.side === "buy" ? amount / out : out / amount;
    var impact = state.side === "buy"
      ? (execution / spot - 1) * 100
      : (1 - execution / spot) * 100;
    var minOut = out * (1 - slippage / 100);
    var feeAmount = amount * feeBps / 10000;

    if (outputNode) outputNode.textContent = fmtAmount(out, outputSymbol);
    if (priceNode) priceNode.textContent = fmtPrice(execution) + " " + exchange.quote.symbol + "/" + exchange.base.symbol;
    if (impactNode) {
      impactNode.textContent = (impact > 0 ? impact.toFixed(3) : "0.000") + "%";
      impactNode.classList.toggle("warn", impact >= 1);
    }
    if (feeNode) feeNode.textContent = fmtAmount(feeAmount, inputSymbol);
    if (minNode) minNode.textContent = fmtAmount(minOut, outputSymbol);
  }

  function setSideFilter(side) {
    state.filter = side;
    document.querySelectorAll("#trade-filters .filter-btn").forEach(function (button) {
      var active = button.dataset.filter === side;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
    });
    renderTrades();
  }

  function setSide(side) {
    state.side = side === "sell" ? "sell" : "buy";
    document.querySelectorAll(".swap-tab").forEach(function (button) {
      var active = button.dataset.side === state.side;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
    });
    updateCalculator();
  }

  function applyData(payload) {
    state.summary = payload.summary || null;
    state.trades = Array.isArray(payload.trades) ? payload.trades : [];
    if (payload.ohlcv) {
      state.timeframe = payload.ohlcv.timeframe || state.timeframe;
    }
    renderSummary();
    renderChart(payload.ohlcv || { rows: [] });
    renderTrades();
    renderReserveChart();
    renderImpactChart();
    updateCalculator();

    var history = payload.history || {};
    if (history.backfilling) {
      status("Indexing on-chain swaps from block " + (history.from_block || "…") + ". History will appear as it is decoded.");
      if (state.backfillTimer) window.clearTimeout(state.backfillTimer);
      state.backfillTimer = window.setTimeout(function () { loadData(true); }, 6000);
    } else if (history.error) {
      status("Swap history unavailable: " + history.error, true);
    } else if (!state.trades.length) {
      status("No swaps indexed yet. The pool is live and the current price is coming from reserves.");
    } else {
      status("");
    }
    if (payload.errors && Object.keys(payload.errors).length) {
      var parts = Object.keys(payload.errors).map(function (key) { return key + ": " + payload.errors[key]; });
      status(parts.join(" · "), true);
    }
  }

  function loadData(quick) {
    if (state.loading) return;
    state.loading = true;
    var url = "/exchanges/api/" + encodeURIComponent(exchange.slug) +
      "/data?timeframe=" + encodeURIComponent(state.timeframe) + "&limit=100";
    fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" })
      .then(function (response) {
        return response.json().then(function (body) {
          if (!response.ok) throw new Error(body.error || ("HTTP " + response.status));
          return body;
        });
      })
      .then(function (payload) {
        applyData(payload);
      })
      .catch(function (error) {
        status("Could not load market data: " + (error.message || error), true);
      })
      .finally(function () {
        state.loading = false;
        if (quick) {
          // A backfill poll should not reset the regular refresh cadence.
        }
      });
  }

  function refresh() {
    if (document.visibilityState && document.visibilityState !== "visible") return;
    loadData(false);
  }

  document.querySelectorAll(".tf-btn").forEach(function (button) {
    button.addEventListener("click", function () {
      var value = button.dataset.timeframe;
      if (!value || value === state.timeframe) return;
      state.timeframe = value;
      document.querySelectorAll(".tf-btn").forEach(function (item) {
        var active = item === button;
        item.classList.toggle("active", active);
        item.setAttribute("aria-selected", active ? "true" : "false");
      });
      loadData(false);
    });
  });

  document.querySelectorAll(".swap-tab").forEach(function (button) {
    button.addEventListener("click", function () {
      setSide(button.dataset.side);
    });
  });

  document.querySelectorAll("#trade-filters .filter-btn").forEach(function (button) {
    button.addEventListener("click", function () {
      setSideFilter(button.dataset.filter);
    });
  });

  var refreshTrades = document.getElementById("refresh-trades");
  if (refreshTrades) {
    refreshTrades.addEventListener("click", function () {
      loadData(false);
    });
  }

  var amountInput = document.getElementById("amount-input");
  if (amountInput) {
    amountInput.addEventListener("input", updateCalculator);
  }
  var slippageSelect = document.getElementById("slippage-select");
  if (slippageSelect) {
    slippageSelect.addEventListener("change", updateCalculator);
  }

  var quickSizes = document.getElementById("quick-sizes");
  if (quickSizes) {
    quickSizes.addEventListener("click", function (event) {
      var button = event.target.closest("button[data-size]");
      if (!button) return;
      var dollars = Number(button.dataset.size);
      var price = num((state.summary || {}).price);
      if (!amountInput) return;
      if (state.side === "buy") {
        amountInput.value = String(dollars);
      } else if (price) {
        amountInput.value = String(dollars / price);
      }
      updateCalculator();
    });
  }

  updateQuickSizes();
  loadData(false);
  state.pollTimer = window.setInterval(refresh, 20000);
})();
