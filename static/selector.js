(function () {
  "use strict";

  var markets = [];
  try {
    markets = JSON.parse(document.getElementById("dex-markets-data").textContent || "[]");
  } catch (error) {
    markets = [];
  }

  var menuBtn = document.getElementById("dex-menu-btn");
  var nav = document.getElementById("dex-nav");
  if (menuBtn && nav) {
    menuBtn.addEventListener("click", function () {
      var open = nav.classList.toggle("open");
      menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  function fmtMoney(value, digits) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    var number = Number(value);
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

  function fmtCompact(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    var number = Number(value);
    if (Math.abs(number) >= 1e9) return "$" + (number / 1e9).toFixed(2) + "B";
    if (Math.abs(number) >= 1e6) return "$" + (number / 1e6).toFixed(2) + "M";
    if (Math.abs(number) >= 1e3) return "$" + (number / 1e3).toFixed(2) + "K";
    return fmtMoney(number, 2);
  }

  function shortAddress(value) {
    var text = String(value || "");
    if (text.length <= 14) return text || "—";
    return text.slice(0, 8) + "…" + text.slice(-5);
  }

  function setText(card, selector, text) {
    var node = card.querySelector(selector);
    if (node) node.textContent = text;
  }

  function setChange(node, value) {
    if (!node) return;
    if (value === null || value === undefined || Number.isNaN(Number(value))) {
      node.textContent = "Live market";
      node.classList.remove("up", "down");
      return;
    }
    var number = Number(value);
    var sign = number > 0 ? "+" : "";
    node.textContent = sign + number.toFixed(2) + "% 24h";
    node.classList.toggle("up", number > 0);
    node.classList.toggle("down", number < 0);
  }

  var charts = {};

  function drawSpark(card, slug, rows) {
    var canvas = document.getElementById("spark-" + slug);
    if (!canvas) return;
    var empty = card.querySelector("[data-spark-empty]");
    if (!window.Chart) {
      if (empty) empty.textContent = "Chart library unavailable";
      return;
    }
    var points = (rows || [])
      .filter(function (row) { return row && row.length >= 5; })
      .map(function (row) { return { x: row[0] * 1000, y: Number(row[4]) }; })
      .filter(function (point) { return Number.isFinite(point.y); });
    if (points.length < 2) {
      if (empty) empty.textContent = "No chart history yet";
      return;
    }
    if (empty) empty.hidden = true;
    canvas.hidden = false;
    var accent = getComputedStyle(card).getPropertyValue("--accent").trim() || "#58a6ff";
    if (charts[slug]) charts[slug].destroy();
    var ctx = canvas.getContext("2d");
    var gradient = ctx.createLinearGradient(0, 0, 0, 76);
    gradient.addColorStop(0, accent + "55");
    gradient.addColorStop(1, accent + "00");
    charts[slug] = new Chart(ctx, {
      type: "line",
      data: {
        datasets: [{
          data: points,
          borderColor: accent,
          borderWidth: 1.6,
          backgroundColor: gradient,
          fill: true,
          pointRadius: 0,
          pointHitRadius: 0,
          tension: 0.28
        }]
      },
      options: {
        animation: false,
        responsive: true,
        maintainAspectRatio: false,
        parsing: false,
        interaction: { intersect: false, mode: "nearest" },
        plugins: {
          legend: { display: false },
          tooltip: { enabled: false }
        },
        scales: {
          x: { type: "linear", display: false },
          y: { display: false }
        }
      }
    });
  }

  function loadCard(exchange) {
    var card = document.querySelector('.market-card[data-slug="' + exchange.slug + '"]');
    if (!card) return;
    var errorNode = card.querySelector("[data-error]");
    if (errorNode) errorNode.hidden = true;
    fetch("/exchanges/api/" + encodeURIComponent(exchange.slug) + "/data?timeframe=1D&limit=1", {
      headers: { Accept: "application/json" },
      cache: "no-store"
    })
      .then(function (response) {
        return response.json().then(function (body) {
          if (!response.ok) throw new Error(body.error || ("HTTP " + response.status));
          return body;
        });
      })
      .then(function (body) {
        var summary = body.summary || {};
        setText(card, "[data-price]", fmtMoney(summary.price));
        setChange(card.querySelector("[data-change]"), summary.change_24h);
        setText(card, "[data-liquidity]", summary.liquidity_usd ? fmtCompact(summary.liquidity_usd) : "—");
        setText(card, "[data-volume]", summary.volume_24h ? fmtCompact(summary.volume_24h) : "—");
        setText(card, "[data-pool]", shortAddress(summary.pool || exchange.pool));
        drawSpark(card, exchange.slug, (body.ohlcv && body.ohlcv.rows) || []);
      })
      .catch(function (error) {
        if (errorNode) {
          errorNode.hidden = false;
          errorNode.textContent = error.message || "Market data unavailable";
        }
        var empty = card.querySelector("[data-spark-empty]");
        if (empty) empty.textContent = "Market data unavailable";
      });
  }

  markets.forEach(loadCard);
  if (markets.length) {
    window.setInterval(function () { markets.forEach(loadCard); }, 30000);
  }
})();
