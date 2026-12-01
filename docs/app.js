// ==============================================================================
// Crossandra Terminal PWA — Smartphone Client Logic
//   - Instant local recalculation of Recommended Closes / Trims / Adds
//   - LocalStorage persistence + optional 1-tap GitHub REST API sync (data/holdings.json)
//   - Zero external chart libraries (pure responsive SVG glowing area charts)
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
let ACTIVE_FILTER = "all";
let ACTIVE_CHART1 = "usdjpy";
let ACTIVE_SHAP_PAIR = "USD/JPY";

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
      };
    }
  } catch (_) {}
  return JSON.parse(JSON.stringify(defaultCfg));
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

// ==================== SVG Glowing Area Chart ====================
function renderAreaChart(containerId, values, opts = {}) {
  const el = document.getElementById(containerId);
  if (!el || !values || values.length < 2) return;
  const stroke = opts.stroke || "#F4F4F5";
  const gradId = `g_${containerId}_${Math.random().toString(36).slice(2, 7)}`;
  const refValues = opts.refValues || null;
  const allVals = refValues ? values.concat(refValues.filter(Number.isFinite)) : values;
  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const padV = (maxV - minV) * 0.1 || 1;
  const lo = minV - padV;
  const hi = maxV + padV;

  const W = 440, H = 165, padL = 42, padR = 10, padT = 12, padB = 14;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const xAt = (i) => padL + (i / (values.length - 1)) * plotW;
  const yAt = (v) => padT + (1 - (v - lo) / (hi - lo)) * plotH;

  const pts = values.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
  const areaPts = `${padL},${H - padB} ${pts} ${(padL + plotW).toFixed(1)},${H - padB}`;

  let refPath = "";
  if (refValues) {
    const rPts = refValues.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
    refPath = `<polyline fill="none" stroke="#F87171" stroke-width="1.3" stroke-dasharray="4 3" points="${rPts}" opacity="0.85" />`;
  }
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
      ${refPath}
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

  // Header & Risk Dot
  const dot = document.getElementById("statusDot");
  dot.className = `status-dot ${DATA.risk_state.level}`;
  document.getElementById("modeBadge").textContent = st.mode === "BOOST" ? "BOOST" : "V2 LIVE";
  document.getElementById("strategySelect").value = st.key;
  document.getElementById("marketDateMeta").textContent = `更新 ${DATA.generated_at_jst}`;

  // Overview KPIs
  document.getElementById("kpiCapital").textContent = fmtYen(cap);
  const kpiRisk = document.getElementById("kpiRisk");
  kpiRisk.textContent = DATA.risk_state.label;
  kpiRisk.className = `kpi-val ${DATA.risk_state.level === "ok" ? "accent-green" : (DATA.risk_state.level === "warn" ? "accent-amber" : "accent-red")}`;
  document.getElementById("kpiMacro").textContent = `${DATA.macro.usdjpy} · ${DATA.macro.vix}`;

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

  // Build Action Cards (Include held assets even if target = 0 so "全決済" ALWAYS shows!)
  const assetSet = new Set(Object.keys(st.alloc));
  Object.entries(STATE.holdings).forEach(([a, q]) => {
    if (Math.abs(Number(q || 0)) > 1e-6 && DATA.prices[a]) assetSet.add(a);
  });
  const orderedAssets = ["USD/JPY", "EUR/USD", "GLD", "SPY", "TQQQ", "UPRO", "BTC", "ETH", "SOL", "SHY"].filter((a) => assetSet.has(a));

  let actionCount = 0;
  let closeCount = 0;
  const items = orderedAssets.map((asset) => {
    const pInfo = DATA.prices[asset];
    const tgtW = Number(st.alloc[asset] || 0);
    const curQty = Number(STATE.holdings[asset] || 0);
    const curYen = curQty * pInfo.jpy_unit;
    const curW = curYen / Math.max(cap, 1);
    const tgtYen = tgtW * cap;
    const tgtQty = tgtYen / Math.max(pInfo.jpy_unit, 1e-6);
    const diffQty = tgtQty - curQty;
    const diffYen = tgtYen - curYen;
    const act = classifyAction(curW, tgtW, th);
    if (act.isAction) actionCount++;
    if (act.isClose) closeCount++;
    return { asset, pInfo, tgtW, curQty, curYen, curW, tgtYen, tgtQty, diffQty, diffYen, act };
  });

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
      const execBtn = it.act.isAction
        ? `<button class="mini-exec-btn" data-exec-asset="${it.asset}" data-exec-qty="${it.tgtQty.toFixed(4)}">約定済にする</button>`
        : `<span class="card-meta">調整不要</span>`;
      return `
        <div class="act-card ${it.act.cardClass}">
          <div class="act-top">
            <div class="act-name-wrap">
              <span class="act-asset">${it.asset}</span>
              <span class="acct-tag">${ACCOUNT_MAP[it.asset] || "口座"}</span>
            </div>
            <span class="badge ${it.act.badge}">${it.act.label}</span>
          </div>
          <div class="act-mid mono">
            <span>現在: ${fmtQty(it.asset, it.curQty)} (${(it.curW * 100).toFixed(1)}%)</span>
            <span>推奨: ${fmtQty(it.asset, it.tgtQty)} (${(it.tgtW * 100).toFixed(1)}%)</span>
          </div>
          <div class="act-diff">
            <span class="mono ${diffColor}">売買差分: ${fmtQty(it.asset, it.diffQty, true)} (${fmtYen(it.diffYen, true)})</span>
            ${execBtn}
          </div>
        </div>
      `;
    }).join("");
  }

  // Account Balance Note
  const fxLev = Math.abs(st.alloc["USD/JPY"] || 0) + Math.abs(st.alloc["EUR/USD"] || 0);
  const spotSum = Object.entries(st.alloc).filter(([k]) => k !== "USD/JPY" && k !== "EUR/USD").reduce((s, [, v]) => s + Math.abs(v), 0);
  const cashPct = Math.max(0, 1 - spotSum) * 100;
  document.getElementById("accountGuideNote").textContent =
    st.mode === "V2"
      ? `現物枠 ${(spotSum * 100).toFixed(1)}% (借入0円) · 現金クッション ${cashPct.toFixed(1)}% · FX実レバ ${fxLev.toFixed(2)}倍 (必要証拠金目安 ${fmtYen((fxLev * cap) / 25)})`
      : `Boost枠 現物100%以内 (借入金利0円・強制ロスカット構造上ゼロ) · QQQ vs MA200: ${DATA.macro.qqq_dist_pct >= 0 ? "+" : ""}${DATA.macro.qqq_dist_pct}%`;

  // Render Tab 2: Holdings Editor & Stress Test
  renderHoldingsEditor(orderedAssets, items, cap);
  renderStressTest(items, cap);

  // Render Tab 3: Charts, SHAP, Triggers
  renderAnalytics();

  // Render Tab 4: Settings & Logs
  renderSettingsAndLogs();
}

