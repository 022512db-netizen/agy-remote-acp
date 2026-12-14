/* Antigravity Remote ACP — Usage Analytics View (Zero Dependencies) */
(function () {
  "use strict";

  const PALETTE = [
    "#10b981", // emerald
    "#0ea5e9", // sky
    "#f59e0b", // amber
    "#6366f1", // indigo
    "#ec4899", // pink
    "#14b8a6", // teal
    "#8b5cf6", // violet
    "#f97316", // orange
  ];

  const CSS = `
    .view-switch {
      display: inline-flex;
      align-items: center;
      gap: 2px;
      padding: 2px;
      border-radius: 9px;
      background: var(--surface-subtle);
      border: 1px solid var(--border);
      margin-left: 6px;
      flex-shrink: 0;
    }
    .view-switch-btn {
      border: none;
      background: transparent;
      color: var(--text-secondary);
      padding: 4px 11px;
      border-radius: 7px;
      font-size: 12px;
      font-weight: 500;
      font-family: var(--sans);
      cursor: pointer;
      white-space: nowrap;
      transition: background 0.12s, color 0.12s;
    }
    .view-switch-btn:hover { color: var(--text); }
    .view-switch-btn.active {
      background: var(--surface);
      color: var(--text);
      font-weight: 600;
      box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
    }

    .usage-layout {
      --u-muted: var(--text-muted);
      --u-sec: var(--text-secondary);
      max-width: 1440px;
      margin: 0 auto;
      padding: 16px 18px 40px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    [data-theme="dark"] .usage-layout {
      --u-muted: #a2afc4;
      --u-sec: #c9d3e4;
    }
    .u-toolbar {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .u-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
    }
    .u-row-left, .u-row-right {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }
    .u-seg {
      display: inline-flex;
      align-items: center;
      gap: 2px;
      padding: 2px;
      border-radius: 8px;
      background: var(--surface-subtle);
      border: 1px solid var(--border);
    }
    .u-seg-btn {
      border: none;
      background: transparent;
      color: var(--u-sec);
      padding: 4px 10px;
      border-radius: 6px;
      font-size: 12px;
      font-weight: 500;
      font-family: var(--sans);
      cursor: pointer;
      white-space: nowrap;
    }
    .u-seg-btn:hover { color: var(--text); }
    .u-seg-btn.active {
      background: var(--surface);
      color: var(--text);
      font-weight: 600;
      box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
    }
    .u-select, .u-search {
      height: 30px;
      padding: 0 10px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font-size: 12px;
      font-family: var(--sans);
      outline: none;
    }
    .u-select:focus, .u-search:focus { border-color: var(--accent); }
    .u-search { width: 220px; }
    .u-date-chip {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 3px 9px;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--accent);
      font-size: 12px;
      font-weight: 600;
      font-family: var(--mono);
    }
    .u-date-chip button {
      border: none;
      background: transparent;
      color: inherit;
      cursor: pointer;
      font-size: 13px;
      padding: 0;
      line-height: 1;
    }
    .u-cost-headline {
      font-size: 13px;
      color: var(--u-sec);
      font-variant-numeric: tabular-nums;
      display: inline-flex;
      align-items: center;
      gap: 5px;
    }
    .u-cost-headline strong {
      font-size: 15px;
      font-weight: 700;
      color: var(--text);
    }
    .u-note {
      font-size: 11.5px;
      color: var(--u-muted);
      margin: -4px 0 0 2px;
    }

    /* 5-Column KPI Card */
    .u-kpi-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      overflow: hidden;
    }
    .u-kpi-cell {
      padding: 15px 18px;
      border-right: 1px solid var(--border);
      min-width: 0;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .u-kpi-cell:last-child { border-right: none; }
    .u-kpi-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
    }
    .u-kpi-label {
      font-size: 12px;
      color: var(--u-muted);
      font-weight: 500;
    }
    .u-kpi-tag {
      font-size: 11px;
      color: var(--u-muted);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }
    .u-kpi-val {
      font-size: 24px;
      font-weight: 700;
      letter-spacing: -0.02em;
      color: var(--text);
      font-variant-numeric: tabular-nums;
      line-height: 1.22;
      display: flex;
      align-items: baseline;
      gap: 5px;
      flex-wrap: nowrap;
      white-space: nowrap;
    }
    .u-kpi-val.money { color: var(--ok); }
    .u-kpi-val .u-kpi-unit {
      font-size: 13px;
      font-weight: 500;
      color: var(--u-sec);
    }
    .u-kpi-sub {
      font-size: 11.5px;
      color: var(--u-sec);
      font-variant-numeric: tabular-nums;
      line-height: 1.5;
      display: flex;
      flex-wrap: wrap;
      gap: 2px 10px;
    }
    .u-nowrap { white-space: nowrap; }
    .u-hit-bar {
      margin-top: 6px;
      height: 5px;
      border-radius: 999px;
      background: var(--surface-subtle);
      overflow: hidden;
    }
    .u-hit-fill {
      height: 100%;
      border-radius: 999px;
      background: var(--ok);
      transition: width 0.25s ease;
    }

    /* Generic Card */
    .u-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
      overflow: hidden;
    }
    .u-card-head {
      padding: 11px 16px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
    }
    .u-card-title {
      font-size: 13.5px;
      font-weight: 600;
      color: var(--text);
    }
    .u-card-sub {
      font-size: 11.5px;
      color: var(--u-muted);
      margin-left: 8px;
      font-weight: 400;
    }
    .u-chart-ctrl-bar {
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }

    /* Chart + Breakdown Split */
    .u-chart-split {
      display: grid;
      grid-template-columns: minmax(0, 1.65fr) minmax(290px, 0.95fr);
      gap: 0;
    }
    .u-chart-pane {
      padding: 14px 16px 12px;
      position: relative;
      min-width: 0;
    }
    .u-chart-svg {
      display: block;
      width: 100%;
      height: 248px;
      overflow: visible;
    }
    .u-tooltip {
      position: fixed;
      z-index: 999;
      pointer-events: none;
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 10px;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.22);
      padding: 9px 12px;
      font-size: 12px;
      line-height: 1.5;
      min-width: 175px;
      max-width: 300px;
      display: none;
    }
    .u-tooltip-title {
      font-weight: 700;
      margin-bottom: 4px;
      font-family: var(--mono);
      font-size: 11.5px;
      color: var(--text);
    }
    .u-tooltip-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      font-variant-numeric: tabular-nums;
      color: var(--u-sec);
    }
    .u-tooltip-row strong { color: var(--text); font-weight: 600; }

    .u-rank-pane {
      border-left: 1px solid var(--border);
      padding: 12px 16px;
      max-height: 274px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .u-rank-item {
      cursor: pointer;
      padding: 6px 8px;
      border-radius: 8px;
      transition: background 0.12s;
    }
    .u-rank-item:hover { background: var(--surface-subtle); }
    .u-rank-item.selected {
      background: var(--accent-soft);
      outline: 1px solid var(--accent);
    }
    .u-rank-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 12.5px;
      font-weight: 600;
      color: var(--text);
    }
    .u-rank-name {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      font-family: var(--mono);
    }
    .u-swatch {
      width: 8px;
      height: 8px;
      border-radius: 3px;
      flex-shrink: 0;
    }
    .u-rank-val {
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
      font-weight: 700;
    }
    .u-rank-meta {
      font-size: 11.5px;
      color: var(--u-muted);
      margin-top: 3px;
      font-variant-numeric: tabular-nums;
      line-height: 1.45;
      display: flex;
      flex-wrap: wrap;
      gap: 1px 9px;
    }
    .u-rank-bar {
      margin-top: 5px;
      height: 3px;
      border-radius: 999px;
      background: var(--surface-subtle);
      overflow: hidden;
    }
    .u-rank-bar-fill {
      height: 100%;
      border-radius: 999px;
    }

    /* Tables (Model Speed & Request Details) */
    .u-table-wrap {
      width: 100%;
      overflow-x: auto;
    }
    .u-table {
      width: 100%;
      border-collapse: collapse;
      font-size: 12.5px;
      font-variant-numeric: tabular-nums;
    }
    .u-table th {
      text-align: left;
      padding: 9px 14px;
      font-size: 11.5px;
      font-weight: 600;
      color: var(--u-muted);
      border-bottom: 1px solid var(--border);
      white-space: nowrap;
      user-select: none;
    }
    .u-table th.num, .u-table td.num { text-align: right; }
    .u-table th.sortable { cursor: pointer; }
    .u-table th.sortable:hover { color: var(--text); }
    .u-table td {
      padding: 8px 14px;
      border-bottom: 1px solid var(--border);
      color: var(--text);
      white-space: nowrap;
    }
    .u-table tbody tr:last-child td { border-bottom: none; }
    .u-table tbody tr:hover { background: var(--surface-subtle); }
    .u-speed-table td:first-child, .u-speed-table th:first-child { width: 28%; }
    .u-mono { font-family: var(--mono); font-size: 12px; }
    .u-muted { color: var(--u-muted); }
    .u-sec { color: var(--u-sec); }
    .u-money { color: var(--ok); font-weight: 600; font-family: var(--mono); }
    .u-fast { color: var(--ok); }
    .u-mid { color: var(--warn); }
    .u-slow { color: var(--err); }
    .u-title-cell {
      max-width: 260px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      color: var(--u-sec);
    }
    .u-node-tag {
      display: inline-flex;
      align-items: center;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      background: var(--surface-subtle);
      color: var(--u-sec);
    }
    .u-node-tag.kr { background: rgba(13, 148, 136, 0.13); color: #0f766e; }
    .u-node-tag.tw { background: var(--tw-soft); color: var(--tw); }
    [data-theme="dark"] .u-node-tag.kr { background: var(--kr-soft); color: var(--kr); }
    .u-status-ok { color: var(--ok); font-weight: 600; font-size: 12px; }
    .u-status-err { color: var(--err); font-weight: 600; font-size: 12px; }
    .u-more-wrap {
      padding: 12px;
      text-align: center;
      border-top: 1px solid var(--border);
    }

    /* Heatmap */
    .u-hm-body {
      padding: 14px 16px 14px;
      overflow-x: auto;
    }
    .u-hm-svg {
      display: block;
    }
    .u-hm-cell { cursor: pointer; }
    .u-hm-cell:hover { stroke: var(--text); stroke-width: 1.2; }
    .u-hm-cell.active-day { stroke: var(--accent); stroke-width: 1.8; }
    .u-hm-legend {
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 5px;
      margin-top: 8px;
      font-size: 11.5px;
      color: var(--u-muted);
    }
    .u-hm-swatch {
      width: 11px;
      height: 11px;
      border-radius: 2.5px;
      display: inline-block;
    }

    .u-empty {
      padding: 36px 20px;
      text-align: center;
      color: var(--u-muted);
      font-size: 13px;
    }

    @media (max-width: 1080px) {
      .u-kpi-card { grid-template-columns: repeat(3, minmax(0, 1fr)); }
      .u-kpi-cell { border-bottom: 1px solid var(--border); }
      .u-chart-split { grid-template-columns: 1fr; }
      .u-rank-pane {
        border-left: none;
        border-top: 1px solid var(--border);
        max-height: 240px;
      }
    }
    @media (max-width: 680px) {
      .usage-layout { padding: 10px 10px 28px; gap: 10px; }
      .u-toolbar { gap: 8px; }
      .u-row { gap: 6px; }
      .u-row-left, .u-row-right { width: 100%; gap: 6px; }
      .u-select { flex: 1 1 0; min-width: 0; }
      .u-search { flex: 1 1 0; width: auto; min-width: 0; }
      .u-kpi-card { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .u-kpi-cell { padding: 11px 12px; }
      .u-kpi-cell:nth-child(even) { border-right: none; }
      .u-kpi-cell:last-child { grid-column: 1 / -1; border-right: none; border-bottom: none; }
      .u-kpi-val { font-size: 19px; }
      .u-card-head { padding: 10px 12px; gap: 8px; }
      .u-card-head .u-row-left, .u-card-head .u-row-right { width: auto; }
      .u-chart-ctrl-bar { width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 6px; }
      .view-switch { margin-left: 0; }
    }
  `;

  function injectStyles() {
    if (document.getElementById("agy-usage-styles")) return;
    const style = document.createElement("style");
    style.id = "agy-usage-styles";
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtTokens(n) {
    const v = Number(n || 0);
    if (v >= 1e9) return (v / 1e9).toFixed(2).replace(/\.?0+$/, "") + "B";
    if (v >= 1e6) return (v >= 1e7 ? (v / 1e6).toFixed(0) : (v / 1e6).toFixed(1).replace(/\.0$/, "")) + "M";
    if (v >= 1e3) return (v >= 1e5 ? (v / 1e3).toFixed(0) : (v / 1e3).toFixed(1).replace(/\.0$/, "")) + "K";
    return String(Math.round(v));
  }

  function fmtCount(n) {
    const v = Number(n || 0);
    if (v >= 1e6) return (v / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
    if (v >= 1e3) return (v / 1e3).toFixed(1).replace(/\.0$/, "") + "K";
    return String(Math.round(v));
  }

  function fmtMoney(usd, currency, rate, small) {
    const val = currency === "USD" ? Number(usd || 0) : Number(usd || 0) * (rate || 7.25);
    const sym = currency === "USD" ? "$" : "¥";
    if (small) {
      if (val > 0 && val < 0.001) return sym + val.toFixed(4);
      if (val < 1) return sym + val.toFixed(3);
      return sym + val.toFixed(2);
    }
    return sym + val.toFixed(2);
  }

  function fmtMs(ms) {
    const v = Number(ms || 0);
    if (!v || v <= 0) return "—";
    if (v < 1000) return Math.round(v) + " 毫秒";
    if (v < 60000) return (v / 1000).toFixed(1) + " 秒";
    const m = Math.floor(v / 60000);
    const s = Math.round((v % 60000) / 1000);
    return `${m}分${s}秒`;
  }

  function fmtShare(pct, hasPositiveVal) {
    const v = Number(pct || 0);
    if (hasPositiveVal && v < 0.1) return "<0.1%";
    return v === 0 ? "0%" : v.toFixed(1).replace(/\.0$/, "") + "%";
  }

  function fmtSuccessRate(rateVal, errCount) {
    const v = Number(rateVal == null ? 100 : rateVal);
    if (errCount > 0 && Number(v.toFixed(1)) >= 100) return "99.9%";
    return v.toFixed(1) + "%";
  }

  function fmtTimeRow(ts, sameDay) {
    if (!ts) return "—";
    const d = new Date(ts * 1000);
    const p2 = (x) => String(x).padStart(2, "0");
    const t = `${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`;
    if (sameDay) return t;
    return `${p2(d.getMonth() + 1)}-${p2(d.getDate())} ${p2(d.getHours())}:${p2(d.getMinutes())}`;
  }

  function niceMax(rawMax) {
    if (!rawMax || rawMax <= 0) return 4;
    const rawStep = rawMax / 4;
    const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
    const norm = rawStep / mag;
    let niceStep;
    if (norm <= 1) niceStep = 1 * mag;
    else if (norm <= 2) niceStep = 2 * mag;
    else if (norm <= 2.5) niceStep = 2.5 * mag;
    else if (norm <= 5) niceStep = 5 * mag;
    else niceStep = 10 * mag;
    return niceStep * 4;
  }

  function colorForKey(key, map) {
    if (!map[key]) {
      const idx = Object.keys(map).length % PALETTE.length;
      map[key] = PALETTE[idx];
    }
    return map[key];
  }

  function safeStorageGet(key, fallback) {
    try {
      const v = window.localStorage.getItem(key);
      return v == null ? fallback : v;
    } catch (_) {
      return fallback;
    }
  }

  function safeStorageSet(key, val) {
    try {
      window.localStorage.setItem(key, val);
    } catch (_) {}
  }

  function createController(containerEl, opts) {
    injectStyles();
    const apiBase = (opts && opts.apiBase) || "";
    const onUnauthorized = (opts && opts.onUnauthorized) || function () {};
    const getAuthHeaders = (opts && opts.getAuthHeaders) || function () { return {}; };
    const embedMode = Boolean(opts && opts.embedMode);
    const copyTextFn = (opts && opts.copyText) || null;

    const state = {
      range: "today",
      node: "all",
      model: "all",
      status: "all",
      q: "",
      dateFilter: "",
      metric: "tokens",
      chartType: "bar",
      groupBy: "model",
      hmMetric: "tokens",
      currency: safeStorageGet("agy_usage_currency", "CNY") || "CNY",
      sortCol: "avg_tps",
      sortDir: "desc",
      limit: 80,
      offset: 0,
      data: null,
      records: [],
      loading: false,
      loadedOnce: false,
      colorMap: {},
      searchTimer: null,
      chartWidth: 0,
      hmWidth: 0,
    };

    let tooltipEl = document.getElementById("agyUsageTooltip");
    if (!tooltipEl) {
      tooltipEl = document.createElement("div");
      tooltipEl.id = "agyUsageTooltip";
      tooltipEl.className = "u-tooltip";
      document.body.appendChild(tooltipEl);
    }

    let resizeTimer = null;
    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(() => {
        if (!state.data || containerEl.classList.contains("hidden")) return;
        const cp = containerEl.querySelector(".u-chart-pane");
        const cw = cp ? Math.floor(cp.clientWidth - 32) : 0;
        if (cw > 120 && Math.abs(cw - state.chartWidth) >= 16) {
          clearTimeout(resizeTimer);
          resizeTimer = setTimeout(() => {
            state.chartWidth = cw;
            updateChartOnly();
          }, 80);
        }
      });
      ro.observe(containerEl);
    }

    function showTooltip(evt, html) {
      tooltipEl.innerHTML = html;
      tooltipEl.style.display = "block";
      const pad = 14;
      let x = evt.clientX + 14;
      let y = evt.clientY - 10;
      const rect = tooltipEl.getBoundingClientRect();
      if (x + rect.width + pad > window.innerWidth) x = Math.max(pad, evt.clientX - rect.width - 14);
      if (y + rect.height + pad > window.innerHeight) y = Math.max(pad, window.innerHeight - rect.height - pad);
      tooltipEl.style.left = x + "px";
      tooltipEl.style.top = y + "px";
    }
    function hideTooltip() {
      tooltipEl.style.display = "none";
    }

    function buildQueryParams(extra) {
      const p = new URLSearchParams();
      p.set("range", state.range);
      p.set("tz", String(new Date().getTimezoneOffset()));
      if (state.node && state.node !== "all") p.set("node", state.node);
      if (state.model && state.model !== "all") p.set("model", state.model);
      if (state.status && state.status !== "all") p.set("status", state.status);
      if (state.q.trim()) p.set("q", state.q.trim());
      if (state.dateFilter) p.set("date", state.dateFilter);
      p.set("limit", String((extra && extra.limit) || state.limit));
      p.set("offset", String((extra && extra.offset != null) ? extra.offset : state.offset));
      if (extra && extra.exportCsv) p.set("export", "csv");
      return p.toString();
    }

    async function load(append) {
      if (state.loading) return;
      state.loading = true;
      if (!append) state.offset = 0;
      updateRefreshBtnState(true);
      try {
        const url = `${apiBase}/api/usage?${buildQueryParams({ offset: state.offset })}`;
        const r = await fetch(url, { cache: "no-store", headers: getAuthHeaders() });
        if (r.status === 401) {
          onUnauthorized();
          return;
        }
        if (!r.ok) throw new Error("HTTP " + r.status);
        const payload = await r.json();
        state.data = payload;
        state.loadedOnce = true;
        if (append) {
          state.records = state.records.concat(payload.records || []);
        } else {
          state.records = payload.records || [];
        }
        (payload.models || []).forEach((m) => colorForKey("m:" + m, state.colorMap));
        (payload.nodes || []).forEach((n) => colorForKey("n:" + n.id, state.colorMap));
        render();
      } catch (err) {
        if (!state.data) {
          containerEl.innerHTML = `<div class="u-card"><div class="u-empty">加载用量数据失败，请点击重试。</div></div>`;
        }
      } finally {
        state.loading = false;
        updateRefreshBtnState(false);
      }
    }

    function updateRefreshBtnState(busy) {
      const btn = containerEl.querySelector("#uRefreshBtn");
      if (btn) {
        btn.disabled = busy;
        btn.textContent = busy ? "刷新中…" : "刷新";
      }
    }

    function metricValueFromObj(obj, metric, rate) {
      if (!obj) return 0;
      switch (metric) {
        case "cost":
          return state.currency === "USD" ? Number(obj.cost_usd || 0) : Number(obj.cost_usd || 0) * rate;
        case "requests":
          return Number(obj.requests || 0);
        case "tps":
          return Number(obj.avg_tps || 0);
        case "ttft":
          return Number(obj.median_ttft_ms || 0) / 1000;
        case "hit":
          return Number(obj.cache_hit_rate || 0);
        default:
          return Number(obj.total_tokens || 0);
      }
    }

    function fmtMetricVal(val, metric) {
      const sym = state.currency === "USD" ? "$" : "¥";
      switch (metric) {
        case "cost":
          return sym + Number(val || 0).toFixed(val > 0 && val < 1 ? 3 : 2);
        case "requests":
          return fmtCount(val);
        case "tps":
          return val > 0 ? Math.round(val) + " tok/s" : "0";
        case "ttft":
          return val > 0 ? Number(val).toFixed(1) + "s" : "0s";
        case "hit":
          return Number(val || 0).toFixed(1) + "%";
        default:
          return fmtTokens(val);
      }
    }

    function fmtAxisTick(val, metric) {
      const sym = state.currency === "USD" ? "$" : "¥";
      if (val === 0) return "0";
      switch (metric) {
        case "cost":
          return sym + (val >= 10 ? Math.round(val) : val.toFixed(1).replace(/\.0$/, ""));
        case "requests":
          return fmtCount(val);
        case "tps":
          return String(Math.round(val));
        case "ttft":
          return val.toFixed(1).replace(/\.0$/, "") + "s";
        case "hit":
          return Math.round(val) + "%";
        default:
          return fmtTokens(val);
      }
    }

    function renderChartSvg(d, containerW) {
      const series = d.series || [];
      const rate = d.usd_cny_rate || 7.25;
      const metric = state.metric;
      const isStackable = metric === "tokens" || metric === "cost" || metric === "requests";
      const useNodeGroup = state.groupBy === "node" && (d.nodes || []).length > 1;
      const groupList = useNodeGroup ? (d.by_node || []) : (d.by_model || []);
      const groupKeys = groupList.map((g) => g.key);
      const colorPrefix = useNodeGroup ? "n:" : "m:";

      // Use real pixel width so SVG text/circles NEVER stretch or distort!
      const W = Math.max(300, Math.round(containerW || state.chartWidth || 840));
      const H = 248;
      const padL = 52;
      const padR = 24;
      const padT = 16;
      const padB = 30;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;

      const vals = series.map((b) => metricValueFromObj(b, metric, rate));
      const rawMax = Math.max(0, ...vals);
      const maxVal = metric === "hit" ? 100 : niceMax(rawMax * 1.08);

      const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => maxVal * t);
      const isDark = document.documentElement.getAttribute("data-theme") === "dark";
      const axisTextColor = isDark ? "#98a4b8" : "#6b7280";

      let svg = `<svg class="u-chart-svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`;
      let defs = "";

      // Grid lines & Y axis labels
      for (const tv of ticks) {
        const y = padT + plotH - (tv / maxVal) * plotH;
        svg += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="var(--border)" stroke-width="1" stroke-dasharray="${tv === 0 ? "" : "3 3"}" />`;
        svg += `<text x="${padL - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="${axisTextColor}" font-size="11" font-family="var(--mono)">${esc(fmtAxisTick(tv, metric))}</text>`;
      }

      const n = Math.max(1, series.length);
      const stepX = plotW / n;

      if (state.chartType === "line") {
        const lineColor = isDark ? "#60a5fa" : "#2563eb";
        const pts = series.map((b, i) => {
          const v = vals[i];
          const cx = n === 1 ? padL + plotW / 2 : padL + (i + 0.5) * stepX;
          const cy = padT + plotH - (v / maxVal) * plotH;
          return { cx, cy, v, b };
        });
        if (pts.length > 0) {
          defs += `<linearGradient id="uAreaGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${lineColor}" stop-opacity="0.24"/><stop offset="100%" stop-color="${lineColor}" stop-opacity="0.02"/></linearGradient>`;
          const linePath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.cx.toFixed(1)},${p.cy.toFixed(1)}`).join(" ");
          const areaPath = `${linePath} L${pts[pts.length - 1].cx.toFixed(1)},${(padT + plotH).toFixed(1)} L${pts[0].cx.toFixed(1)},${(padT + plotH).toFixed(1)} Z`;
          svg += `<defs>${defs}</defs>`;
          svg += `<path d="${areaPath}" fill="url(#uAreaGrad)" />`;
          svg += `<path d="${linePath}" fill="none" stroke="${lineColor}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" />`;
          pts.forEach((p, idx) => {
            if (p.v > 0) {
              svg += `<circle cx="${p.cx.toFixed(1)}" cy="${p.cy.toFixed(1)}" r="3.6" fill="${lineColor}" stroke="var(--surface)" stroke-width="1.6" />`;
            }
            svg += `<rect class="u-bar-hit" data-idx="${idx}" x="${(padL + idx * stepX).toFixed(1)}" y="${padT}" width="${stepX.toFixed(1)}" height="${plotH}" fill="transparent" style="cursor:pointer;" />`;
          });
        }
      } else {
        const barW = Math.max(5, Math.min(30, stepX * 0.58));
        let barsSvg = "";
        series.forEach((b, idx) => {
          const bx = padL + idx * stepX + (stepX - barW) / 2;
          const totalV = vals[idx];
          if (totalV > 0) {
            if (isStackable && groupKeys.length > 0) {
              const mapKey = useNodeGroup
                ? (metric === "tokens" ? "by_node_tokens" : metric === "cost" ? "by_node_cost" : "by_node_requests")
                : (metric === "tokens" ? "by_model_tokens" : metric === "cost" ? "by_model_cost" : "by_model_requests");
              const breakdown = b[mapKey] || {};
              const segs = [];
              let sumSeg = 0;
              groupKeys.forEach((gk) => {
                let gv = Number(breakdown[gk] || 0);
                if (metric === "cost" && state.currency !== "USD") gv *= rate;
                if (gv > 0) {
                  segs.push({ gk, gv });
                  sumSeg += gv;
                }
              });
              const totalH = Math.max(2, (sumSeg / maxVal) * plotH);
              const topY = Math.max(padT, padT + plotH - totalH);
              const clipId = `uBarClip-${idx}`;
              const r = Math.min(3.5, totalH / 2, barW / 2);
              // Single top-rounded clip for the entire stacked column => zero gaps between segments!
              defs += `<clipPath id="${clipId}"><path d="M${bx.toFixed(1)},${(topY + r).toFixed(1)} Q${bx.toFixed(1)},${topY.toFixed(1)} ${(bx + r).toFixed(1)},${topY.toFixed(1)} L${(bx + barW - r).toFixed(1)},${topY.toFixed(1)} Q${(bx + barW).toFixed(1)},${topY.toFixed(1)} ${(bx + barW).toFixed(1)},${(topY + r).toFixed(1)} L${(bx + barW).toFixed(1)},${(padT + plotH).toFixed(1)} L${bx.toFixed(1)},${(padT + plotH).toFixed(1)} Z" /></clipPath>`;
              barsSvg += `<g clip-path="url(#${clipId})">`;
              let yCursor = padT + plotH;
              segs.forEach(({ gk, gv }, sIdx) => {
                const segH = sIdx === segs.length - 1 ? Math.max(1, yCursor - topY) : Math.max(1.5, (gv / maxVal) * plotH);
                yCursor -= segH;
                const col = colorForKey(colorPrefix + gk, state.colorMap);
                barsSvg += `<rect x="${bx.toFixed(1)}" y="${Math.max(topY, yCursor).toFixed(1)}" width="${barW.toFixed(1)}" height="${(segH + 0.5).toFixed(1)}" fill="${col}" />`;
              });
              barsSvg += `</g>`;
            } else {
              const bh = Math.max(2, (totalV / maxVal) * plotH);
              const by = padT + plotH - bh;
              const col = metric === "hit" ? "#10b981" : metric === "ttft" ? "#f59e0b" : "#0ea5e9";
              barsSvg += `<rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="3" fill="${col}" />`;
            }
          }
          barsSvg += `<rect class="u-bar-hit" data-idx="${idx}" x="${(padL + idx * stepX).toFixed(1)}" y="${padT}" width="${stepX.toFixed(1)}" height="${plotH}" fill="transparent" style="cursor:pointer;" />`;
        });
        if (defs) svg += `<defs>${defs}</defs>`;
        svg += barsSvg;
      }

      // X axis labels: strictly spaced by real pixel distance (zero overlap, never drops last item when space permits)
      const minGapPx = 56;
      const labelStep = Math.max(1, Math.ceil(minGapPx / stepX));
      let lastDrawnX = -999;
      series.forEach((b, idx) => {
        const lx = padL + (idx + 0.5) * stepX;
        const isRegular = idx % labelStep === 0;
        const isLast = idx === n - 1;
        if ((isRegular || isLast) && (lx - lastDrawnX >= minGapPx * 0.88)) {
          lastDrawnX = lx;
          svg += `<text x="${lx.toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="${axisTextColor}" font-size="11" font-family="var(--mono)">${esc(b.label)}</text>`;
        }
      });

      svg += `</svg>`;
      return svg;
    }

    function renderHeatmapSvg(d) {
      const hmList = d.heatmap || [];
      const rate = d.usd_cny_rate || 7.25;
      const hmMap = {};
      let maxVal = 0;
      for (const h of hmList) {
        const val = state.hmMetric === "requests" ? h.requests : state.hmMetric === "cost" ? h.cost_usd * (state.currency === "USD" ? 1 : rate) : h.tokens;
        hmMap[h.date] = { raw: h, val };
        if (val > maxVal) maxVal = val;
      }

      const isDark = document.documentElement.getAttribute("data-theme") === "dark";
      const labelColor = isDark ? "#98a4b8" : "#6b7280";
      const shades = isDark
        ? ["#212836", "#313b66", "#4854a8", "#646ee0", "#8b96ff"]
        : ["#ebedf0", "#c7d2fe", "#93a5fd", "#6366f1", "#4338ca"];

      function levelColor(v) {
        if (!v || v <= 0 || maxVal <= 0) return shades[0];
        const ratio = v / maxVal;
        if (ratio <= 0.15) return shades[1];
        if (ratio <= 0.4) return shades[2];
        if (ratio <= 0.72) return shades[3];
        return shades[4];
      }

      const today = new Date();
      today.setHours(0, 0, 0, 0);
      const start = new Date(today);
      start.setDate(start.getDate() - 364);
      const dow = (start.getDay() + 6) % 7;
      start.setDate(start.getDate() - dow);

      // Size cells cleanly to natural container width so labels remain crisp 11px (never scaled up!)
      const availW = Math.max(760, Math.min(1360, (containerEl.clientWidth || 1360) - 68));
      const padL = 34;
      const padT = 20;

      const weeks = [];
      let cur = new Date(start);
      while (cur <= today) {
        const col = [];
        for (let r = 0; r < 7; r++) {
          const dt = new Date(cur);
          dt.setDate(cur.getDate() + r);
          col.push(dt);
        }
        weeks.push(col);
        cur.setDate(cur.getDate() + 7);
      }

      const step = Math.max(14, Math.floor((availW - padL - 6) / Math.max(1, weeks.length)));
      const gap = step >= 20 ? 4 : 3;
      const cell = step - gap;

      const W = padL + weeks.length * step + 6;
      const H = padT + 7 * step + 4;
      let svg = `<svg class="u-hm-svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`;

      // Month labels: mark first column and every column containing day 1 of a month (ensures rightmost month is shown!)
      let lastLabelX = -99;
      weeks.forEach((col, wIdx) => {
        let monthToShow = null;
        if (wIdx === 0) {
          monthToShow = col[0].getMonth() + 1;
        } else {
          const firstDay = col.find((dt) => dt.getDate() === 1 && dt <= today);
          if (firstDay) monthToShow = firstDay.getMonth() + 1;
        }
        if (monthToShow != null) {
          const x = padL + wIdx * step;
          if (x - lastLabelX >= 28) {
            lastLabelX = x;
            svg += `<text x="${x}" y="12" fill="${labelColor}" font-size="11" font-family="var(--sans)">${monthToShow}月</text>`;
          }
        }
      });

      const dayNames = { 0: "周一", 2: "周三", 4: "周五", 6: "周日" };
      Object.keys(dayNames).forEach((k) => {
        const r = Number(k);
        const y = padT + r * step + cell * 0.78;
        svg += `<text x="0" y="${y.toFixed(1)}" fill="${labelColor}" font-size="10.5" font-family="var(--sans)">${dayNames[k]}</text>`;
      });

      const p2 = (x) => String(x).padStart(2, "0");
      weeks.forEach((col, wIdx) => {
        col.forEach((dt, rIdx) => {
          if (dt > today) return;
          const ds = `${dt.getFullYear()}-${p2(dt.getMonth() + 1)}-${p2(dt.getDate())}`;
          const hit = hmMap[ds];
          const fill = levelColor(hit ? hit.val : 0);
          const x = padL + wIdx * step;
          const y = padT + rIdx * step;
          const activeCls = state.dateFilter === ds ? " active-day" : "";
          svg += `<rect class="u-hm-cell${activeCls}" data-date="${ds}" x="${x}" y="${y}" width="${cell}" height="${cell}" rx="3" fill="${fill}" />`;
        });
      });

      svg += `</svg>`;
      svg += `<div class="u-hm-legend"><span>少</span>${shades.map((c) => `<span class="u-hm-swatch" style="background:${c}"></span>`).join("")}<span>多</span></div>`;
      return { svg, hmMap };
    }

    function bindChartTooltips(d) {
      const rate = d.usd_cny_rate || 7.25;
      const useNodeGroup = state.groupBy === "node" && (d.nodes || []).length > 1;
      const groupList = useNodeGroup ? (d.by_node || []) : (d.by_model || []);
      const groupLabelMap = {};
      groupList.forEach((g) => { groupLabelMap[g.key] = g.label; });
      const colorPrefix = useNodeGroup ? "n:" : "m:";
      const series = d.series || [];

      containerEl.querySelectorAll(".u-bar-hit").forEach((rect) => {
        const idx = Number(rect.getAttribute("data-idx"));
        const b = series[idx];
        if (!b) return;
        rect.addEventListener("mousemove", (evt) => {
          const mapKey = useNodeGroup
            ? (state.metric === "cost" ? "by_node_cost" : state.metric === "requests" ? "by_node_requests" : "by_node_tokens")
            : (state.metric === "cost" ? "by_model_cost" : state.metric === "requests" ? "by_model_requests" : "by_model_tokens");
          const bd = b[mapKey] || {};
          const parts = Object.keys(bd)
            .sort((a, z) => (bd[z] || 0) - (bd[a] || 0))
            .slice(0, 5)
            .map((k) => {
              let vv = bd[k];
              if (state.metric === "cost" && state.currency !== "USD") vv *= rate;
              const valStr = state.metric === "cost" ? fmtMetricVal(vv, "cost") : state.metric === "requests" ? fmtCount(vv) + " 次" : fmtTokens(vv);
              return `<div class="u-tooltip-row"><span><span class="u-swatch" style="display:inline-block;margin-right:6px;background:${colorForKey(colorPrefix + k, state.colorMap)}"></span>${esc(groupLabelMap[k] || k)}</span><strong>${esc(valStr)}</strong></div>`;
            }).join("");
          const html = `
            <div class="u-tooltip-title">${esc(b.key)}</div>
            <div class="u-tooltip-row"><span>Token</span><strong>${esc(fmtTokens(b.total_tokens))}</strong></div>
            <div class="u-tooltip-row"><span>请求</span><strong>${b.requests} 次</strong></div>
            <div class="u-tooltip-row"><span>参考费用</span><strong>${esc(fmtMoney(b.cost_usd, state.currency, rate, false))}</strong></div>
            ${b.avg_tps > 0 ? `<div class="u-tooltip-row"><span>速度 / 首字</span><strong>${Math.round(b.avg_tps)} tok/s · ${esc(fmtMs(b.median_ttft_ms))}</strong></div>` : ""}
            ${parts ? `<div style="margin-top:5px;padding-top:5px;border-top:1px solid var(--border);">${parts}</div>` : ""}
          `;
          showTooltip(evt, html);
        });
        rect.addEventListener("mouseleave", hideTooltip);
      });
    }

    function updateChartOnly() {
      const d = state.data;
      if (!d) return;
      const pane = containerEl.querySelector(".u-chart-pane");
      if (!pane || (d.summary && d.summary.requests <= 0)) return;
      const cw = Math.max(300, Math.floor(pane.clientWidth - 32));
      state.chartWidth = cw;
      pane.innerHTML = renderChartSvg(d, cw);
      bindChartTooltips(d);
    }

    function render() {
      const d = state.data;
      if (!d) {
        containerEl.innerHTML = `<div class="u-card"><div class="u-empty">正在加载用量统计…</div></div>`;
        return;
      }

      const sum = d.summary || {};
      const rate = d.usd_cny_rate || 7.25;
      const nodes = d.nodes || [];
      const multiNode = nodes.length > 1;
      const models = d.models || [];

      const speedRows = (d.by_model || []).slice().sort((a, b) => {
        const av = Number(a[state.sortCol] || 0);
        const bv = Number(b[state.sortCol] || 0);
        return state.sortDir === "asc" ? av - bv : bv - av;
      });

      const useNodeGroup = state.groupBy === "node" && multiNode;
      const rankList = useNodeGroup ? (d.by_node || []) : (d.by_model || []);
      const colorPrefix = useNodeGroup ? "n:" : "m:";

      // Estimate initial chart pane width accurately before painting
      const totalW = containerEl.clientWidth || Math.min(1404, window.innerWidth - 36);
      const estChartW = totalW > 1080 ? Math.floor(totalW * 0.61 - 36) : Math.max(300, totalW - 36);
      state.chartWidth = estChartW;

      const hm = renderHeatmapSvg(d);
      const sameDayRows = state.range === "today" || Boolean(state.dateFilter);

      const rangeOptions = [
        ["today", "今天"],
        ["24h", "24 小时"],
        ["7d", "7 天"],
        ["30d", "30 天"],
        ["all", "全部"],
      ];

      const metricOptions = [
        ["tokens", "Token"],
        ["cost", "费用"],
        ["requests", "请求"],
        ["tps", "速度"],
        ["ttft", "首字耗时"],
        ["hit", "命中率"],
      ];

      containerEl.innerHTML = `
        <div class="u-toolbar">
          <div class="u-row">
            <div class="u-row-left">
              <div class="u-seg" role="tablist" aria-label="时间范围">
                ${rangeOptions.map(([k, lbl]) => `<button type="button" class="u-seg-btn${!state.dateFilter && state.range === k ? " active" : ""}" data-range="${k}">${lbl}</button>`).join("")}
              </div>
              ${state.dateFilter ? `<span class="u-date-chip">📅 ${esc(state.dateFilter)} <button type="button" id="uClearDateBtn" title="取消单日筛选">×</button></span>` : ""}
            </div>
            <div class="u-row-right">
              <button type="button" class="btn" id="uRefreshBtn">${state.loading ? "刷新中…" : "刷新"}</button>
              <div class="u-seg" aria-label="货币单位">
                <button type="button" class="u-seg-btn${state.currency === "CNY" ? " active" : ""}" data-cur="CNY">¥</button>
                <button type="button" class="u-seg-btn${state.currency === "USD" ? " active" : ""}" data-cur="USD">$</button>
              </div>
              <span class="u-cost-headline"><strong>${esc(fmtMoney(sum.cost_usd, state.currency, rate, false))}</strong> 参考估算</span>
            </div>
          </div>

          <div class="u-row">
            <div class="u-row-left">
              ${multiNode ? `
                <select class="u-select" id="uNodeSelect" aria-label="按节点筛选">
                  <option value="all"${state.node === "all" ? " selected" : ""}>全部节点</option>
                  ${nodes.map((n) => `<option value="${esc(n.id)}"${state.node === n.id ? " selected" : ""}>${esc(n.label)}</option>`).join("")}
                </select>
              ` : ""}
              <select class="u-select" id="uModelSelect" aria-label="按模型筛选">
                <option value="all"${state.model === "all" ? " selected" : ""}>全部模型</option>
                ${models.map((m) => `<option value="${esc(m)}"${state.model === m ? " selected" : ""}>${esc(m)}</option>`).join("")}
              </select>
              <div class="u-seg" aria-label="状态筛选">
                <button type="button" class="u-seg-btn${state.status === "all" ? " active" : ""}" data-status="all">全部</button>
                <button type="button" class="u-seg-btn${state.status === "ok" ? " active" : ""}" data-status="ok">成功</button>
                <button type="button" class="u-seg-btn${state.status === "error" ? " active" : ""}" data-status="error">失败</button>
              </div>
            </div>
            <div class="u-row-right">
              <input class="u-search" id="uSearchInput" type="search" placeholder="搜索模型、会话、摘要…" value="${esc(state.q)}" />
              <button type="button" class="btn" id="uExportCsvBtn">${embedMode ? "复制 CSV" : "导出 CSV"}</button>
            </div>
          </div>
          <div class="u-note">估算费用按公开 API 单价折算，实际调用走官方 Antigravity 订阅配额。</div>
        </div>

        <section class="u-kpi-card" aria-label="核心用量指标">
          <div class="u-kpi-cell">
            <div class="u-kpi-head"><span class="u-kpi-label">Token</span></div>
            <div class="u-kpi-val">${esc(fmtTokens(sum.total_tokens))}</div>
            <div class="u-kpi-sub">
              <span class="u-nowrap">输入 ${esc(fmtTokens(sum.input_uncached))}</span>
              <span class="u-nowrap">输出 ${esc(fmtTokens(sum.output))}</span>
              <span class="u-nowrap">缓存 ${esc(fmtTokens(sum.cache_read))}</span>
            </div>
          </div>
          <div class="u-kpi-cell">
            <div class="u-kpi-head"><span class="u-kpi-label">请求</span></div>
            <div class="u-kpi-val">${esc(fmtCount(sum.requests))}</div>
            <div class="u-kpi-sub">
              ${sum.err_requests > 0 ? `<span class="u-slow u-nowrap">${sum.err_requests} 失败</span>` : ""}
              <span class="u-nowrap">成功 ${esc(fmtSuccessRate(sum.success_rate, sum.err_requests))}</span>
              <span class="u-nowrap">${sum.sessions || 0} 个会话</span>
            </div>
          </div>
          <div class="u-kpi-cell">
            <div class="u-kpi-head"><span class="u-kpi-label">等效费用</span></div>
            <div class="u-kpi-val money">${esc(fmtMoney(sum.cost_usd, state.currency, rate, false))}</div>
            <div class="u-kpi-sub"><span class="u-nowrap">按公开 API 单价折算</span></div>
          </div>
          <div class="u-kpi-cell">
            <div class="u-kpi-head"><span class="u-kpi-label">缓存命中率</span></div>
            <div class="u-kpi-val">${Number(sum.cache_hit_rate || 0).toFixed(2)}%</div>
            <div class="u-hit-bar"><div class="u-hit-fill" style="width:${Math.min(100, Math.max(0, Number(sum.cache_hit_rate || 0)))}%"></div></div>
          </div>
          <div class="u-kpi-cell">
            <div class="u-kpi-head">
              <span class="u-kpi-label">输出速度</span>
              <span class="u-kpi-tag">${sum.timed_requests || 0} 次计时</span>
            </div>
            <div class="u-kpi-val">${sum.avg_tps > 0 ? `${Math.round(sum.avg_tps)}<span class="u-kpi-unit">token/秒</span>` : "—"}</div>
            <div class="u-kpi-sub">
              <span class="u-nowrap">首字中位 ${esc(fmtMs(sum.median_ttft_ms))}</span>
              <span class="u-nowrap">均耗 ${esc(fmtMs(sum.avg_duration_ms))}</span>
            </div>
          </div>
        </section>

        <section class="u-card">
          <div class="u-card-head">
            <div class="u-row-left">
              <div class="u-seg">
                ${metricOptions.map(([k, lbl]) => `<button type="button" class="u-seg-btn${state.metric === k ? " active" : ""}" data-metric="${k}">${lbl}</button>`).join("")}
              </div>
            </div>
            <div class="u-chart-ctrl-bar">
              <div class="u-seg">
                <button type="button" class="u-seg-btn${state.chartType === "bar" ? " active" : ""}" data-chart="bar" title="柱状图">柱状</button>
                <button type="button" class="u-seg-btn${state.chartType === "line" ? " active" : ""}" data-chart="line" title="折线图">折线</button>
              </div>
              <div class="u-row-right" style="width:auto;">
                <span class="u-muted" style="font-size:12px;">分组</span>
                <div class="u-seg">
                  <button type="button" class="u-seg-btn${!useNodeGroup ? " active" : ""}" data-group="model">模型</button>
                  ${multiNode ? `<button type="button" class="u-seg-btn${useNodeGroup ? " active" : ""}" data-group="node">节点</button>` : ""}
                </div>
              </div>
            </div>
          </div>
          <div class="u-chart-split">
            <div class="u-chart-pane">
              ${sum.requests > 0 ? renderChartSvg(d, estChartW) : `<div class="u-empty">当前筛选范围内暂无用量记录</div>`}
            </div>
            <div class="u-rank-pane">
              ${rankList.length === 0 ? `<div class="u-empty" style="padding:20px;">暂无分组统计</div>` : rankList.map((g) => {
                const col = colorForKey(colorPrefix + g.key, state.colorMap);
                const valNum = metricValueFromObj(g, state.metric, rate);
                const shareRaw = state.metric === "requests" ? g.share_requests : state.metric === "cost" ? g.share_cost : g.share_tokens;
                const shareText = fmtShare(shareRaw, valNum > 0);
                const isSel = (!useNodeGroup && state.model === g.key) || (useNodeGroup && state.node === g.key);
                return `
                  <div class="u-rank-item${isSel ? " selected" : ""}" data-rank-key="${esc(g.key)}" data-rank-kind="${useNodeGroup ? "node" : "model"}">
                    <div class="u-rank-top">
                      <span class="u-rank-name"><span class="u-swatch" style="background:${col}"></span>${esc(g.label)}</span>
                      <span class="u-rank-val">${esc(fmtMetricVal(valNum, state.metric))}</span>
                    </div>
                    <div class="u-rank-meta">
                      <span class="u-nowrap">${g.requests} 个请求</span>
                      <span class="u-nowrap">${esc(fmtMoney(g.cost_usd, state.currency, rate, false))}</span>
                      <span class="u-nowrap">${g.avg_tps > 0 ? Math.round(g.avg_tps) + " token/秒" : "—"}</span>
                      <span class="u-nowrap">首字 ${esc(fmtMs(g.median_ttft_ms))}</span>
                      <span class="u-nowrap">命中率 ${Number(g.cache_hit_rate || 0).toFixed(1)}%</span>
                      <span class="u-nowrap">${shareText}</span>
                    </div>
                    <div class="u-rank-bar"><div class="u-rank-bar-fill" style="width:${Math.min(100, Math.max(2, Number(shareRaw || 0)))}%;background:${col}"></div></div>
                  </div>
                `;
              }).join("")}
            </div>
          </div>
        </section>

        <section class="u-card">
          <div class="u-card-head">
            <div><span class="u-card-title">模型速度</span><span class="u-card-sub">按实际生成阶段输出速度统计</span></div>
          </div>
          <div class="u-table-wrap">
            ${speedRows.length === 0 ? `<div class="u-empty">暂无模型速度数据</div>` : `
              <table class="u-table u-speed-table">
                <thead>
                  <tr>
                    <th>模型</th>
                    <th class="num sortable" data-sort="avg_tps">速度 ${state.sortCol === "avg_tps" ? (state.sortDir === "desc" ? "↓" : "↑") : ""}</th>
                    <th class="num sortable" data-sort="median_ttft_ms">首字耗时 ${state.sortCol === "median_ttft_ms" ? (state.sortDir === "desc" ? "↓" : "↑") : ""}</th>
                    <th class="num sortable" data-sort="cache_hit_rate">缓存命中率 ${state.sortCol === "cache_hit_rate" ? (state.sortDir === "desc" ? "↓" : "↑") : ""}</th>
                    <th class="num sortable" data-sort="total_tokens">总 Token ${state.sortCol === "total_tokens" ? (state.sortDir === "desc" ? "↓" : "↑") : ""}</th>
                    <th class="num sortable" data-sort="requests">请求 ${state.sortCol === "requests" ? (state.sortDir === "desc" ? "↓" : "↑") : ""}</th>
                  </tr>
                </thead>
                <tbody>
                  ${speedRows.map((m) => `
                    <tr>
                      <td class="u-mono" style="font-weight:600;">
                        <span class="u-swatch" style="display:inline-block;margin-right:8px;vertical-align:middle;background:${colorForKey("m:" + m.key, state.colorMap)}"></span>${esc(m.label)}
                      </td>
                      <td class="num" style="font-weight:600;">${m.avg_tps > 0 ? Math.round(m.avg_tps) + " token/秒" : "—"}</td>
                      <td class="num">${esc(fmtMs(m.median_ttft_ms))}</td>
                      <td class="num">${Number(m.cache_hit_rate || 0).toFixed(1)}%</td>
                      <td class="num">${esc(fmtTokens(m.total_tokens))}</td>
                      <td class="num u-sec">${m.requests}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            `}
          </div>
        </section>

        <section class="u-card">
          <div class="u-card-head">
            <div><span class="u-card-title">用量热力图</span><span class="u-card-sub">最近 52 周的每日用量（点击日期下钻当天明细）</span></div>
            <div class="u-seg">
              <button type="button" class="u-seg-btn${state.hmMetric === "tokens" ? " active" : ""}" data-hm="tokens">Token</button>
              <button type="button" class="u-seg-btn${state.hmMetric === "requests" ? " active" : ""}" data-hm="requests">请求</button>
              <button type="button" class="u-seg-btn${state.hmMetric === "cost" ? " active" : ""}" data-hm="cost">费用</button>
            </div>
          </div>
          <div class="u-hm-body">${hm.svg}</div>
        </section>

        <section class="u-card">
          <div class="u-card-head">
            <div><span class="u-card-title">请求明细</span><span class="u-card-sub">共 ${Number(d.total_matched || 0).toLocaleString()} 条匹配记录</span></div>
          </div>
          <div class="u-table-wrap">
            ${state.records.length === 0 ? `<div class="u-empty">暂无匹配的请求记录</div>` : `
              <table class="u-table">
                <thead>
                  <tr>
                    <th>时间</th>
                    ${multiNode ? `<th>节点</th>` : ""}
                    <th>会话摘要</th>
                    <th>模型</th>
                    <th class="num">总输入</th>
                    <th class="num">输出</th>
                    <th class="num">缓存命中</th>
                    <th class="num">参考费用</th>
                    <th class="num">首字</th>
                    <th class="num">总耗时</th>
                    <th class="num">速度</th>
                    <th class="num">状态</th>
                  </tr>
                </thead>
                <tbody>
                  ${state.records.map((r) => {
                    const durCls = r.duration_ms > 20000 ? "u-slow" : r.duration_ms > 8000 ? "u-mid" : "u-fast";
                    const outTip = r.thinking > 0 ? `思考 ${r.thinking} + 正文 ${r.response}` : "";
                    const nodeCls = r.node === "kr" ? "kr" : r.node === "tw" ? "tw" : "";
                    return `
                      <tr>
                        <td class="u-mono u-sec">${esc(fmtTimeRow(r.ts, sameDayRows))}</td>
                        ${multiNode ? `<td><span class="u-node-tag ${nodeCls}">${esc(r.node_label || r.node)}</span></td>` : ""}
                        <td class="u-title-cell" title="${esc((r.title || r.cascade_id) + (r.cascade_id ? " (" + r.cascade_id.slice(0, 8) + ")" : ""))}">${esc(r.title || ("会话 " + String(r.cascade_id || "").slice(0, 8)))}</td>
                        <td class="u-mono">${esc(r.model)}</td>
                        <td class="num u-mono" title="新增 ${r.input_uncached} + 缓存 ${r.cache_read}">${esc(fmtTokens(r.input_total))}</td>
                        <td class="num u-mono" title="${esc(outTip)}">${esc(fmtTokens(r.output))}</td>
                        <td class="num u-mono u-sec">${Number(r.cache_hit_rate || 0).toFixed(2)}%</td>
                        <td class="num u-money">${esc(fmtMoney(r.cost_usd, state.currency, rate, true))}</td>
                        <td class="num u-mono u-sec">${esc(fmtMs(r.ttft_ms))}</td>
                        <td class="num u-mono ${durCls}">${esc(fmtMs(r.duration_ms))}</td>
                        <td class="num u-mono">${r.tps > 0 ? Math.round(r.tps) + " token/秒" : "—"}</td>
                        <td class="num">${r.status === "ok" ? `<span class="u-status-ok">● 成功</span>` : `<span class="u-status-err">● 失败</span>`}</td>
                      </tr>
                    `;
                  }).join("")}
                </tbody>
              </table>
            `}
          </div>
          ${state.records.length < (d.total_matched || 0) ? `
            <div class="u-more-wrap">
              <button type="button" class="btn" id="uLoadMoreBtn">加载更多（已显示 ${state.records.length} / ${d.total_matched}）</button>
            </div>
          ` : ""}
        </section>
      `;

      // Measure real rendered chart pane width immediately so SVG is 1:1 exact pixel aspect ratio
      const pane = containerEl.querySelector(".u-chart-pane");
      if (pane && sum.requests > 0) {
        const realW = Math.max(300, Math.floor(pane.clientWidth - 32));
        if (Math.abs(realW - estChartW) > 6) {
          state.chartWidth = realW;
          pane.innerHTML = renderChartSvg(d, realW);
        }
      }

      bindEvents(d, hm.hmMap);
    }

    function bindEvents(d, hmMap) {
      const rate = d.usd_cny_rate || 7.25;

      containerEl.querySelectorAll("[data-range]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.range = btn.getAttribute("data-range");
          state.dateFilter = "";
          load(false);
        });
      });

      const clearDate = containerEl.querySelector("#uClearDateBtn");
      if (clearDate) {
        clearDate.addEventListener("click", () => {
          state.dateFilter = "";
          load(false);
        });
      }

      const refBtn = containerEl.querySelector("#uRefreshBtn");
      if (refBtn) refBtn.addEventListener("click", () => load(false));

      containerEl.querySelectorAll("[data-cur]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.currency = btn.getAttribute("data-cur");
          safeStorageSet("agy_usage_currency", state.currency);
          render();
        });
      });

      const nodeSel = containerEl.querySelector("#uNodeSelect");
      if (nodeSel) {
        nodeSel.addEventListener("change", () => {
          state.node = nodeSel.value;
          load(false);
        });
      }

      const modelSel = containerEl.querySelector("#uModelSelect");
      if (modelSel) {
        modelSel.addEventListener("change", () => {
          state.model = modelSel.value;
          load(false);
        });
      }

      containerEl.querySelectorAll("[data-status]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.status = btn.getAttribute("data-status");
          load(false);
        });
      });

      const searchEl = containerEl.querySelector("#uSearchInput");
      if (searchEl) {
        searchEl.addEventListener("input", () => {
          state.q = searchEl.value;
          clearTimeout(state.searchTimer);
          state.searchTimer = setTimeout(() => load(false), 260);
        });
      }

      const csvBtn = containerEl.querySelector("#uExportCsvBtn");
      if (csvBtn) {
        csvBtn.addEventListener("click", async () => {
          const url = `${apiBase}/api/usage?${buildQueryParams({ exportCsv: true, offset: 0, limit: 50000 })}`;
          if (embedMode) {
            const origText = csvBtn.textContent;
            csvBtn.disabled = true;
            csvBtn.textContent = "生成中…";
            try {
              const r = await fetch(url, { cache: "no-store", headers: getAuthHeaders() });
              if (r.status === 401) {
                onUnauthorized();
                return;
              }
              if (!r.ok) throw new Error("HTTP " + r.status);
              const csvText = await r.text();
              if (copyTextFn) {
                await copyTextFn(csvText);
              } else if (navigator.clipboard && navigator.clipboard.writeText) {
                await navigator.clipboard.writeText(csvText);
              }
              csvBtn.textContent = "已复制 CSV";
              setTimeout(() => {
                csvBtn.textContent = origText;
                csvBtn.disabled = false;
              }, 1800);
              return;
            } catch (_) {
              csvBtn.textContent = "复制失败";
              setTimeout(() => {
                csvBtn.textContent = origText;
                csvBtn.disabled = false;
              }, 1800);
              return;
            }
          }
          window.location.href = url;
        });
      }

      containerEl.querySelectorAll("[data-metric]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.metric = btn.getAttribute("data-metric");
          render();
        });
      });

      containerEl.querySelectorAll("[data-chart]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.chartType = btn.getAttribute("data-chart");
          render();
        });
      });

      containerEl.querySelectorAll("[data-group]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.groupBy = btn.getAttribute("data-group");
          render();
        });
      });

      containerEl.querySelectorAll("[data-hm]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.hmMetric = btn.getAttribute("data-hm");
          render();
        });
      });

      containerEl.querySelectorAll(".u-rank-item").forEach((el) => {
        el.addEventListener("click", () => {
          const k = el.getAttribute("data-rank-key");
          const kind = el.getAttribute("data-rank-kind");
          if (kind === "node") {
            state.node = state.node === k ? "all" : k;
          } else {
            state.model = state.model === k ? "all" : k;
          }
          load(false);
        });
      });

      containerEl.querySelectorAll("[data-sort]").forEach((th) => {
        th.addEventListener("click", () => {
          const col = th.getAttribute("data-sort");
          if (state.sortCol === col) {
            state.sortDir = state.sortDir === "desc" ? "asc" : "desc";
          } else {
            state.sortCol = col;
            state.sortDir = "desc";
          }
          render();
        });
      });

      const moreBtn = containerEl.querySelector("#uLoadMoreBtn");
      if (moreBtn) {
        moreBtn.addEventListener("click", () => {
          state.offset = state.records.length;
          load(true);
        });
      }

      bindChartTooltips(d);

      // Interactive heatmap cells (tooltip + drill-down click)
      containerEl.querySelectorAll(".u-hm-cell").forEach((cell) => {
        const ds = cell.getAttribute("data-date");
        cell.addEventListener("mousemove", (evt) => {
          const entry = hmMap[ds];
          const raw = entry && entry.raw;
          const html = raw
            ? `<div class="u-tooltip-title">${esc(ds)}</div>
               <div class="u-tooltip-row"><span>Token</span><strong>${esc(fmtTokens(raw.tokens))}</strong></div>
               <div class="u-tooltip-row"><span>请求</span><strong>${raw.requests} 次</strong></div>
               <div class="u-tooltip-row"><span>参考费用</span><strong>${esc(fmtMoney(raw.cost_usd, state.currency, rate, false))}</strong></div>
               <div style="margin-top:4px;font-size:11px;color:var(--u-muted);">点击查看当天 24 小时明细</div>`
            : `<div class="u-tooltip-title">${esc(ds)}</div><div class="u-tooltip-row"><span>无调用记录</span></div>`;
          showTooltip(evt, html);
        });
        cell.addEventListener("mouseleave", hideTooltip);
        cell.addEventListener("click", () => {
          hideTooltip();
          state.dateFilter = state.dateFilter === ds ? "" : ds;
          load(false);
        });
      });
    }

    return {
      ensureLoaded: () => {
        if (!state.loadedOnce) load(false);
      },
      refresh: () => load(false),
      rerender: () => {
        if (state.data) render();
      },
      hideTooltip,
    };
  }

  window.AgyUsageView = { createController };
})();
