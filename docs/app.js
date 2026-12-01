// ==============================================================================
// Crossandra Terminal PWA — Full Colab Feature Parity + Live FX + Trade History
//   - Real-time FX (USD/JPY, EUR/USD) & Crypto (BTC, ETH, SOL) live ticker & repricing
//   - Full Trade History CRUD (Add / Edit / Delete) + Weighted Avg Cost recalculation
//   - Complete Colab V2 + Boost V1 analytics (252D Covariance VaR, 5D FX Table,
//     FX Carry/Trend breakdown, TreeSHAP, 4H Channels, Data Freshness & Model Health)
//   - LocalStorage persistence + 1-tap GitHub REST API sync (data/holdings.json)
// ==============================================================================

const LS_KEY = "crossandra_terminal_state_v1";
const GH_KEY = "crossandra_github_sync_v1";

const ACCOUNT_MAP = {
  "USD/JPY": "国内FX",
  "EUR/USD": "国内FX",
  "GLD": "新NISA",
  "SPY": "新NISA",
  "TQQQ": "特定口座",
  "UPRO": "特定口座",
  "SHY": "待機債",
  "BTC": "仮想通貨",
  "ETH": "仮想通貨",
  "SOL": "仮想通貨",
};

const ASSET_CATEGORY = {
  "USD/JPY": "FX",
  "EUR/USD": "FX",
  "GLD": "ETF",
  "SPY": "ETF",
  "TQQQ": "ETF",
  "UPRO": "ETF",
  "SHY": "ETF",
  "BTC": "CRYPTO",
  "ETH": "CRYPTO",
  "SOL": "CRYPTO",
};

const STRESS_SCENARIOS = [
  {
    name: "① コロナ級パニック (株-20% / BTC-35% / 円高-6%)",
    shocks: { "USD/JPY": -0.06, "EUR/USD": -0.02, GLD: 0.02, SPY: -0.20, TQQQ: -0.55, UPRO: -0.52, SHY: 0.01, BTC: -0.35, ETH: -0.40, SOL: -0.45 },
  },
  {
    name: "② 日銀円高ショック (ドル円-12% / 株-8% / BTC-20%)",
    shocks: { "USD/JPY": -0.12, "EUR/USD": 0.02, GLD: -0.02, SPY: -0.08, TQQQ: -0.24, UPRO: -0.22, SHY: 0.0, BTC: -0.20, ETH: -0.25, SOL: -0.30 },
  },
  {
    name: "③ 2022インフレ冬 (株-18% / BTC-45% / 円安+12%)",
    shocks: { "USD/JPY": 0.12, "EUR/USD": -0.08, GLD: -0.04, SPY: -0.18, TQQQ: -0.50, UPRO: -0.48, SHY: -0.01, BTC: -0.45, ETH: -0.50, SOL: -0.60 },
  },
];

let DATA = null;
let STATE = null;
let LIVE_QUOTES = { usdjpy: null, eurusd: null, btc: null, eth: null, sol: null, updatedAt: null, source: "" };
let ACTIVE_FILTER = "all";
let ACTIVE_TRADE_FILTER = "ALL";
let ACTIVE_CHART1 = "usdjpy";
let ACTIVE_SHAP_PAIR = "USD/JPY";
let PENDING_EXEC = null;

function fmtYen(v, signed = false) {
  const n = Math.round(v || 0);
  const s = Math.abs(n).toLocaleString("ja-JP");
  if (!signed) return `¥${s}`;
  return `${n >= 0 ? "+" : "-"}¥${s}`;
}

function fmtQty(asset, qty, signed = false) {
  const unit = DATA.prices[asset]?.unit || "";
  const dec = unit === "万通貨" ? 2 : (unit === "株" ? 1 : (asset === "BTC" ? 4 : (asset === "ETH" ? 3 : 2)));
  const num = Number(qty || 0);
  const sign = signed && num > 0 ? "+" : "";
  return `${sign}${num.toFixed(dec)}${unit}`;
}

function priceUnitLabel(asset) {
  return asset === "USD/JPY" ? "円" : "USD";
}

function getLivePrice(asset) {
  const base = DATA?.prices?.[asset] || { usd: 0, jpy_unit: 1, unit: "" };
  const usdjpy = LIVE_QUOTES.usdjpy || DATA?.macro?.usdjpy || 150;
  const eurusd = LIVE_QUOTES.eurusd || DATA?.macro?.eurusd || 1.08;
  if (asset === "USD/JPY") return { quote: usdjpy, jpy_unit: usdjpy * 10000, unit: "万通貨" };
  if (asset === "EUR/USD") return { quote: eurusd, jpy_unit: eurusd * usdjpy * 10000, unit: "万通貨" };
  if (asset === "BTC" && LIVE_QUOTES.btc) return { quote: LIVE_QUOTES.btc, jpy_unit: LIVE_QUOTES.btc * usdjpy, unit: "BTC" };
  if (asset === "ETH" && LIVE_QUOTES.eth) return { quote: LIVE_QUOTES.eth, jpy_unit: LIVE_QUOTES.eth * usdjpy, unit: "ETH" };
  if (asset === "SOL" && LIVE_QUOTES.sol) return { quote: LIVE_QUOTES.sol, jpy_unit: LIVE_QUOTES.sol * usdjpy, unit: "SOL" };
  return { quote: base.usd, jpy_unit: base.usd * usdjpy, unit: base.unit };
}

function calcUnrealizedPnlJpy(asset, qty, avgCost) {
  const q = Number(qty || 0);
  const c = Number(avgCost || 0);
  if (Math.abs(q) < 1e-8 || c <= 0) return { pnlJpy: 0, pnlPct: 0, hasCost: false };
  const p = getLivePrice(asset);
  const usdjpy = LIVE_QUOTES.usdjpy || DATA?.macro?.usdjpy || 150;
  let pnlJpy = 0;
  if (asset === "USD/JPY") {
    // 1万通貨 × (現在レート - 取得レート) 円
    pnlJpy = q * 10000 * (p.quote - c);
  } else if (asset === "EUR/USD") {
    // 1万通貨 × (現在EURUSD - 取得EURUSD) × USDJPY
    pnlJpy = q * 10000 * (p.quote - c) * usdjpy;
  } else {
    // 米国ETF / 暗号資産 (USD建て単価 × 数量 × USDJPY)
    pnlJpy = q * (p.quote - c) * usdjpy;
  }
  const costBasisJpy = asset === "USD/JPY"
    ? Math.abs(q) * 10000 * c
    : (asset === "EUR/USD" ? Math.abs(q) * 10000 * c * usdjpy : Math.abs(q) * c * usdjpy);
  const pnlPct = costBasisJpy > 0 ? (pnlJpy / costBasisJpy) * 100 : 0;
  return { pnlJpy, pnlPct, hasCost: true };
}

function classifyAction(curW, tgtW, th) {
  const diff = tgtW - curW;
  if (Math.abs(curW) > 0.01 && Math.abs(tgtW) < 0.01) {
    return { code: "CLOSE_ALL", label: "全決済", badge: "close", cardClass: "urgent-close", isAction: true, isClose: true };
  }
  if (curW * tgtW < -0.0005) {
    return { code: "REVERSE", label: "ドテン決済", badge: "close", cardClass: "urgent-close", isAction: true, isClose: true };
  }
  if (Math.abs(diff) < th) {
    return { code: "HOLD", label: "維持OK", badge: "hold", cardClass: "", isAction: false, isClose: false };
  }
  if (Math.abs(curW) < 0.005) {
    return { code: "OPEN", label: tgtW > 0 ? "新規買い" : "新規売り", badge: "add", cardClass: "urgent-add", isAction: true, isClose: false };
  }
  if (Math.abs(tgtW) < Math.abs(curW)) {
    return { code: "TRIM", label: "一部決済", badge: "trim", cardClass: "urgent-trim", isAction: true, isClose: true };
  }
  return { code: "ADD", label: tgtW > 0 ? "買い増し" : "売り増し", badge: "add", cardClass: "urgent-add", isAction: true, isClose: false };
}