function renderHoldingsEditor(orderedAssets, items, cap) {
  document.getElementById("holdingsSavedMeta").textContent = STATE.updated_at ? `保存: ${STATE.updated_at}` : "未保存";
  const byAsset = Object.fromEntries(items.map((it) => [it.asset, it]));
  const el = document.getElementById("holdingsEditor");
  el.innerHTML = orderedAssets.map((asset) => {
    const it = byAsset[asset];
    const step = it.pInfo.unit === "万通貨" ? "0.1" : (it.pInfo.unit === "株" ? "1" : (asset === "BTC" ? "0.001" : "0.01"));
    return `
      <div class="hold-row">
        <div>
          <div class="hold-info-name">${asset} <span class="acct-tag">${ACCOUNT_MAP[asset] || ""}</span></div>
          <div class="hold-info-sub mono">推奨 ${fmtQty(asset, it.tgtQty)} · 評価 ${fmtYen(it.curYen)}</div>
        </div>
        <div class="hold-input-wrap">
          <input type="number" inputmode="decimal" step="${step}" data-hold-input="${asset}" value="${Number(STATE.holdings[asset] || 0)}" />
          <span class="hold-unit">${it.pInfo.unit}</span>
        </div>
      </div>
    `;
  }).join("");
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

function renderAnalytics() {
  const ch = DATA.charts;
  if (ACTIVE_CHART1 === "usdjpy") {
    const v = ch.usdjpy_close;
    document.getElementById("chart1Title").textContent = "USD/JPY (90D)";
    document.getElementById("chart1Range").textContent = `${Math.min(...v).toFixed(2)} – ${Math.max(...v).toFixed(2)}`;
    renderAreaChart("chart1Svg", v, { stroke: "#F4F4F5", fmtAxis: (x) => x.toFixed(1) });
    document.getElementById("chart1Foot").textContent = `最新: ${DATA.macro.usdjpy}円 · 米10年債 ${DATA.macro.tnx}% · YC ${DATA.macro.yield_curve >= 0 ? "+" : ""}${DATA.macro.yield_curve}%`;
  } else if (ACTIVE_CHART1 === "btc") {
    const v = ch.btc_close;
    document.getElementById("chart1Title").textContent = "BTC/USDT 4H DAILY (90D)";
    document.getElementById("chart1Range").textContent = `$${Math.round(Math.min(...v)).toLocaleString()} – $${Math.round(Math.max(...v)).toLocaleString()}`;
    renderAreaChart("chart1Svg", v, { stroke: "#34D399", fmtAxis: (x) => `${(x / 1000).toFixed(0)}k` });
    document.getElementById("chart1Foot").textContent = `BTC 4H状態: ${DATA.triggers.BTC.don} · 3.5日撤退目安 $${DATA.triggers.BTC.stop_3_5d.toLocaleString()}`;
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

  // SHAP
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

  // Triggers
  const tr = DATA.triggers;
  document.getElementById("triggerList").innerHTML = `
    <div class="trig-row"><div class="trig-top"><span>QQQ (3倍ETFスイッチ)</span><span class="${tr.QQQ.risk_on ? "accent-green" : "accent-red"}">${tr.QQQ.risk_on ? "ON" : "避難OFF"}</span></div><div class="trig-sub"><span>MA200: $${tr.QQQ.ma200}</span><span>切替まで ${tr.QQQ.dist_ma200 >= 0 ? "+" : ""}${tr.QQQ.dist_ma200}%</span></div></div>
    <div class="trig-row"><div class="trig-top"><span>GLD (金ETF)</span><span class="mono">$${DATA.prices.GLD.usd}</span></div><div class="trig-sub"><span>MA50: $${tr.GLD.ma50} (${tr.GLD.dist_ma50 >= 0 ? "+" : ""}${tr.GLD.dist_ma50}%)</span><span>MA150: $${tr.GLD.ma150} (${tr.GLD.dist_ma150 >= 0 ? "+" : ""}${tr.GLD.dist_ma150}%)</span></div></div>
    <div class="trig-row"><div class="trig-top"><span>SPY (米国株ETF)</span><span class="mono">$${DATA.prices.SPY.usd}</span></div><div class="trig-sub"><span>MA50: $${tr.SPY.ma50} (${tr.SPY.dist_ma50 >= 0 ? "+" : ""}${tr.SPY.dist_ma50}%)</span><span>MA150: $${tr.SPY.ma150} (${tr.SPY.dist_ma150 >= 0 ? "+" : ""}${tr.SPY.dist_ma150}%)</span></div></div>
    ${["BTC", "ETH", "SOL"].map((c) => `
      <div class="trig-row">
        <div class="trig-top"><span>${c} 4H (${tr[c].bar_jst})</span><span class="mono accent-green">強度 ${tr[c].sig_pct}%</span></div>
        <div class="trig-sub"><span>7日高 $${tr[c].buy_7d.toLocaleString()} (${tr[c].dist_buy >= 0 ? "+" : ""}${tr[c].dist_buy}%)</span><span class="accent-red">撤退 $${tr[c].stop_3_5d.toLocaleString()} (${tr[c].dist_stop}%)</span></div>
      </div>
    `).join("")}
  `;
}

function renderSettingsAndLogs() {
  document.getElementById("inpCapitalV2").value = STATE.capital_jpy;
  document.getElementById("inpCapitalBoost").value = STATE.boost_capital_jpy;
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
      message: `chore: update holdings from mobile (${STATE.updated_at})`,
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
  STATE = { ...STATE, ...decoded, holdings: { ...STATE.holdings, ...(decoded.holdings || {}) } };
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

  // One-Tap "約定済にする" button inside Action List
  document.getElementById("actionList").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-exec-asset]");
    if (!btn) return;
    const asset = btn.dataset.execAsset;
    const qty = Number(btn.dataset.execQty);
    STATE.holdings[asset] = qty;
    saveLocalState();
    renderAll();
    try { await pushHoldingsToGitHub(); } catch (_) {}
  });

  // Holdings Live Input + Save + Apply All Target
  document.getElementById("holdingsEditor").addEventListener("change", (e) => {
    if (!e.target.matches("[data-hold-input]")) return;
    STATE.holdings[e.target.dataset.holdInput] = Number(e.target.value || 0);
    saveLocalState();
    renderAll();
  });

  document.getElementById("btnApplyTarget").addEventListener("click", () => {
    const st = getActiveStrat();
    const cap = getActiveCapital();
    Object.keys(STATE.holdings).forEach((a) => {
      if (a in st.alloc && DATA.prices[a]) {
        const q = (Number(st.alloc[a]) * cap) / Math.max(DATA.prices[a].jpy_unit, 1e-6);
        const unit = DATA.prices[a].unit;
        const dec = unit === "万通貨" ? 2 : (unit === "株" ? 1 : (a === "BTC" ? 4 : 3));
        STATE.holdings[a] = Number(q.toFixed(dec));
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
    saveLocalState();
    renderAll();
    try {
      const r = await pushHoldingsToGitHub();
      showToast("saveToast", r.msg);
    } catch (err) {
      showToast("saveToast", `スマホ保存済 / GitHub同期エラー: ${err.message}`);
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
      showToast("ghToast", "☁️ GitHubから最新の保有数を読み込みました");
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
  renderAll();
}

boot().catch((err) => {
  document.getElementById("actionList").innerHTML = `<div class="act-card urgent-close">データ読込エラー: ${err.message}</div>`;
});