function loadLocalState(defaultCfg) {
  try {
    const raw = localStorage.getItem(LS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        ...defaultCfg,
        ...parsed,
        holdings: { ...defaultCfg.holdings, ...(parsed.holdings || {}) },
        avg_cost: { ...defaultCfg.avg_cost, ...(parsed.avg_cost || {}) },
        trades: Array.isArray(parsed.trades) ? parsed.trades : (defaultCfg.trades || []),
      };
    }
  } catch (_) {}
  const cloned = JSON.parse(JSON.stringify(defaultCfg));
  if (!Array.isArray(cloned.trades)) cloned.trades = [];
  if (!cloned.avg_cost) cloned.avg_cost = {};
  return cloned;
}

function saveLocalState() {
  STATE.updated_at = new Date().toLocaleString("ja-JP", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  localStorage.setItem(LS_KEY, JSON.stringify(STATE));
}

function getActiveStrat() {
  const key = STATE.active_strategy in DATA.strategies ? STATE.active_strategy : "v2_hrp";
  return { key, ...DATA.strategies[key] };
}

function getActiveCapital() {
  const st = getActiveStrat();
  return st.mode === "BOOST" ? Number(STATE.boost_capital_jpy || 100000) : Number(STATE.capital_jpy || 3000000);
}

// ==================== Real-Time FX & Crypto Fetcher ====================
async function fetchLiveMarketQuotes(manual = false) {
  const badge = document.getElementById("liveTimeBadge");
  if (manual && badge) badge.textContent = "取得中...";

  const fxPromise = (async () => {
    try {
      const r = await fetch("https://open.er-api.com/v6/latest/USD", { cache: "no-store" });
      if (r.ok) {
        const j = await r.json();
        if (j?.rates?.JPY) LIVE_QUOTES.usdjpy = Number(j.rates.JPY);
        if (j?.rates?.EUR) LIVE_QUOTES.eurusd = 1 / Number(j.rates.EUR);
        LIVE_QUOTES.source = "ER-API";
        return;
      }
    } catch (_) {}
    try {
      const r2 = await fetch("https://api.frankfurter.app/latest?from=USD&to=JPY,EUR", { cache: "no-store" });
      if (r2.ok) {
        const j2 = await r2.json();
        if (j2?.rates?.JPY) LIVE_QUOTES.usdjpy = Number(j2.rates.JPY);
        if (j2?.rates?.EUR) LIVE_QUOTES.eurusd = 1 / Number(j2.rates.EUR);
        LIVE_QUOTES.source = "Frankfurter";
      }
    } catch (_) {}
  })();

  const binancePromise = (async () => {
    try {
      const syms = encodeURIComponent(JSON.stringify(["BTCUSDT", "ETHUSDT", "SOLUSDT", "EURUSDT"]));
      const r = await fetch(`https://data-api.binance.vision/api/v3/ticker/price?symbols=${syms}`, { cache: "no-store" });
      if (r.ok) {
        const arr = await r.json();
        arr.forEach((item) => {
          const p = Number(item.price);
          if (!Number.isFinite(p) || p <= 0) return;
          if (item.symbol === "BTCUSDT") LIVE_QUOTES.btc = p;
          if (item.symbol === "ETHUSDT") LIVE_QUOTES.eth = p;
          if (item.symbol === "SOLUSDT") LIVE_QUOTES.sol = p;
          if (item.symbol === "EURUSDT") LIVE_QUOTES.eurusd = p; // 秒単位リアルタイムEUR/USD
        });
      }
    } catch (_) {}
  })();

  await Promise.all([fxPromise, binancePromise]);
  LIVE_QUOTES.updatedAt = new Date().toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  renderLiveTicker();
  if (DATA && STATE) renderAll();
}

function renderLiveTicker() {
  const usdjpy = LIVE_QUOTES.usdjpy || DATA?.macro?.usdjpy;
  const eurusd = LIVE_QUOTES.eurusd || DATA?.macro?.eurusd;
  const btc = LIVE_QUOTES.btc || DATA?.prices?.BTC?.usd;
  const eth = LIVE_QUOTES.eth || DATA?.prices?.ETH?.usd;
  const sol = LIVE_QUOTES.sol || DATA?.prices?.SOL?.usd;

  document.getElementById("liveUsdjpy").textContent = usdjpy ? `¥${usdjpy.toFixed(2)}` : "--";
  document.getElementById("liveEurusd").textContent = eurusd ? eurusd.toFixed(4) : "--";
  document.getElementById("liveBtc").textContent = btc ? `$${Math.round(btc).toLocaleString()}` : "--";
  document.getElementById("liveEth").textContent = eth ? `$${Math.round(eth).toLocaleString()}` : "--";
  document.getElementById("liveSol").textContent = sol ? `$${sol.toFixed(1)}` : "--";
  document.getElementById("liveTimeBadge").textContent = LIVE_QUOTES.updatedAt ? LIVE_QUOTES.updatedAt.slice(0, 5) : "LIVE";
}

// ==================== SVG Glowing Area Chart (Multi-Reference Line Support) ====================
function renderAreaChart(containerId, values, opts = {}) {
  const el = document.getElementById(containerId);
  if (!el || !values || values.length < 2) return;
  const stroke = opts.stroke || "#F4F4F5";
  const gradId = `g_${containerId}_${Math.random().toString(36).slice(2, 7)}`;
  const refs = opts.refs || (opts.refValues ? [{ values: opts.refValues, color: "#F87171" }] : []);
  let allVals = values.slice();
  refs.forEach((r) => {
    if (r.values) allVals = allVals.concat(r.values.filter(Number.isFinite));
  });
  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const padV = (maxV - minV) * 0.1 || 1;
  const lo = minV - padV;
  const hi = maxV + padV;

  const W = 440, H = 165, padL = 44, padR = 10, padT = 12, padB = 14;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const xAt = (i) => padL + (i / (values.length - 1)) * plotW;
  const yAt = (v) => padT + (1 - (v - lo) / (hi - lo)) * plotH;

  const pts = values.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
  const areaPts = `${padL},${H - padB} ${pts} ${(padL + plotW).toFixed(1)},${H - padB}`;

  const refPaths = refs.map((r) => {
    if (!r.values || r.values.length !== values.length) return "";
    const rPts = r.values.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
    return `<polyline fill="none" stroke="${r.color}" stroke-width="1.25" stroke-dasharray="4 3" points="${rPts}" opacity="0.85" />`;
  }).join("");

  const zeroLine = (lo < 0 && hi > 0)
    ? `<line x1="${padL}" y1="${yAt(0).toFixed(1)}" x2="${W - padR}" y2="${yAt(0).toFixed(1)}" stroke="#2E2E36" stroke-dasharray="3 3" stroke-width="1" />`
    : "";

  const fmtAxis = opts.fmtAxis || ((v) => v.toFixed(1));
  el.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
      <defs>
        <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${stroke}" stop-opacity="0.28" />
          <stop offset="100%" stop-color="${stroke}" stop-opacity="0.01" />
        </linearGradient>
      </defs>
      <line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="#1E1E24" stroke-width="1" />
      <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="#1E1E24" stroke-width="1" />
      ${zeroLine}
      <polygon points="${areaPts}" fill="url(#${gradId})" />
      ${refPaths}
      <polyline fill="none" stroke="${stroke}" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round" points="${pts}" />
      <text x="${padL - 5}" y="${padT + 8}" fill="#71717A" font-size="10" font-family="monospace" text-anchor="end">${fmtAxis(maxV)}</text>
      <text x="${padL - 5}" y="${H - padB}" fill="#71717A" font-size="10" font-family="monospace" text-anchor="end">${fmtAxis(minV)}</text>
    </svg>
  `;
}

// ==================== Render All Views ====================
function renderAll() {
  const st = getActiveStrat();
  const cap = getActiveCapital();
  const th = Number(STATE.rebalance_threshold || 0.05);

  renderLiveTicker();

  // Header & Risk Dot
  document.getElementById("statusDot").className = `status-dot ${DATA.risk_state.level}`;
  document.getElementById("modeBadge").textContent = st.mode === "BOOST" ? "BOOST" : "V2 LIVE";
  document.getElementById("strategySelect").value = st.key;
  document.getElementById("marketDateMeta").textContent = `モデル更新 ${DATA.generated_at_jst}`;

  // Build Action Cards
  const assetSet = new Set(Object.keys(st.alloc));
  Object.entries(STATE.holdings).forEach(([a, q]) => {
    if (Math.abs(Number(q || 0)) > 1e-6 && DATA.prices[a]) assetSet.add(a);
  });
  const orderedAssets = ["USD/JPY", "EUR/USD", "GLD", "SPY", "TQQQ", "UPRO", "BTC", "ETH", "SOL", "SHY"].filter((a) => assetSet.has(a));

  let actionCount = 0;
  let closeCount = 0;
  let totalUnrealizedJpy = 0;

  const items = orderedAssets.map((asset) => {
    const pLive = getLivePrice(asset);
    const tgtW = Number(st.alloc[asset] || 0);
    const prevW = st.alloc_prev ? Number(st.alloc_prev[asset] ?? tgtW) : tgtW;
    const deltaW = tgtW - prevW;
    const curQty = Number(STATE.holdings[asset] || 0);
    const avgCost = Number(STATE.avg_cost?.[asset] || 0);
    const curYen = curQty * pLive.jpy_unit;
    const curW = curYen / Math.max(cap, 1);
    const tgtYen = tgtW * cap;
    const tgtQty = tgtYen / Math.max(pLive.jpy_unit, 1e-6);
    const diffQty = tgtQty - curQty;
    const diffYen = tgtYen - curYen;
    const act = classifyAction(curW, tgtW, th);
    const pnl = calcUnrealizedPnlJpy(asset, curQty, avgCost);
    totalUnrealizedJpy += pnl.pnlJpy;
    if (act.isAction) actionCount++;
    if (act.isClose) closeCount++;
    return { asset, pLive, tgtW, prevW, deltaW, curQty, avgCost, curYen, curW, tgtYen, tgtQty, diffQty, diffYen, act, pnl };
  });

  // Overview KPIs
  document.getElementById("kpiCapital").textContent = fmtYen(cap);
  const kpiRisk = document.getElementById("kpiRisk");
  kpiRisk.textContent = DATA.risk_state.label;
  kpiRisk.className = `kpi-val ${DATA.risk_state.level === "ok" ? "accent-green" : (DATA.risk_state.level === "warn" ? "accent-amber" : "accent-red")}`;

  const kpiUnr = document.getElementById("kpiUnrealized");
  kpiUnr.textContent = fmtYen(totalUnrealizedJpy, true);
  kpiUnr.className = `kpi-val mono ${totalUnrealizedJpy > 0 ? "accent-green" : (totalUnrealizedJpy < 0 ? "accent-red" : "")}`;

  // Boost Roadmap Bar
  const bpWrap = document.getElementById("boostProgressWrap");
  if (st.mode === "BOOST") {
    bpWrap.classList.remove("hidden");
    const goal = Number(STATE.boost_goal_jpy || 500000);
    const pct = Math.min(100, (cap / Math.max(goal, 1)) * 100);
    document.getElementById("bpPct").textContent = `${pct.toFixed(1)}% (目標 ¥${(goal / 1e4).toFixed(0)}万)`;
    document.getElementById("bpFill").style.width = `${pct}%`;
  } else {
    bpWrap.classList.add("hidden");
  }

  // Sort: Close/Reverse first, then Trim, then Add, then Hold
  const rankOrder = { CLOSE_ALL: 0, REVERSE: 1, TRIM: 2, OPEN: 3, ADD: 4, HOLD: 5 };
  items.sort((a, b) => (rankOrder[a.act.code] ?? 9) - (rankOrder[b.act.code] ?? 9));

  const kpiAct = document.getElementById("kpiActions");
  kpiAct.textContent = actionCount > 0 ? `${actionCount}件 (決済${closeCount})` : "0件 (放置OK)";
  kpiAct.className = `kpi-val ${closeCount > 0 ? "accent-red" : (actionCount > 0 ? "accent-amber" : "accent-green")}`;
  document.getElementById("actionSummaryMeta").textContent = `基準日 ${DATA.market_date}`;

  const filtered = items.filter((it) => {
    if (ACTIVE_FILTER === "action") return it.act.isAction;
    if (ACTIVE_FILTER === "close") return it.act.isClose;
    return true;
  });

  const actionList = document.getElementById("actionList");
  if (filtered.length === 0) {
    actionList.innerHTML = `<div class="act-card"><div class="act-top"><span class="act-asset">該当アクションなし</span><span class="badge hold">放置OK</span></div></div>`;
  } else {
    actionList.innerHTML = filtered.map((it) => {
      const diffColor = it.act.badge === "close" ? "accent-red" : (it.act.badge === "trim" ? "accent-amber" : (it.act.badge === "add" ? "accent-green" : ""));
      const deltaPct = it.deltaW * 100;
      const deltaHtml = st.alloc_prev
        ? `<span class="delta-tag ${Math.abs(it.deltaW) >= th ? "warn" : ""}">前日比 ${deltaPct >= 0 ? "+" : ""}${deltaPct.toFixed(1)}%</span>`
        : "";
      const pnlBadge = it.pnl.hasCost
        ? `<span class="mono ${it.pnl.pnlJpy >= 0 ? "accent-green" : "accent-red"}" style="font-size:11px;">損益 ${fmtYen(it.pnl.pnlJpy, true)} (${it.pnl.pnlPct >= 0 ? "+" : ""}${it.pnl.pnlPct.toFixed(1)}%)</span>`
        : "";
      const execBtn = it.act.isAction
        ? `<button class="mini-exec-btn" data-exec-asset="${it.asset}" data-exec-diff="${it.diffQty.toFixed(4)}" data-exec-tgt="${it.tgtQty.toFixed(4)}">約定を記録</button>`
        : `<span class="card-meta">調整不要</span>`;
      return `
        <div class="act-card ${it.act.cardClass}">
          <div class="act-top">
            <div class="act-name-wrap">
              <span class="act-asset">${it.asset}</span>
              <span class="acct-tag">${ACCOUNT_MAP[it.asset] || "口座"}</span>
              ${deltaHtml}
            </div>
            <span class="badge ${it.act.badge}">${it.act.label}</span>
          </div>
          <div class="act-mid mono">
            <span>現在: ${fmtQty(it.asset, it.curQty)} (${(it.curW * 100).toFixed(1)}%)</span>
            <span>推奨: ${fmtQty(it.asset, it.tgtQty)} (${(it.tgtW * 100).toFixed(1)}%)</span>
          </div>
          ${pnlBadge ? `<div style="margin-top:4px;">${pnlBadge}</div>` : ""}
          <div class="act-diff">
            <span class="mono ${diffColor}">売買差分: ${fmtQty(it.asset, it.diffQty, true)} (${fmtYen(it.diffYen, true)})</span>
            ${execBtn}
          </div>
        </div>
      `;
    }).join("");
  }

  // Account & FX Margin Guide (Colab版完全再現: 新NISA / 暗号現物 / 現金クッション / FX25倍証拠金・鉄壁300%目安)
  const fxLev = Math.abs(st.alloc["USD/JPY"] || 0) + Math.abs(st.alloc["EUR/USD"] || 0);
  const nisaYen = ((st.alloc["GLD"] || 0) + (st.alloc["SPY"] || 0)) * cap;
  const cryptoYen = ((st.alloc["BTC"] || 0) + (st.alloc["ETH"] || 0) + (st.alloc["SOL"] || 0)) * cap;
  const spotSum = Object.entries(st.alloc).filter(([k]) => k !== "USD/JPY" && k !== "EUR/USD").reduce((s, [, v]) => s + Math.abs(v), 0);
  const cashPct = Math.max(0, 1 - spotSum);
  const fxReqMargin = (fxLev * cap) / 25.0;
  const fxSafeMargin = Math.max(fxReqMargin * 3.0, cap * 0.18);

  const guideEl = document.getElementById("accountGuideNote");
  if (st.mode === "V2") {
    guideEl.innerHTML = `
      <div><strong>[日本口座配分ガイド]</strong> 新NISA(GLD+SPY): <strong>${fmtYen(nisaYen)}</strong> · 仮想通貨現物: <strong>${fmtYen(cryptoYen)}</strong> · 現金クッション: <strong>${fmtYen(cashPct * cap)}</strong> (${(cashPct * 100).toFixed(1)}%)</div>
      <div><strong>[国内FX25倍証拠金]</strong> 実レバ合計: <strong>${fxLev.toFixed(2)}倍</strong> · 最低証拠金: ${fmtYen(fxReqMargin)} · 鉄壁安全目安(維持率300%+): <strong>${fmtYen(fxSafeMargin)}</strong></div>
    `;
  } else {
    guideEl.innerHTML = `
      <div><strong>[Boost V1 ガイド]</strong> 現物100%以内（借入金利0円・強制ロスカット構造上ゼロ）</div>
      <div>米国3倍判定: <strong>${DATA.macro.us3x_on ? "🟢 攻めON (TQQQ/UPRO)" : "🔴 避難OFF (SHY/現金)"}</strong> · QQQ vs MA200: <strong>${DATA.macro.qqq_dist_pct >= 0 ? "+" : ""}${DATA.macro.qqq_dist_pct}%</strong></div>
    `;
  }

  // Render Tab 2: Holdings Editor, VaR Diagnosis & Stress Test
  renderHoldingsEditor(orderedAssets, items);
  renderVarDiagnosis(items, cap);
  renderStressTest(items, cap);

  // Render Tab 3: Trade History
  renderTradeHistory();

  // Render Tab 4: Analytics (Charts, 5D Table, FX Details + SHAP, Triggers, Freshness)
  renderAnalytics();

  // Render Tab 5: Settings & Logs
  renderSettingsAndLogs();
}

function renderHoldingsEditor(orderedAssets, items) {
  document.getElementById("holdingsSavedMeta").textContent = STATE.updated_at ? `保存: ${STATE.updated_at}` : "未保存";
  const byAsset = Object.fromEntries(items.map((it) => [it.asset, it]));
  const el = document.getElementById("holdingsEditor");
  el.innerHTML = orderedAssets.map((asset) => {
    const it = byAsset[asset];
    const step = it.pLive.unit === "万通貨" ? "0.1" : (it.pLive.unit === "株" ? "1" : (asset === "BTC" ? "0.001" : "0.01"));
    const pUnit = priceUnitLabel(asset);
    const pnlStr = it.pnl.hasCost
      ? `<span class="mono ${it.pnl.pnlJpy >= 0 ? "accent-green" : "accent-red"}" style="font-size:11px;">${fmtYen(it.pnl.pnlJpy, true)} (${it.pnl.pnlPct >= 0 ? "+" : ""}${it.pnl.pnlPct.toFixed(1)}%)</span>`
      : `<span class="card-meta mono">現在 ${pUnit === "円" ? `¥${it.pLive.quote.toFixed(2)}` : `$${it.pLive.quote.toFixed(2)}`}</span>`;
    return `
      <div class="hold-row-dual">
        <div class="hold-row-top">
          <div>
            <div class="hold-info-name">${asset} <span class="acct-tag">${ACCOUNT_MAP[asset] || ""}</span></div>
            <div class="hold-info-sub mono">推奨 ${fmtQty(asset, it.tgtQty)} · 評価 ${fmtYen(it.curYen)}</div>
          </div>
          ${pnlStr}
        </div>
        <div class="hold-inputs-grid">
          <label class="hold-mini-field">
            <span>保有数量 (${it.pLive.unit})</span>
            <input type="number" inputmode="decimal" step="${step}" data-hold-input="${asset}" value="${Number(STATE.holdings[asset] || 0)}" />
          </label>
          <label class="hold-mini-field">
            <span>平均取得単価 (${pUnit})</span>
            <input type="number" inputmode="decimal" step="any" data-cost-input="${asset}" value="${Number(STATE.avg_cost?.[asset] || 0)}" />
          </label>
        </div>
      </div>
    `;
  }).join("");
}

function calcPortfolioDailySigma(weightsMap) {
  const cov = DATA.cov_252d;
  if (!cov || !cov.assets || !cov.matrix) return null;
  const n = cov.assets.length;
  const w = cov.assets.map((a) => Number(weightsMap[a] || 0));
  let variance = 0;
  for (let i = 0; i < n; i++) {
    if (w[i] === 0) continue;
    for (let j = 0; j < n; j++) {
      if (w[j] === 0) continue;
      variance += w[i] * cov.matrix[i][j] * w[j];
    }
  }
  return Math.sqrt(Math.max(variance, 0));
}

function renderVarDiagnosis(items, cap) {
  const el = document.getElementById("varDiagBox");
  const wMy = {};
  const wTgt = {};
  items.forEach((it) => {
    wMy[it.asset] = it.curW;
    wTgt[it.asset] = it.tgtW;
  });
  const sigMy = calcPortfolioDailySigma(wMy);
  const sigTgt = calcPortfolioDailySigma(wTgt);
  if (sigMy === null || sigTgt === null) {
    el.innerHTML = `<div class="var-row"><div class="var-title">次回GitHub Actions実行後に252日共分散VaRが自動表示されます</div></div>`;
    return;
  }
  const annMy = sigMy * Math.sqrt(252) * 100;
  const annTgt = sigTgt * Math.sqrt(252) * 100;
  const var1dMy = -1.645 * sigMy * cap;
  const var1dTgt = -1.645 * sigTgt * cap;
  const var1mMy = -1.645 * sigMy * Math.sqrt(21) * cap;
  const var1mTgt = -1.645 * sigTgt * Math.sqrt(21) * cap;

  el.innerHTML = `
    <div class="var-row">
      <div class="var-title">年率想定ボラティリティ (直近252日実測)</div>
      <div class="var-vals">
        <span>現在: <strong>${annMy.toFixed(1)}%</strong></span>
        <span class="card-meta">推奨: ${annTgt.toFixed(1)}%</span>
      </div>
    </div>
    <div class="var-row">
      <div class="var-title">1日 想定最大損失 (95% VaR)</div>
      <div class="var-vals">
        <span class="accent-red">現在: ${fmtYen(var1dMy, true)} (${(-1.645 * sigMy * 100).toFixed(2)}%)</span>
        <span class="card-meta">推奨: ${fmtYen(var1dTgt, true)}</span>
      </div>
    </div>
    <div class="var-row">
      <div class="var-title">1ヶ月 想定最大損失 (95% VaR)</div>
      <div class="var-vals">
        <span class="accent-red">現在: ${fmtYen(var1mMy, true)} (${(-1.645 * sigMy * Math.sqrt(21) * 100).toFixed(1)}%)</span>
        <span class="card-meta">推奨: ${fmtYen(var1mTgt, true)}</span>
      </div>
    </div>
  `;
}

function renderStressTest(items, cap) {
  const el = document.getElementById("stressList");
  el.innerHTML = STRESS_SCENARIOS.map((sc) => {
    const fxSh = sc.shocks["USD/JPY"];
    let pnlMy = 0, pnlTgt = 0;
    items.forEach((it) => {
      const sh = sc.shocks[it.asset] ?? 0;
      const rEff = (it.asset === "USD/JPY" || it.asset === "EUR/USD") ? sh : ((1 + sh) * (1 + fxSh) - 1);
      pnlMy += it.curYen * rEff;
      pnlTgt += it.tgtYen * rEff;
    });
    const pMyPct = (pnlMy / Math.max(cap, 1)) * 100;
    const pTgtPct = (pnlTgt / Math.max(cap, 1)) * 100;
    return `
      <div class="stress-item">
        <div class="stress-title">${sc.name}</div>
        <div class="stress-nums">
          <span class="${pnlMy < 0 ? "accent-red" : "accent-green"}">現在: ${fmtYen(pnlMy, true)} (${pMyPct.toFixed(1)}%)</span>
          <span class="card-meta">推奨: ${fmtYen(pnlTgt, true)} (${pTgtPct.toFixed(1)}%)</span>
        </div>
      </div>
    `;
  }).join("");
}

// ==================== Tab 3: Trade History ====================
function recalcHoldingsFromTrades() {
  const sorted = (STATE.trades || []).slice().sort((a, b) => (a.date || "").localeCompare(b.date || ""));
  const posQty = {};
  const posAvg = {};
  Object.keys(STATE.holdings).forEach((k) => { posQty[k] = 0; posAvg[k] = 0; });

  sorted.forEach((t) => {
    const a = t.asset;
    const rawQ = Math.abs(Number(t.qty || 0));
    const px = Number(t.price || 0);
    if (!a || rawQ <= 0) return;
    const dq = t.side === "SELL" ? -rawQ : rawQ;
    const curQ = posQty[a] || 0;
    const curAvg = posAvg[a] || 0;
    const nextQ = curQ + dq;

    if (Math.abs(nextQ) < 1e-8) {
      posQty[a] = 0;
      posAvg[a] = 0;
    } else if (curQ === 0 || (curQ > 0 && dq > 0) || (curQ < 0 && dq < 0)) {
      // 新規 or 同方向への買い増し/売り増し → 加重平均単価を更新
      const totalAbs = Math.abs(curQ) + Math.abs(dq);
      posAvg[a] = ((Math.abs(curQ) * curAvg) + (Math.abs(dq) * px)) / totalAbs;
      posQty[a] = nextQ;
    } else if ((curQ > 0 && nextQ > 0) || (curQ < 0 && nextQ < 0)) {
      // 一部決済 → 平均取得単価は維持
      posQty[a] = nextQ;
    } else {
      // ドテン反転 → 残った分は今回の約定単価
      posQty[a] = nextQ;
      posAvg[a] = px;
    }
  });

  Object.keys(posQty).forEach((a) => {
    STATE.holdings[a] = Number(posQty[a].toFixed(6));
    STATE.avg_cost[a] = Number((posAvg[a] || 0).toFixed(4));
  });
}

function renderTradeHistory() {
  const trades = (STATE.trades || []).slice().sort((a, b) => (b.date || "").localeCompare(a.date || ""));
  const filtered = trades.filter((t) => ACTIVE_TRADE_FILTER === "ALL" || ASSET_CATEGORY[t.asset] === ACTIVE_TRADE_FILTER);
  document.getElementById("tradeCountMeta").textContent = `${filtered.length}件 / 全${trades.length}件`;

  const listEl = document.getElementById("tradeHistoryList");
  if (filtered.length === 0) {
    listEl.innerHTML = `<div class="trade-card"><div class="card-meta">まだ取引履歴がありません。上のフォームまたは概要の「約定を記録」から追加できます。</div></div>`;
    return;
  }

  listEl.innerHTML = filtered.map((t) => {
    const isBuy = t.side === "BUY";
    const pUnit = priceUnitLabel(t.asset);
    const dtDisp = (t.date || "").replace("T", " ");
    const unit = DATA?.prices?.[t.asset]?.unit || "";
    return `
      <div class="trade-card">
        <div class="trade-card-top">
          <div class="act-name-wrap">
            <span class="act-asset">${t.asset}</span>
            <span class="badge ${isBuy ? "add" : "close"}">${isBuy ? "買い (BUY)" : "売り (SELL)"}</span>
          </div>
          <span class="card-meta mono">${dtDisp}</span>
        </div>
        <div class="trade-card-mid mono">
          <span>数量: <strong>${t.qty}${unit}</strong></span>
          <span>約定単価: <strong>${pUnit === "円" ? `¥${Number(t.price).toFixed(2)}` : `$${Number(t.price).toLocaleString()}`}</strong></span>
        </div>
        <div class="trade-card-foot">
          <span>${t.note ? t.note : (t.fee_jpy ? `手数料 ¥${t.fee_jpy}` : "メモなし")}${t.note && t.fee_jpy ? ` (手数料 ¥${t.fee_jpy})` : ""}</span>
          <div class="trade-actions">
            <button class="mini-btn" data-edit-trade="${t.id}">✏️ 編集</button>
            <button class="mini-btn danger" data-del-trade="${t.id}">🗑️ 削除</button>
          </div>
        </div>
      </div>
    `;
  }).join("");
}

function resetTradeForm() {
  document.getElementById("inpTradeId").value = "";
  document.getElementById("tradeFormTitle").textContent = "RECORD TRADE (約定記録)";
  document.getElementById("tradeEditBadge").textContent = "新規追加";
  document.getElementById("btnSaveTrade").textContent = "➕ 取引を保存";
  document.getElementById("btnCancelEditTrade").classList.add("hidden");
  const now = new Date();
  now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
  document.getElementById("inpTradeDate").value = now.toISOString().slice(0, 16);
  const asset = document.getElementById("inpTradeAsset").value;
  document.getElementById("tradePriceUnitLbl").textContent = priceUnitLabel(asset);
  document.getElementById("inpTradeQty").value = "";
  document.getElementById("inpTradePrice").value = getLivePrice(asset).quote.toFixed(asset === "EUR/USD" ? 4 : 2);
  document.getElementById("inpTradeFee").value = "0";
  document.getElementById("inpTradeNote").value = "";
}

// ==================== Tab 4: Analytics (Full Colab V2 Parity) ====================
function renderAnalytics() {
  const ch = DATA.charts;
  const usdjpy = LIVE_QUOTES.usdjpy || DATA.macro.usdjpy;

  if (ACTIVE_CHART1 === "usdjpy") {
    const v = ch.usdjpy_close;
    document.getElementById("chart1Title").textContent = "USD/JPY (90D)";
    document.getElementById("chart1Range").textContent = `${Math.min(...v).toFixed(2)} – ${Math.max(...v).toFixed(2)}`;
    renderAreaChart("chart1Svg", v, { stroke: "#F4F4F5", fmtAxis: (x) => x.toFixed(1) });
    document.getElementById("chart1Foot").textContent = `最新: ${usdjpy.toFixed(2)}円 · 米10年債 ${DATA.macro.tnx}% · 米3ヶ月 ${DATA.macro.irx}% · YC ${DATA.macro.yield_curve >= 0 ? "+" : ""}${DATA.macro.yield_curve}%`;
  } else if (ACTIVE_CHART1 === "btc") {
    const v = ch.btc_close;
    document.getElementById("chart1Title").textContent = "BTC 4H CHANNEL (90D)";
    document.getElementById("chart1Range").textContent = `$${Math.round(Math.min(...v)).toLocaleString()} – $${Math.round(Math.max(...v)).toLocaleString()}`;
    const refs = [];
    if (ch.btc_hh42) refs.push({ values: ch.btc_hh42, color: "#34D399" });
    if (ch.btc_ll21) refs.push({ values: ch.btc_ll21, color: "#F87171" });
    renderAreaChart("chart1Svg", v, { stroke: "#60A5FA", refs, fmtAxis: (x) => `${(x / 1000).toFixed(0)}k` });
    document.getElementById("chart1Foot").textContent = `緑破線: 7日高ブレイク ($${DATA.triggers.BTC.buy_7d.toLocaleString()}) · 赤破線: 3.5日撤退 ($${DATA.triggers.BTC.stop_3_5d.toLocaleString()})`;
  } else {
    const v = ch.qqq_close;
    document.getElementById("chart1Title").textContent = "QQQ vs MA200 (120D)";
    document.getElementById("chart1Range").textContent = `$${Math.min(...v).toFixed(1)} – $${Math.max(...v).toFixed(1)}`;
    renderAreaChart("chart1Svg", v, { stroke: "#60A5FA", refValues: ch.qqq_ma200, fmtAxis: (x) => x.toFixed(0) });
    document.getElementById("chart1Foot").textContent = `QQQ $${DATA.macro.qqq_price} vs MA200 $${DATA.macro.qqq_ma200} (${DATA.macro.us3x_on ? "3倍ETF ON" : "現金避難"})`;
  }

  // Chart 2: FX ML Position
  const posV = ch.usdjpy_pos;
  document.getElementById("chart2Range").textContent = `${Math.min(...posV).toFixed(2)} – ${Math.max(...posV).toFixed(2)}`;
  renderAreaChart("chart2Svg", posV, { stroke: "#34D399", fmtAxis: (x) => x.toFixed(2) });
  document.getElementById("chart2Foot").textContent = `ML勝率 ${DATA.macro.jpy_p_mh}% · Z=${DATA.macro.jpy_z >= 0 ? "+" : ""}${DATA.macro.jpy_z} · テールブレーキ ${DATA.macro.jpy_tail_brake}x · 乗数 ${DATA.macro.jpy_mult}x`;

  // Recent 5D FX Signal Table (Colab版 ▶4)
  const rec5 = DATA.fx_recent_5d || [];
  const tblEl = document.getElementById("fxRecent5dTable");
  if (rec5.length > 0) {
    tblEl.innerHTML = `
      <table class="mini-table">
        <thead>
          <tr><th>日付</th><th>USD/JPY</th><th>Base</th><th>勝率</th><th>Z</th><th>Brake</th><th>最終Pos</th></tr>
        </thead>
        <tbody>
          ${rec5.map((r) => `
            <tr>
              <td>${r.date.slice(5)}</td>
              <td>${r.price.toFixed(2)}</td>
              <td>${r.base_pos >= 0 ? "+" : ""}${r.base_pos.toFixed(2)}</td>
              <td>${r.p_mh_pct.toFixed(1)}%</td>
              <td class="${r.z_mh >= 0 ? "accent-green" : "accent-red"}">${r.z_mh >= 0 ? "+" : ""}${r.z_mh.toFixed(2)}</td>
              <td>${r.tail_brake.toFixed(2)}x</td>
              <td class="${r.final_pos >= 0 ? "accent-green" : "accent-red"}"><strong>${r.final_pos >= 0 ? "+" : ""}${r.final_pos.toFixed(2)}</strong></td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  } else {
    tblEl.innerHTML = `<div class="card-meta">次回Actions実行後に直近5営業日の推移テーブルが表示されます</div>`;
  }

  // FX ML Detail Breakdown + TreeSHAP (Colab版 ▶1 完全再現)
  const fxDet = DATA.fx_details?.[ACTIVE_SHAP_PAIR];
  const detEl = document.getElementById("fxDetailSummary");
  if (fxDet) {
    detEl.innerHTML = `
      <div><strong>${ACTIVE_SHAP_PAIR}【${fxDet.dir_ja}】</strong> <span class="acct-tag">${fxDet.ai_tone}</span></div>
      <div class="mono" style="font-size:11px; color:var(--muted); margin-top:4px;">
        Base ${fxDet.base_pos >= 0 ? "+" : ""}${fxDet.base_pos} × AI乗数 ${fxDet.mult}x (Z=${fxDet.z_mh >= 0 ? "+" : ""}${fxDet.z_mh}, Brake=${fxDet.tail_brake}x) → 最終 <strong style="color:var(--text)">${fxDet.final_pos >= 0 ? "+" : ""}${fxDet.final_pos}</strong>
      </div>
      <div class="mono" style="font-size:11px; color:var(--muted);">
        5日勝率 ${fxDet.p5_pct}% / 15日勝率 ${fxDet.p15_pct}% · キャリー寄与 ${fxDet.carry_contrib >= 0 ? "+" : ""}${fxDet.carry_contrib} / トレンド寄与 ${fxDet.trend_contrib >= 0 ? "+" : ""}${fxDet.trend_contrib}
      </div>
    `;
  } else {
    detEl.innerHTML = `<div class="card-meta">${ACTIVE_SHAP_PAIR} LightGBM 要因分解</div>`;
  }

  const sh = DATA.shap[ACTIVE_SHAP_PAIR] || { bull: [], bear: [] };
  const shapEl = document.getElementById("shapContainer");
  const renderRows = (arr, cls) => arr.length
    ? arr.map((f) => `<div class="shap-row"><span>${f.name} <span class="card-meta mono">(${f.value})</span></span><span class="mono ${cls}">${f.impact >= 0 ? "+" : ""}${f.impact.toFixed(3)}</span></div>`).join("")
    : `<div class="shap-row"><span class="card-meta">該当要因なし</span></div>`;
  shapEl.innerHTML = `
    <div class="shap-group-title accent-green">▲ 強気・維持押し上げ TOP3</div>
    ${renderRows(sh.bull, "accent-green")}
    <div class="shap-group-title accent-red">▼ 警戒・縮小ブレーキ TOP3</div>
    ${renderRows(sh.bear, "accent-red")}
  `;

  // Price Triggers (Colab版 ▶2 完全再現: 状態ラベル＋円換算目安＋EMA%)
  const tr = DATA.triggers;
  const etfStatus = (tk) => {
    const p = DATA.prices[tk].usd;
    const t = tr[tk];
    if (p > t.ma50 && p > t.ma150) return { lbl: "フル上昇(100%)", cls: "accent-green" };
    if (p < t.ma50 && p < t.ma150) return { lbl: "下落警戒(最小)", cls: "accent-red" };
    return { lbl: "中立・半身(50%)", cls: "accent-amber" };
  };
  const gldSt = etfStatus("GLD");
  const spySt = etfStatus("SPY");

  document.getElementById("triggerList").innerHTML = `
    <div class="trig-row">
      <div class="trig-top"><span>QQQ (3倍ETFスイッチ)</span><span class="${tr.QQQ.risk_on ? "accent-green" : "accent-red"}">${tr.QQQ.risk_on ? "🟢 3倍ON" : "🔴 避難OFF"}</span></div>
      <div class="trig-sub"><span>現在 $${DATA.macro.qqq_price} / MA200 $${tr.QQQ.ma200}</span><span>切替まで ${tr.QQQ.dist_ma200 >= 0 ? "+" : ""}${tr.QQQ.dist_ma200}%</span></div>
    </div>
    <div class="trig-row">
      <div class="trig-top"><span>GLD (金ETF · ${fmtYen(DATA.prices.GLD.usd * usdjpy)})</span><span class="${gldSt.cls}">${gldSt.lbl}</span></div>
      <div class="trig-sub"><span>MA50 $${tr.GLD.ma50} (${tr.GLD.dist_ma50 >= 0 ? "+" : ""}${tr.GLD.dist_ma50}%)</span><span>MA150 $${tr.GLD.ma150} (${tr.GLD.dist_ma150 >= 0 ? "+" : ""}${tr.GLD.dist_ma150}%)</span></div>
    </div>
    <div class="trig-row">
      <div class="trig-top"><span>SPY (米国株 · ${fmtYen(DATA.prices.SPY.usd * usdjpy)})</span><span class="${spySt.cls}">${spySt.lbl}</span></div>
      <div class="trig-sub"><span>MA50 $${tr.SPY.ma50} (${tr.SPY.dist_ma50 >= 0 ? "+" : ""}${tr.SPY.dist_ma50}%)</span><span>MA150 $${tr.SPY.ma150} (${tr.SPY.dist_ma150 >= 0 ? "+" : ""}${tr.SPY.dist_ma150}%)</span></div>
    </div>
    ${["BTC", "ETH", "SOL"].map((c) => {
      const pLive = getLivePrice(c).quote;
      const bJpy = tr[c].buy_7d * usdjpy;
      const sJpy = tr[c].stop_3_5d * usdjpy;
      const emaTxt = tr[c].ema_pct !== undefined ? ` · EMA:${tr[c].ema_pct}%` : "";
      return `
        <div class="trig-row">
          <div class="trig-top"><span>${c} 4H (${tr[c].bar_jst})</span><span class="mono accent-green">強度 ${tr[c].sig_pct}%</span></div>
          <div class="trig-sub"><span>${tr[c].don}${emaTxt}</span><span class="mono">現 ${fmtYen(pLive * usdjpy)}</span></div>
          <div class="trig-sub"><span>7日高 $${tr[c].buy_7d.toLocaleString()} (${(bJpy / 1e4).toFixed(1)}万)</span><span class="accent-red">撤退 $${tr[c].stop_3_5d.toLocaleString()} (${(sJpy / 1e4).toFixed(1)}万 / ${tr[c].dist_stop}%)</span></div>
        </div>
      `;
    }).join("")}
  `;

  // Data Freshness & Model Health (Colab版 ▶3)
  const mm = DATA.model_meta || {};
  const st = getActiveStrat();
  const ageEl = document.getElementById("modelAgeBadge");
  if (mm.age_days !== undefined) {
    ageEl.textContent = mm.retrain_recommended ? `⚠️ 再学習推奨 (${mm.age_days}日経過)` : `✓ 正常 (${mm.age_days}日経過)`;
    ageEl.className = `card-meta ${mm.retrain_recommended ? "accent-amber" : "accent-green"}`;
  } else {
    ageEl.textContent = `保存: ${DATA.model_saved_at || "--"}`;
  }
  const rwStr = st.risk_weights
    ? Object.entries(st.risk_weights).map(([k, v]) => `${k}:${(v * 100).toFixed(1)}%`).join(" / ") + (st.port_lev ? ` · 全体Vol倍率 ${st.port_lev}x` : "")
    : "Boostモード (再学習不要)";
  const ld = DATA.last_dates || {};
  const keysShow = ["JPY=X", "EURUSD=X", "GLD", "SPY", "^TNX", "^VIX"];
  document.getElementById("freshnessContainer").innerHTML = `
    <div class="mono" style="font-size:11px; color:var(--muted);">
      モデル保存: ${mm.saved_at || DATA.model_saved_at || "--"} ${mm.train_start ? `| 学習期間: ${mm.train_start} 〜 ${mm.train_end}` : ""}
    </div>
    <div class="mono" style="font-size:11px; color:var(--text);">配分ウェイト: ${rwStr}</div>
    <div class="fresh-grid">
      ${keysShow.map((k) => `<div class="fresh-chip"><span>${k}</span>${ld[k] || "--"}</div>`).join("")}
    </div>
  `;
}

function renderSettingsAndLogs() {
  document.getElementById("inpCapitalV2").value = STATE.capital_jpy;
  document.getElementById("inpCapitalBoost").value = STATE.boost_capital_jpy;
  document.getElementById("inpGoalBoost").value = STATE.boost_goal_jpy || 500000;
  document.getElementById("inpThreshold").value = Math.round((STATE.rebalance_threshold || 0.05) * 100);

  const gh = JSON.parse(localStorage.getItem(GH_KEY) || "{}");
  document.getElementById("inpGhRepo").value = gh.repo || "";
  document.getElementById("inpGhBranch").value = gh.branch || "main";
  document.getElementById("inpGhToken").value = gh.token || "";

  const logs = (DATA.history_tail || []).slice().reverse();
  document.getElementById("logCountMeta").textContent = `${logs.length}件`;
  document.getElementById("historyLogList").innerHTML = logs.map((r) => `
    <div class="log-row">
      <span>${r.Date} · JPY ${r.USDJPY} · VIX ${r.VIX}</span>
      <span>Z:${r.USDJPY_Z >= 0 ? "+" : ""}${r.USDJPY_Z} · 3x:${r.QQQ_Above_MA200 ? "ON" : "OFF"}</span>
    </div>
  `).join("") || `<div class="log-row"><span>履歴ログなし</span></div>`;
}

// ==================== GitHub Cloud Sync (data/holdings.json) ====================
async function pushHoldingsToGitHub() {
  const gh = JSON.parse(localStorage.getItem(GH_KEY) || "{}");
  if (!gh.repo || !gh.token) return { synced: false, msg: "スマホへ保存完了（GitHub未設定）" };
  const branch = gh.branch || "main";
  const apiUrl = `https://api.github.com/repos/${gh.repo}/contents/data/holdings.json`;
  const headers = { Authorization: `Bearer ${gh.token}`, Accept: "application/vnd.github+json" };

  let sha = undefined;
  const getRes = await fetch(`${apiUrl}?ref=${branch}`, { headers });
  if (getRes.ok) {
    const meta = await getRes.json();
    sha = meta.sha;
  }
  const contentB64 = btoa(unescape(encodeURIComponent(JSON.stringify(STATE, null, 2))));
  const putRes = await fetch(apiUrl, {
    method: "PUT",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify({
      message: `chore: update holdings & trades from mobile (${STATE.updated_at})`,
      content: contentB64,
      branch,
      ...(sha ? { sha } : {}),
    }),
  });
  if (!putRes.ok) throw new Error(`GitHub HTTP ${putRes.status}`);
  return { synced: true, msg: "☁️ スマホ＆GitHubへ保存完了！翌朝の通知にも反映されます" };
}

async function pullHoldingsFromGitHub() {
  const gh = JSON.parse(localStorage.getItem(GH_KEY) || "{}");
  if (!gh.repo || !gh.token) throw new Error("リポジトリとトークンを入力してください");
  const branch = gh.branch || "main";
  const res = await fetch(`https://api.github.com/repos/${gh.repo}/contents/data/holdings.json?ref=${branch}`, {
    headers: { Authorization: `Bearer ${gh.token}`, Accept: "application/vnd.github+json" },
  });
  if (!res.ok) throw new Error(`読込失敗 HTTP ${res.status}`);
  const meta = await res.json();
  const decoded = JSON.parse(decodeURIComponent(escape(atob(meta.content.replace(/\n/g, "")))));
  STATE = {
    ...STATE,
    ...decoded,
    holdings: { ...STATE.holdings, ...(decoded.holdings || {}) },
    avg_cost: { ...STATE.avg_cost, ...(decoded.avg_cost || {}) },
    trades: Array.isArray(decoded.trades) ? decoded.trades : STATE.trades,
  };
  saveLocalState();
  renderAll();
}

function showToast(id, text) {
  const el = document.getElementById(id);
  el.textContent = text;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 4000);
}

// ==================== Event Wiring ====================
function wireEvents() {
  // Live Refresh Button
  document.getElementById("btnRefreshLive").addEventListener("click", () => fetchLiveMarketQuotes(true));

  // Bottom Nav Tabs
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${target}`));
    });
  });

  // Strategy Selector
  document.getElementById("strategySelect").addEventListener("change", (e) => {
    STATE.active_strategy = e.target.value;
    saveLocalState();
    renderAll();
  });

  // Action Filter Pills
  document.getElementById("actionFilterPills").addEventListener("click", (e) => {
    if (!e.target.matches(".pill")) return;
    ACTIVE_FILTER = e.target.dataset.filter;
    document.querySelectorAll("#actionFilterPills .pill").forEach((p) => p.classList.toggle("active", p === e.target));
    renderAll();
  });

  // Open Quick Execution Modal from Overview
  document.getElementById("actionList").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-exec-asset]");
    if (!btn) return;
    const asset = btn.dataset.execAsset;
    const diffQty = Number(btn.dataset.execDiff);
    const side = diffQty >= 0 ? "BUY" : "SELL";
    const pLive = getLivePrice(asset);
    PENDING_EXEC = { asset, side };
    document.getElementById("execModalTitle").textContent = `${asset} ${side === "BUY" ? "買い" : "売り/決済"} 約定記録`;
    document.getElementById("modalExecPriceUnit").textContent = priceUnitLabel(asset);
    document.getElementById("modalExecQty").value = Math.abs(diffQty).toFixed(pLive.unit === "万通貨" ? 2 : (pLive.unit === "株" ? 1 : 4));
    document.getElementById("modalExecPrice").value = pLive.quote.toFixed(asset === "EUR/USD" ? 4 : 2);
    document.getElementById("modalExecNote").value = "推奨シグナル約定";
    document.getElementById("execModal").classList.remove("hidden");
  });

  const closeModal = () => {
    document.getElementById("execModal").classList.add("hidden");
    PENDING_EXEC = null;
  };
  document.getElementById("btnCloseExecModal").addEventListener("click", closeModal);
  document.getElementById("btnCancelExecModal").addEventListener("click", closeModal);
  document.getElementById("btnConfirmExecModal").addEventListener("click", async () => {
    if (!PENDING_EXEC) return;
    const qty = Math.abs(Number(document.getElementById("modalExecQty").value || 0));
    const price = Number(document.getElementById("modalExecPrice").value || 0);
    const note = document.getElementById("modalExecNote").value.trim();
    if (qty <= 0) return;
    const now = new Date();
    now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
    STATE.trades.push({
      id: `tr_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
      date: now.toISOString().slice(0, 16),
      asset: PENDING_EXEC.asset,
      side: PENDING_EXEC.side,
      qty,
      price,
      fee_jpy: 0,
      note,
    });
    recalcHoldingsFromTrades();
    saveLocalState();
    closeModal();
    renderAll();
    try { await pushHoldingsToGitHub(); } catch (_) {}
  });

  // Holdings Live Input (Qty & Avg Cost)
  document.getElementById("holdingsEditor").addEventListener("change", (e) => {
    if (e.target.matches("[data-hold-input]")) {
      STATE.holdings[e.target.dataset.holdInput] = Number(e.target.value || 0);
      saveLocalState();
      renderAll();
    } else if (e.target.matches("[data-cost-input]")) {
      if (!STATE.avg_cost) STATE.avg_cost = {};
      STATE.avg_cost[e.target.dataset.costInput] = Number(e.target.value || 0);
      saveLocalState();
      renderAll();
    }
  });

  document.getElementById("btnApplyTarget").addEventListener("click", () => {
    const st = getActiveStrat();
    const cap = getActiveCapital();
    Object.keys(STATE.holdings).forEach((a) => {
      if (a in st.alloc && DATA.prices[a]) {
        const pLive = getLivePrice(a);
        const q = (Number(st.alloc[a]) * cap) / Math.max(pLive.jpy_unit, 1e-6);
        const dec = pLive.unit === "万通貨" ? 2 : (pLive.unit === "株" ? 1 : (a === "BTC" ? 4 : 3));
        STATE.holdings[a] = Number(q.toFixed(dec));
        if (!STATE.avg_cost[a]) STATE.avg_cost[a] = Number(pLive.quote.toFixed(a === "EUR/USD" ? 4 : 2));
      } else {
        STATE.holdings[a] = 0;
      }
    });
    saveLocalState();
    renderAll();
    showToast("saveToast", "推奨数量を全反映しました（「保存」でGitHubへ同期できます）");
  });

  document.getElementById("btnSaveHoldings").addEventListener("click", async () => {
    document.querySelectorAll("[data-hold-input]").forEach((inp) => {
      STATE.holdings[inp.dataset.holdInput] = Number(inp.value || 0);
    });
    document.querySelectorAll("[data-cost-input]").forEach((inp) => {
      STATE.avg_cost[inp.dataset.costInput] = Number(inp.value || 0);
    });
    saveLocalState();
    renderAll();
    try {
      const r = await pushHoldingsToGitHub();
      showToast("saveToast", r.msg);
    } catch (err) {
      showToast("saveToast", `スマホ保存済 / GitHub同期エラー: ${err.message}`);
    }
  });

  // Trade History Form Events
  document.getElementById("inpTradeAsset").addEventListener("change", (e) => {
    const a = e.target.value;
    document.getElementById("tradePriceUnitLbl").textContent = priceUnitLabel(a);
    if (!document.getElementById("inpTradeId").value) {
      document.getElementById("inpTradePrice").value = getLivePrice(a).quote.toFixed(a === "EUR/USD" ? 4 : 2);
    }
  });

  document.getElementById("btnCancelEditTrade").addEventListener("click", resetTradeForm);

  document.getElementById("btnSaveTrade").addEventListener("click", async () => {
    const id = document.getElementById("inpTradeId").value.trim();
    const date = document.getElementById("inpTradeDate").value;
    const asset = document.getElementById("inpTradeAsset").value;
    const side = document.getElementById("inpTradeSide").value;
    const qty = Math.abs(Number(document.getElementById("inpTradeQty").value || 0));
    const price = Number(document.getElementById("inpTradePrice").value || 0);
    const fee_jpy = Number(document.getElementById("inpTradeFee").value || 0);
    const note = document.getElementById("inpTradeNote").value.trim();

    if (qty <= 0 || price <= 0) {
      showToast("tradeToast", "数量と約定単価を入力してください");
      return;
    }

    if (id) {
      const idx = STATE.trades.findIndex((t) => t.id === id);
      if (idx >= 0) STATE.trades[idx] = { id, date, asset, side, qty, price, fee_jpy, note };
    } else {
      STATE.trades.push({ id: `tr_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`, date, asset, side, qty, price, fee_jpy, note });
    }
    recalcHoldingsFromTrades();
    saveLocalState();
    resetTradeForm();
    renderAll();
    try {
      const r = await pushHoldingsToGitHub();
      showToast("tradeToast", id ? `取引を修正しました (${r.msg})` : `取引を記録しました (${r.msg})`);
    } catch (_) {
      showToast("tradeToast", id ? "取引を修正・保有を再計算しました" : "取引を記録・保有を再計算しました");
    }
  });

  document.getElementById("tradeFilterPills").addEventListener("click", (e) => {
    if (!e.target.matches(".pill")) return;
    ACTIVE_TRADE_FILTER = e.target.dataset.tfilter;
    document.querySelectorAll("#tradeFilterPills .pill").forEach((p) => p.classList.toggle("active", p === e.target));
    renderTradeHistory();
  });

  document.getElementById("btnRecalcFromTrades").addEventListener("click", async () => {
    recalcHoldingsFromTrades();
    saveLocalState();
    renderAll();
    try {
      const r = await pushHoldingsToGitHub();
      showToast("tradeToast", `全履歴から保有数・平均単価を再計算しました (${r.msg})`);
    } catch (_) {
      showToast("tradeToast", "全履歴から保有数・平均単価を再計算しました");
    }
  });

  document.getElementById("tradeHistoryList").addEventListener("click", async (e) => {
    const editBtn = e.target.closest("[data-edit-trade]");
    if (editBtn) {
      const tr = STATE.trades.find((t) => t.id === editBtn.dataset.editTrade);
      if (!tr) return;
      document.getElementById("inpTradeId").value = tr.id;
      document.getElementById("inpTradeDate").value = tr.date || "";
      document.getElementById("inpTradeAsset").value = tr.asset;
      document.getElementById("tradePriceUnitLbl").textContent = priceUnitLabel(tr.asset);
      document.getElementById("inpTradeSide").value = tr.side;
      document.getElementById("inpTradeQty").value = tr.qty;
      document.getElementById("inpTradePrice").value = tr.price;
      document.getElementById("inpTradeFee").value = tr.fee_jpy || 0;
      document.getElementById("inpTradeNote").value = tr.note || "";
      document.getElementById("tradeFormTitle").textContent = "EDIT TRADE (取引を編集中)";
      document.getElementById("tradeEditBadge").textContent = "編集中";
      document.getElementById("btnSaveTrade").textContent = "💾 変更を保存";
      document.getElementById("btnCancelEditTrade").classList.remove("hidden");
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }

    const delBtn = e.target.closest("[data-del-trade]");
    if (delBtn) {
      if (!confirm("この取引履歴を削除しますか？")) return;
      STATE.trades = STATE.trades.filter((t) => t.id !== delBtn.dataset.delTrade);
      recalcHoldingsFromTrades();
      saveLocalState();
      renderAll();
      try { await pushHoldingsToGitHub(); } catch (_) {}
      showToast("tradeToast", "取引を削除し、保有数を再計算しました");
    }
  });

  // Analytics Pills
  document.getElementById("chart1Pills").addEventListener("click", (e) => {
    if (!e.target.matches(".pill")) return;
    ACTIVE_CHART1 = e.target.dataset.c1;
    document.querySelectorAll("#chart1Pills .pill").forEach((p) => p.classList.toggle("active", p === e.target));
    renderAnalytics();
  });

  document.getElementById("shapPairPills").addEventListener("click", (e) => {
    if (!e.target.matches(".pill")) return;
    ACTIVE_SHAP_PAIR = e.target.dataset.pair;
    document.querySelectorAll("#shapPairPills .pill").forEach((p) => p.classList.toggle("active", p === e.target));
    renderAnalytics();
  });

  // Settings Save & GitHub
  document.getElementById("btnSaveSettings").addEventListener("click", async () => {
    STATE.capital_jpy = Number(document.getElementById("inpCapitalV2").value || 3000000);
    STATE.boost_capital_jpy = Number(document.getElementById("inpCapitalBoost").value || 100000);
    STATE.boost_goal_jpy = Number(document.getElementById("inpGoalBoost").value || 500000);
    STATE.rebalance_threshold = Math.max(0.01, Number(document.getElementById("inpThreshold").value || 5) / 100);
    saveLocalState();
    renderAll();
    try {
      const r = await pushHoldingsToGitHub();
      showToast("ghToast", r.msg);
    } catch (_) {
      showToast("ghToast", "設定をスマホへ保存しました");
    }
  });

  document.getElementById("btnSaveGh").addEventListener("click", () => {
    const gh = {
      repo: document.getElementById("inpGhRepo").value.trim(),
      branch: document.getElementById("inpGhBranch").value.trim() || "main",
      token: document.getElementById("inpGhToken").value.trim(),
    };
    localStorage.setItem(GH_KEY, JSON.stringify(gh));
    showToast("ghToast", "GitHub同期設定を保存しました");
  });

  document.getElementById("btnPullGh").addEventListener("click", async () => {
    try {
      await pullHoldingsFromGitHub();
      showToast("ghToast", "☁️ GitHubから最新の保有数・取引履歴を読み込みました");
    } catch (err) {
      showToast("ghToast", `エラー: ${err.message}`);
    }
  });
}

async function boot() {
  const res = await fetch(`./data/latest.json?t=${Date.now()}`);
  DATA = await res.json();
  STATE = loadLocalState(DATA.default_user_config);
  wireEvents();
  resetTradeForm();
  renderAll();
  // 起動直後にリアルタイム為替＆暗号資産レートを取得し、以後30秒ごとに自動更新
  fetchLiveMarketQuotes(false);
  setInterval(() => fetchLiveMarketQuotes(false), 30000);
}

boot().catch((err) => {
  document.getElementById("actionList").innerHTML = `<div class="act-card urgent-close">データ読込エラー: ${err.message}</div>`;
});
