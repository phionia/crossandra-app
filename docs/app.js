// ==============================================================================
// Crossandra Terminal PWA — Complete Edition
//   - 4-Tab Clean UI (概要 / 保有[保有中・履歴/税金・リスク診断] / 分析 / 設定)
//   - Live FX (USD/JPY, EUR/USD) & Crypto (BTC, ETH, SOL) real-time ticker & repricing
//   - DEMO / LIVE dual mode + Personal Equity Curve tracking
//   - Trade History CRUD + Weighted Avg Cost + Annual Realized PnL & JP Tax/Dependent Checker
//   - Savings Lock (e.g. 150k JPY untouchable) + 500k JPY Countdown
//   - Weekly Major Economic Event Alert Banner (FOMC / US CPI / NFP / BOJ)
//   - Full Colab V2 + Boost V1 analytics + Optional Urgent-Only Push Notification toggle
// ==============================================================================

const LS_KEY = "crossandra_terminal_state_v2";
const GH_KEY = "crossandra_github_sync_v1";

const ACCOUNT_MAP = {
  "USD/JPY": "国内FX",
  "EUR/USD": "国内FX",
  "GLD": "新NISA",
  "SPY": "新NISA",
  "QQQ": "新NISA",
  "IWM": "特定/NISA",
  "EWJ": "特定/NISA",
  "TQQQ": "特定口座",
  "SOXL": "特定口座",
  "UPRO": "特定口座",
  "UGL": "特定口座",
  "TMF": "特定口座",
  "MTUM": "米国ETF",
  "QUAL": "米国ETF",
  "USMV": "米国ETF",
  "SHY": "待機債",
  "SLV": "COMMOD/CTA",
  "CPER": "COMMOD6",
  "DBA": "COMMOD6",
  "GDX": "COMMOD6",
  "DBC": "CTA/ETF",
  "TLT": "CTA/ETF",
  "IEF": "CTA/ETF",
  "EFA": "HRP14",
  "EEM": "HRP14",
  "EWH": "HRP14",
  "VNQ": "HRP14",
  "DVY": "HRP14",
  "BRK-B": "HRP14",
  "LQD": "HRP14",
  "HYG": "HRP14",
  "USO": "HRP14",
  "XLK": "セクター",
  "XLF": "セクター",
  "XLE": "セクター",
  "XLV": "セクター",
  "XLI": "セクター",
  "XLP": "セクター",
  "XLU": "セクター",
  "BTC": "仮想通貨",
  "ETH": "仮想通貨",
  "SOL": "仮想通貨",
};

const ASSET_CATEGORY = {
  "USD/JPY": "FX",
  "EUR/USD": "FX",
  "BTC": "CRYPTO",
  "ETH": "CRYPTO",
  "SOL": "CRYPTO",
};

const CORE_ASSETS = ["USD/JPY", "EUR/USD", "GLD", "SPY", "TQQQ", "UPRO", "BTC", "ETH", "SOL", "SHY"];
const ALL_ASSETS = [
  "USD/JPY", "EUR/USD", "SPY", "QQQ", "IWM", "EWJ", "GLD", "SLV", "CPER", "DBA", "GDX", "DBC", "TLT", "IEF", "SHY",
  "TQQQ", "SOXL", "UPRO", "UGL", "TMF", "MTUM", "QUAL", "USMV", "BTC", "ETH", "SOL",
  "EFA", "EEM", "EWH", "VNQ", "DVY", "BRK-B", "LQD", "HYG", "USO",
  "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU",
];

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

// 主要経済指標スケジュール (FOMC / 日銀会合 + 毎月第1金曜の米雇用統計・中旬の米CPIを自動算出)
const FIXED_ECON_EVENTS = [
  { date: "2026-12-09", label: "FOMC 政策金利発表 (28:00 JST)" },
  { date: "2026-12-18", label: "日銀 金融政策決定会合 (昼頃)" },
  { date: "2027-01-27", label: "FOMC 政策金利発表" },
  { date: "2027-01-22", label: "日銀 金融政策決定会合" },
  { date: "2027-03-17", label: "FOMC 政策金利発表" },
  { date: "2027-03-19", label: "日銀 金融政策決定会合" },
  { date: "2027-04-28", label: "FOMC 政策金利発表" },
  { date: "2027-04-30", label: "日銀 金融政策決定会合" },
  { date: "2027-06-16", label: "FOMC 政策金利発表" },
  { date: "2027-06-18", label: "日銀 金融政策決定会合" },
];

let DATA = null;
let STATE = null;
let LIVE_QUOTES = { usdjpy: null, eurusd: null, btc: null, eth: null, sol: null, updatedAt: null, source: "" };
let ACTIVE_FILTER = "all";
let ACTIVE_HOLD_SUB = "autobot";
let ACTIVE_STRAT_GEN = "NEW";
let ACTIVE_BOT_GEN = "NEW";
let ACTIVE_BOT_METRIC = "COMMON";
let BOT_RANGE_FROM = "";
let BOT_RANGE_TO = "";
let ACTIVE_RES_GEN = "NEW";
let ACTIVE_EXEC_SLEEVE = "stockml_v3_jp5";
let ACTIVE_PAPER_BOT = "stockml_v3_all";

const NEW_STRAT_OPTIONS = [
  { key: "stockml_v3_all",        label: "★新V3.4 E3統合マスター (US R04×CTA+JP5+HRP13+COMMOD6)" },
  { key: "stockml_v3_us_r04_cta", label: "★新V3.4 米国株 R-04×CTA自動循環 (Stage1勝者)" },
  { key: "stockml_v3_commod6",    label: "★新V3.4 COMMOD6実物資産 (HRP50%+SE11 50%)" },
  { key: "stockml_v3_us_r04",     label: "新V3.4 米国株 R-04(L=3) 現金退避基準" },
  { key: "stockml_v3_jp5",        label: "新V3.4 日本株5本柱 (+SE11/MF8/権利落ち除外)" },
  { key: "stockml_v3_cta",        label: "新V3.4 CTA_NE6_VT12" },
  { key: "stockml_v3_hrp14",      label: "新V3.4 13本因果HRP (全体VT10%・無ヘッジ統一)" },
  { key: "sat_v31_ladder",        label: "🚀[攻めサテライト] LADDER_10M (1.6xラチェット・100万〜)" },
  { key: "sat_v31_taxopt",        label: "🚀[攻めサテライト] TAX_OPT (分離課税のみ・1.3x)" },
];

const LEGACY_STRAT_OPTIONS = [
  { key: "v3_grand_master", label: "旧V3.0 グランドマスター (4軸装甲+MOT)" },
  { key: "v3_hrp14_small",  label: "旧V3.0 14本因果HRP (MOT付)" },
  { key: "jp_short_term",   label: "旧日本株 短期6エンジン (翌朝発注票)" },
  { key: "jp_short_meta",   label: "🧪[シャドウ] 旧日本株×メタラベリングAI" },
  { key: "v3_fx_full",      label: "FX V3.0 フル (17特徴+Carry+月末+COT)" },
  { key: "v3_fx_meta",      label: "🧪[シャドウ] FX V3.0×メタラベリングAI" },
  { key: "v2_hrp",          label: "旧Crossandra V2 (HRP 守備)" },
  { key: "v2_hrp_3a",       label: "旧Crossandra V2 (3資産 BTC無)" },
  { key: "v2_simple",       label: "旧Crossandra V2 (SIMPLE 攻め)" },
  { key: "boost_blend",     label: "Boost V1 (米国3x50 + 暗号50)" },
  { key: "boost_us3x",      label: "Boost V1 (米国3倍MA200のみ)" },
  { key: "boost_crypto",    label: "Boost V1 (暗号3強4Hのみ)" },
];

function isNewGenKey(key) {
  const k = String(key || "");
  return k.startsWith("stockml_v3_") || k.startsWith("sat_v31_");
}

function syncStrategyDropdown() {
  const sel = document.getElementById("strategySelect");
  if (!sel || !DATA?.strategies) return;
  const hasNewData = NEW_STRAT_OPTIONS.some((o) => DATA.strategies[o.key] && Object.keys(DATA.strategies[o.key].alloc || {}).length > 0);
  if (ACTIVE_STRAT_GEN === "NEW" && !hasNewData) ACTIVE_STRAT_GEN = "LEGACY";

  document.querySelectorAll("#stratGenPills .pill").forEach((p) => p.classList.toggle("active", p.dataset.sgen === ACTIVE_STRAT_GEN));
  const list = (ACTIVE_STRAT_GEN === "NEW" ? NEW_STRAT_OPTIONS : LEGACY_STRAT_OPTIONS).filter((o) => DATA.strategies[o.key]);
  sel.innerHTML = list.map((o) => `<option value="${o.key}">${o.label}</option>`).join("");
  if (list.some((o) => o.key === STATE.active_strategy)) {
    sel.value = STATE.active_strategy;
  } else if (list.length > 0) {
    STATE.active_strategy = list[0].key;
    sel.value = list[0].key;
  }
}
let ACTIVE_TRADE_FILTER = "ALL";
let ACTIVE_CHART1 = "usdjpy";
let ACTIVE_SHAP_PAIR = "USD/JPY";
let ACTIVE_PERF_PERIOD = "r1m";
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
  if (asset === "USD/JPY" || asset.endsWith(".T") || DATA?.prices?.[asset]?.currency === "JPY") return "円";
  return "USD";
}

function assetDisplayName(asset) {
  const nm = DATA?.prices?.[asset]?.name;
  if (nm && asset.endsWith(".T")) return `${asset.slice(0, -2)} ${nm}`;
  return asset;
}

function isDemoMode() {
  return (STATE?.account_mode || "DEMO") === "DEMO";
}

function getActiveHoldings() {
  return isDemoMode() ? STATE.demo_holdings : STATE.holdings;
}

function getActiveAvgCost() {
  return isDemoMode() ? STATE.demo_avg_cost : STATE.avg_cost;
}

function getActiveTrades() {
  return isDemoMode() ? STATE.demo_trades : STATE.trades;
}

function setActiveTrades(arr) {
  if (isDemoMode()) STATE.demo_trades = arr;
  else STATE.trades = arr;
}

function getActiveEquityHistory() {
  return isDemoMode() ? STATE.demo_equity_history : STATE.equity_history;
}

function getLivePrice(asset) {
  const base = DATA?.prices?.[asset] || { usd: 0, jpy_unit: 1, unit: "" };
  if (asset.endsWith(".T") || base.currency === "JPY") {
    return { quote: Number(base.jpy_unit || base.usd || 0), jpy_unit: Number(base.jpy_unit || base.usd || 0), unit: base.unit || "株" };
  }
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
  const isJpyStock = asset.endsWith(".T") || DATA?.prices?.[asset]?.currency === "JPY";
  let pnlJpy = 0;
  if (asset === "USD/JPY") {
    pnlJpy = q * 10000 * (p.quote - c);
  } else if (asset === "EUR/USD") {
    pnlJpy = q * 10000 * (p.quote - c) * usdjpy;
  } else if (isJpyStock) {
    pnlJpy = q * (p.quote - c);
  } else {
    pnlJpy = q * (p.quote - c) * usdjpy;
  }
  const costBasisJpy = asset === "USD/JPY"
    ? Math.abs(q) * 10000 * c
    : (asset === "EUR/USD" ? Math.abs(q) * 10000 * c * usdjpy : (isJpyStock ? Math.abs(q) * c : Math.abs(q) * c * usdjpy));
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

function makeZeroMap() {
  return Object.fromEntries(ALL_ASSETS.map((a) => [a, 0.0]));
}

function loadLocalState(defaultCfg) {
  const base = {
    capital_jpy: 3000000,
    active_strategy: "boost_blend",
    include_crypto: true,
    rebalance_threshold: 0.05,
    boost_capital_jpy: 100000,
    boost_goal_jpy: 500000,
    boost_mode: "BLEND_50_50",
    account_mode: "DEMO",
    total_savings_jpy: 60000,
    locked_reserve_jpy: 150000,
    monthly_deposit_jpy: 25000,
    annual_parttime_jpy: 300000,
    alert_only_notify: false,
    ...defaultCfg,
    holdings: makeZeroMap(),
    avg_cost: makeZeroMap(),
    trades: [],
    equity_history: [],
    demo_holdings: makeZeroMap(),
    demo_avg_cost: makeZeroMap(),
    demo_trades: [],
    demo_equity_history: [],
  };
  try {
    const raw = localStorage.getItem(LS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        ...base,
        ...parsed,
        holdings: { ...makeZeroMap(), ...(parsed.holdings || {}) },
        avg_cost: { ...makeZeroMap(), ...(parsed.avg_cost || {}) },
        trades: Array.isArray(parsed.trades) ? parsed.trades : [],
        equity_history: Array.isArray(parsed.equity_history) ? parsed.equity_history : [],
        demo_holdings: { ...makeZeroMap(), ...(parsed.demo_holdings || {}) },
        demo_avg_cost: { ...makeZeroMap(), ...(parsed.demo_avg_cost || {}) },
        demo_trades: Array.isArray(parsed.demo_trades) ? parsed.demo_trades : [],
        demo_equity_history: Array.isArray(parsed.demo_equity_history) ? parsed.demo_equity_history : [],
      };
    }
  } catch (_) {}
  return base;
}

function saveLocalState() {
  STATE.updated_at = new Date().toLocaleString("ja-JP", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  localStorage.setItem(LS_KEY, JSON.stringify(STATE));
}

function getActiveStrat() {
  const fallback = "v3_grand_master" in DATA.strategies ? "v3_grand_master" : "v2_hrp";
  const key = STATE.active_strategy in DATA.strategies ? STATE.active_strategy : fallback;
  return { key, ...DATA.strategies[key] };
}

function getActiveCapital() {
  const st = getActiveStrat();
  return st.mode === "BOOST" ? Number(STATE.boost_capital_jpy || 100000) : Number(STATE.capital_jpy || 3000000);
}

// ==================== Economic Event Alert Banner ====================
function renderEconBanner() {
  const now = new Date();
  const today0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const events = FIXED_ECON_EVENTS.slice();

  // 当月・翌月の第1金曜 (米雇用統計) と 13日前後 (米CPI目安) を自動生成
  for (let mOff = 0; mOff <= 1; mOff++) {
    const y = now.getFullYear();
    const m = now.getMonth() + mOff;
    const firstDay = new Date(y, m, 1);
    const offsetFri = (5 - firstDay.getDay() + 7) % 7;
    const nfpDate = new Date(y, m, 1 + offsetFri);
    events.push({ date: nfpDate.toISOString().slice(0, 10), label: "米雇用統計 NFP (21:30/22:30 JST)" });
    const cpiDate = new Date(y, m, 13);
    if (cpiDate.getDay() === 0) cpiDate.setDate(14);
    if (cpiDate.getDay() === 6) cpiDate.setDate(15);
    events.push({ date: cpiDate.toISOString().slice(0, 10), label: "米CPI 消費者物価指数 目安" });
  }

  const upcoming = events
    .map((ev) => {
      const d = new Date(`${ev.date}T00:00:00`);
      const diffDays = Math.round((d - today0) / 86400000);
      return { ...ev, diffDays };
    })
    .filter((ev) => ev.diffDays >= 0 && ev.diffDays <= 7)
    .sort((a, b) => a.diffDays - b.diffDays);

  const banner = document.getElementById("econBanner");
  const txt = document.getElementById("econBannerText");
  if (upcoming.length > 0) {
    const top = upcoming[0];
    const when = top.diffDays === 0 ? "本日" : (top.diffDays === 1 ? "明日" : `${top.diffDays}日後 (${top.date.slice(5)})`);
    banner.classList.add("alert");
    txt.textContent = `⚠️ 要注意イベント [${when}] ${top.label} — スプレッド拡大注意`;
  } else {
    banner.classList.remove("alert");
    txt.textContent = "📅 今週の大型経済指標(FOMC/雇用統計/CPI/日銀)なし · 通常運転";
  }
}

// ==================== Real-Time FX & Crypto Fetcher ====================
async function fetchLiveMarketQuotes(manual = false) {
  const badge = document.getElementById("liveTimeBadge");
  if (manual && badge) badge.textContent = "取得中...";

  let gotRealtimeJpy = false;

  // 1. Primary Real-Time FX: Coinbase Exchange Rates (~1分更新, CORS対応, 実勢との誤差1〜2銭)
  const fxPromise = (async () => {
    try {
      const r = await fetch("https://api.coinbase.com/v2/exchange-rates?currency=USD", { cache: "no-store" });
      if (r.ok) {
        const j = await r.json();
        const jpy = Number(j?.data?.rates?.JPY);
        const eur = Number(j?.data?.rates?.EUR);
        if (Number.isFinite(jpy) && jpy > 50 && jpy < 400) {
          LIVE_QUOTES.usdjpy = jpy;
          LIVE_QUOTES.source = "Coinbase FX";
          gotRealtimeJpy = true;
        }
        if (Number.isFinite(eur) && eur > 0.3 && eur < 3.0) {
          LIVE_QUOTES.eurusd = 1 / eur;
        }
        if (gotRealtimeJpy) return;
      }
    } catch (_) {}
  })();

  // 2. Real-Time Tick-by-Tick Crypto + EUR/USD + BTCJPY/BTCUSDT fallback for USD/JPY
  const binancePromise = (async () => {
    try {
      const syms = encodeURIComponent(JSON.stringify(["BTCUSDT", "ETHUSDT", "SOLUSDT", "EURUSDT", "BTCJPY"]));
      const r = await fetch(`https://data-api.binance.vision/api/v3/ticker/price?symbols=${syms}`, { cache: "no-store" });
      if (r.ok) {
        const arr = await r.json();
        let btcUsdt = null;
        let btcJpy = null;
        arr.forEach((item) => {
          const p = Number(item.price);
          if (!Number.isFinite(p) || p <= 0) return;
          if (item.symbol === "BTCUSDT") { LIVE_QUOTES.btc = p; btcUsdt = p; }
          if (item.symbol === "ETHUSDT") LIVE_QUOTES.eth = p;
          if (item.symbol === "SOLUSDT") LIVE_QUOTES.sol = p;
          if (item.symbol === "EURUSDT") LIVE_QUOTES.eurusd = p;
          if (item.symbol === "BTCJPY") btcJpy = p;
        });
        // Coinbase失敗時は Binance BTCJPY/BTCUSDT でリアルタイムUSD/JPYを算出
        if (!gotRealtimeJpy && btcUsdt && btcJpy) {
          const impliedJpy = btcJpy / btcUsdt;
          if (Number.isFinite(impliedJpy) && impliedJpy > 50 && impliedJpy < 400) {
            LIVE_QUOTES.usdjpy = impliedJpy;
            LIVE_QUOTES.source = "Binance FX";
            gotRealtimeJpy = true;
          }
        }
      }
    } catch (_) {}
  })();

  await Promise.all([fxPromise, binancePromise]);

  // 3. Emergency Fallback (if both Coinbase & Binance fail)
  if (!gotRealtimeJpy) {
    try {
      const r3 = await fetch("https://open.er-api.com/v6/latest/USD", { cache: "no-store" });
      if (r3.ok) {
        const j3 = await r3.json();
        if (j3?.rates?.JPY) { LIVE_QUOTES.usdjpy = Number(j3.rates.JPY); LIVE_QUOTES.source = "ER-API"; }
        if (!LIVE_QUOTES.eurusd && j3?.rates?.EUR) LIVE_QUOTES.eurusd = 1 / Number(j3.rates.EUR);
      }
    } catch (_) {}
  }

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

// ==================== SVG Glowing Area Chart ====================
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
  const padV = (maxV - minV) * 0.1 || Math.max(Math.abs(maxV) * 0.05, 1);
  const lo = minV - padV;
  const hi = maxV + padV;

  const W = 440, H = opts.height || 165, padL = 48, padR = 10, padT = 12, padB = 14;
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

// ==================== Trade History & Annual Realized PnL / Tax Engine ====================
function analyzeTradesAndPositions(trades) {
  const sorted = (trades || []).slice().sort((a, b) => (a.date || "").localeCompare(b.date || ""));
  const posQty = makeZeroMap();
  const posAvg = makeZeroMap();
  const usdjpy = LIVE_QUOTES.usdjpy || DATA?.macro?.usdjpy || 150;
  const curYear = String(new Date().getFullYear());

  let realizedTokuteiYear = 0; // FX + 米国ETF (20.315% 申告分離)
  let realizedCryptoYear = 0;  // 仮想通貨 (雑所得)
  let realizedTotalAll = 0;

  sorted.forEach((t) => {
    const a = t.asset;
    const rawQ = Math.abs(Number(t.qty || 0));
    const px = Number(t.price || 0);
    const fee = Number(t.fee_jpy || 0);
    if (!a || rawQ <= 0) return;

    const dq = t.side === "SELL" ? -rawQ : rawQ;
    const curQ = posQty[a] || 0;
    const curAvg = posAvg[a] || 0;
    const nextQ = curQ + dq;
    let tradeRealizedJpy = 0;

    if (curQ !== 0 && (curQ * dq < 0)) {
      const closedAbs = Math.min(Math.abs(curQ), Math.abs(dq));
      const sign = curQ > 0 ? 1 : -1;
      if (a === "USD/JPY") {
        tradeRealizedJpy = sign * closedAbs * 10000 * (px - curAvg) - fee;
      } else if (a === "EUR/USD") {
        tradeRealizedJpy = sign * closedAbs * 10000 * (px - curAvg) * usdjpy - fee;
      } else {
        tradeRealizedJpy = sign * closedAbs * (px - curAvg) * usdjpy - fee;
      }
      realizedTotalAll += tradeRealizedJpy;
      if ((t.date || "").startsWith(curYear)) {
        if (ASSET_CATEGORY[a] === "CRYPTO") realizedCryptoYear += tradeRealizedJpy;
        else realizedTokuteiYear += tradeRealizedJpy;
      }
    } else if (fee > 0) {
      realizedTotalAll -= fee;
      if ((t.date || "").startsWith(curYear)) {
        if (ASSET_CATEGORY[a] === "CRYPTO") realizedCryptoYear -= fee;
        else realizedTokuteiYear -= fee;
      }
    }

    if (Math.abs(nextQ) < 1e-8) {
      posQty[a] = 0;
      posAvg[a] = 0;
    } else if (curQ === 0 || (curQ > 0 && dq > 0) || (curQ < 0 && dq < 0)) {
      const totalAbs = Math.abs(curQ) + Math.abs(dq);
      posAvg[a] = ((Math.abs(curQ) * curAvg) + (Math.abs(dq) * px)) / totalAbs;
      posQty[a] = nextQ;
    } else if ((curQ > 0 && nextQ > 0) || (curQ < 0 && nextQ < 0)) {
      posQty[a] = nextQ;
    } else {
      posQty[a] = nextQ;
      posAvg[a] = px;
    }
  });

  return { posQty, posAvg, realizedTokuteiYear, realizedCryptoYear, realizedTotalAll, curYear };
}

function recalcHoldingsFromTrades() {
  const res = analyzeTradesAndPositions(getActiveTrades());
  const h = getActiveHoldings();
  const c = getActiveAvgCost();
  ALL_ASSETS.forEach((a) => {
    h[a] = Number((res.posQty[a] || 0).toFixed(6));
    c[a] = Number((res.posAvg[a] || 0).toFixed(4));
  });
}

function recordEquitySnapshot(cap, totalRealized, totalUnrealized) {
  const hist = getActiveEquityHistory();
  const today = new Date().toISOString().slice(0, 10);
  const val = Math.round(cap + totalRealized + totalUnrealized);
  const idx = hist.findIndex((p) => p.date === today);
  if (idx >= 0) hist[idx].equity = val;
  else hist.push({ date: today, equity: val });
  if (hist.length > 180) hist.splice(0, hist.length - 180);
}

// ==================== Render All Views ====================
function renderAll() {
  syncStrategyDropdown();
  const st = getActiveStrat();
  const cap = getActiveCapital();
  const th = Number(STATE.rebalance_threshold || 0.05);
  const holdings = getActiveHoldings();
  const avgCost = getActiveAvgCost();
  const trades = getActiveTrades();
  const demo = isDemoMode();
  const modeTag = demo ? "DEMO" : "LIVE";

  renderLiveTicker();
  renderEconBanner();
  renderTodayPulse();

  // Header & Mode Toggle
  document.getElementById("statusDot").className = `status-dot ${DATA.risk_state.level}`;
  const modeBtn = document.getElementById("btnToggleAccountMode");
  modeBtn.textContent = demo ? "🧪 DEMO" : "🟢 LIVE";
  modeBtn.className = `acct-mode-btn ${demo ? "demo" : "live"}`;
  document.getElementById("statusCardLabel").textContent = `PORTFOLIO STATUS (${modeTag})`;
  document.getElementById("equityChartLabel").textContent = `MY EQUITY CURVE (${modeTag})`;
  document.getElementById("holdingsCardTitle").textContent = `MY ACTIVE HOLDINGS (${modeTag})`;
  document.getElementById("marketDateMeta").textContent = `更新 ${DATA.generated_at_jst}`;

  // Trade Analysis for Realized PnL & Tax
  const trStats = analyzeTradesAndPositions(trades);

  // Build Action Cards (Include JP stocks dynamically when selected!)
  const assetSet = new Set(Object.keys(st.alloc));
  Object.entries(holdings).forEach(([a, q]) => {
    if (Math.abs(Number(q || 0)) > 1e-6 && DATA.prices[a]) assetSet.add(a);
  });
  const orderedAssets = [
    ...ALL_ASSETS.filter((a) => assetSet.has(a)),
    ...Array.from(assetSet).filter((a) => !ALL_ASSETS.includes(a) && DATA.prices[a]).sort(),
  ];

  let actionCount = 0;
  let closeCount = 0;
  let totalUnrealizedJpy = 0;

  const items = orderedAssets.map((asset) => {
    const pLive = getLivePrice(asset);
    const tgtW = Number(st.alloc[asset] || 0);
    const prevW = st.alloc_prev ? Number(st.alloc_prev[asset] ?? tgtW) : tgtW;
    const deltaW = tgtW - prevW;
    const curQty = Number(holdings[asset] || 0);
    const curCost = Number(avgCost[asset] || 0);
    const curYen = curQty * pLive.jpy_unit;
    const curW = curYen / Math.max(cap, 1);
    const tgtYen = tgtW * cap;
    const tgtQty = tgtYen / Math.max(pLive.jpy_unit, 1e-6);
    const diffQty = tgtQty - curQty;
    const diffYen = tgtYen - curYen;
    const act = classifyAction(curW, tgtW, th);
    const pnl = calcUnrealizedPnlJpy(asset, curQty, curCost);
    totalUnrealizedJpy += pnl.pnlJpy;
    if (act.isAction) actionCount++;
    if (act.isClose) closeCount++;
    return { asset, pLive, tgtW, prevW, deltaW, curQty, curCost, curYen, curW, tgtYen, tgtQty, diffQty, diffYen, act, pnl };
  });

  // Overview KPIs
  document.getElementById("kpiCapital").textContent = fmtYen(cap);
  const kpiRisk = document.getElementById("kpiRisk");
  kpiRisk.textContent = DATA.risk_state.label;
  kpiRisk.className = `kpi-val ${DATA.risk_state.level === "ok" ? "accent-green" : (DATA.risk_state.level === "warn" ? "accent-amber" : "accent-red")}`;

  const kpiUnr = document.getElementById("kpiUnrealized");
  kpiUnr.textContent = fmtYen(totalUnrealizedJpy, true);
  kpiUnr.className = `kpi-val mono ${totalUnrealizedJpy > 0 ? "accent-green" : (totalUnrealizedJpy < 0 ? "accent-red" : "")}`;

  // Savings Lock & 500k Countdown
  const totalSav = Number(STATE.total_savings_jpy || 0);
  const locked = Number(STATE.locked_reserve_jpy || 0);
  const monthly = Math.max(Number(STATE.monthly_deposit_jpy || 0), 0);
  const goal = Number(STATE.boost_goal_jpy || 500000);
  const surplus = Math.max(0, totalSav - locked);
  const pct = totalSav < locked
    ? Math.min(100, (totalSav / Math.max(locked, 1)) * 100)
    : Math.min(100, (surplus / Math.max(goal, 1)) * 100);

  const lockRem = Math.max(0, locked - totalSav);
  const goalRem = Math.max(0, goal - surplus);
  const monthsToLock = monthly > 0 ? Math.ceil(lockRem / monthly) : null;
  const monthsToGoal = monthly > 0 ? Math.ceil((lockRem + goalRem) / monthly) : null;

  document.getElementById("savingsGuardTitle").textContent = totalSav < locked
    ? `🛡️ 死守資金ロック達成まで (${fmtYen(totalSav)} / ${fmtYen(locked)})`
    : `🚀 目標50万円カウントダウン (余剰 ${fmtYen(surplus)} / ${fmtYen(goal)})`;
  document.getElementById("bpPct").textContent = `${pct.toFixed(1)}%`;
  document.getElementById("bpFill").style.width = `${pct}%`;
  document.getElementById("savingsGuardDetail").textContent = totalSav < locked
    ? `死守枠 ${fmtYen(locked)} を確保中 (残 ${fmtYen(lockRem)}${monthsToLock ? ` · 月${fmtYen(monthly)}積立で約${monthsToLock}ヶ月` : ""}) · 運用余剰: ¥0 (今はDEMO推奨)`
    : `死守枠 ${fmtYen(locked)} 保護済 · 運用可能余剰: ${fmtYen(surplus)}${monthsToGoal ? ` · 50万達成まであと約${monthsToGoal}ヶ月` : ""}`;

  // My Equity Curve
  const eqHist = getActiveEquityHistory();
  const curEquity = Math.round(cap + trStats.realizedTotalAll + totalUnrealizedJpy);
  const eqVals = eqHist.length >= 2
    ? eqHist.map((p) => p.equity)
    : [cap, curEquity];
  const baseLine = eqVals.map(() => cap);
  renderAreaChart("equityCurveSvg", eqVals, {
    stroke: curEquity >= cap ? "#34D399" : "#F87171",
    refs: [{ values: baseLine, color: "#5E5E67" }],
    height: 125,
    fmtAxis: (v) => `${(v / 1e4).toFixed(1)}万`,
  });
  const totalPnl = curEquity - cap;
  const totalPnlPct = cap > 0 ? (totalPnl / cap) * 100 : 0;
  document.getElementById("equityCurveFoot").textContent =
    `現在評価: ${fmtYen(curEquity)} (${fmtYen(totalPnl, true)} / ${totalPnlPct >= 0 ? "+" : ""}${totalPnlPct.toFixed(2)}%) · 記録数: ${eqHist.length}日`;

  // Sort Actions: Close/Reverse -> Trim -> Add -> Hold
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
        ? `<button class="mini-exec-btn" data-exec-asset="${it.asset}" data-exec-diff="${it.diffQty.toFixed(4)}">約定を記録</button>`
        : `<span class="card-meta">調整不要</span>`;
      return `
        <div class="act-card ${it.act.cardClass}">
          <div class="act-top">
            <div class="act-name-wrap">
              <span class="act-asset">${assetDisplayName(it.asset)}</span>
              <span class="acct-tag">${ACCOUNT_MAP[it.asset] || (it.asset.endsWith(".T") ? "日本株" : "口座")}</span>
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

  // Account & FX Margin Guide
  const fxLev = Math.abs(st.alloc["USD/JPY"] || 0) + Math.abs(st.alloc["EUR/USD"] || 0);
  const nisaYen = ((st.alloc["GLD"] || 0) + (st.alloc["SPY"] || 0)) * cap;
  const cryptoYen = ((st.alloc["BTC"] || 0) + (st.alloc["ETH"] || 0) + (st.alloc["SOL"] || 0)) * cap;
  const spotSum = Object.entries(st.alloc).filter(([k]) => k !== "USD/JPY" && k !== "EUR/USD").reduce((s, [, v]) => s + Math.abs(v), 0);
  const cashPct = Math.max(0, 1 - spotSum);
  const fxReqMargin = (fxLev * cap) / 25.0;
  const fxSafeMargin = Math.max(fxReqMargin * 3.0, cap * 0.18);

  const guideEl = document.getElementById("accountGuideNote");
  if (st.mode === "V3_NEW" && DATA.stockml_v3 && DATA.stockml_v3.r04_state) {
    const r04 = DATA.stockml_v3.r04_state;
    const m27 = DATA.stockml_v3.monitors_2027 || {};
    const q06 = m27.q06_signals || {};
    guideEl.innerHTML = `
      <div><strong>[✨新V3.0 確定版 (2026-12-08)]</strong> 米国R-04(L=3): <strong>${(r04.w_r04_us * 100).toFixed(0)}%</strong> (危機確率 ${(r04.p_crisis_3d * 100).toFixed(1)}% · 下限35%) · 退避キャッシュ <strong>${fmtYen(cashPct * cap)}</strong> (${(cashPct * 100).toFixed(1)}%)</div>
      <div><strong>[2027+非侵襲監視]</strong> Q-06b株比目安 <strong>${Math.round((m27.q06_eq_target || 0) * 100)}%</strong> (G:${q06.growth ? "○" : "×"}/C:${q06.credit ? "○" : "×"}/YC:${q06.yield_curve ? "○" : "×"}) · Sheaf Lmin: <strong>${m27.sheaf_frustration_lmin ?? "--"}</strong></div>
    `;
  } else if (st.mode === "V3" && DATA.v3) {
    const arm = DATA.v3.armors;
    const hrp = DATA.v3.hrp14;
    const hedgeYen = st.key === "v3_hrp14_small" ? cap * (hrp.usd_hedge_frac || 0) * (arm.w_mot || 1) : 0;
    guideEl.innerHTML = `
      <div><strong>[Crossandra V3.0 4軸物理装甲]</strong> 米国装甲: <strong>${arm.w_us_final.toFixed(2)}</strong> (SPD ${arm.w_spd.toFixed(2)} / Koop ${arm.w_koop.toFixed(2)} / H_VR ${arm.w_hurst_vr.toFixed(2)} / NFCI ${arm.w_nfci.toFixed(2)}) · 最外殻MOT: <strong>${arm.w_mot.toFixed(2)}</strong></div>
      <div>${st.key === "v3_hrp14_small"
        ? `<strong>[為替ヘッジ保険目安]</strong> H2/H7/H10相当 USD/JPY売ヘッジ: <strong>${(hrp.usd_hedge_frac * 100).toFixed(1)}%</strong> (${fmtYen(hedgeYen)})`
        : `<strong>[V3.0 証拠金＆退避]</strong> 現物枠 ${(spotSum * 100).toFixed(1)}% · 装甲退避キャッシュ <strong>${fmtYen(cashPct * cap)}</strong> (${(cashPct * 100).toFixed(1)}%) · FX実レバ <strong>${fxLev.toFixed(2)}倍</strong>`
      }</div>
    `;
  } else if (st.mode === "JP_SHORT" && DATA.jp_short) {
    const js = DATA.jp_short;
    guideEl.innerHTML = `
      <div><strong>[日本株 短期スイング×6大テーマ (翌朝09:00寄り成行)]</strong> 投資率 <strong>${js.invested_pct}%</strong> / 円現金 <strong>${js.cash_pct}%</strong> (デッドバンド ±1.5%)</div>
      <div>日経225: <strong>¥${js.n225_close.toLocaleString()}</strong> (MA100${js.n225_above_ma100 ? "上" : "下"} · H_VR ${js.n225_hurst_vr} · Vol20 ${js.n225_vol20_pct}%)</div>
    `;
  } else if (st.mode === "V2") {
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

  // Tab 2 Sub-views (Auto Bot / Active Holdings / Trade History & Tax / VaR & Stress)
  renderAutoPaperBot();
  renderHoldingsClean(items);
  renderTaxChecker(trStats);
  renderTradeHistory();
  renderVarDiagnosis(items, cap);
  renderStressTest(items, cap);

  // Tab 3: Analytics
  renderAnalytics();
  renderUsdJpyDetailChart();
  renderBotScatterChart();
  renderNisaAllocChart();

  // Tab 4: Settings & Logs
  renderSettingsAndLogs();
}

// ==================== Tab 2 Sub 0: Automated Paper Trading Bot Monitor (New vs Legacy Organized) ====================
function _shiftIsoDate(isoDate, deltaDays) {
  const dt = new Date(`${isoDate}T00:00:00Z`);
  if (Number.isNaN(dt.getTime())) return isoDate;
  dt.setUTCDate(dt.getUTCDate() + deltaDays);
  return dt.toISOString().slice(0, 10);
}

function computeUnifiedBotMetrics(allEntries, mode = "COMMON", customFrom = "", customTo = "") {
  const firstDates = [];
  let minAvailDate = "";
  let maxAvailDate = "";

  allEntries.forEach(([, x]) => {
    const c = (x.equity_curve || []).slice().sort((a, b) => String(a.date).localeCompare(String(b.date)));
    if (c.length >= 2 && c[0].date) firstDates.push(c[0].date);
    if (c.length > 0) {
      if (!minAvailDate || c[0].date < minAvailDate) minAvailDate = c[0].date;
      const lastD = c[c.length - 1].date;
      if (!maxAvailDate || lastD > maxAvailDate) maxAvailDate = lastD;
    }
  });
  const commonAnchor = firstDates.length > 0 ? firstDates.slice().sort()[firstDates.length - 1] : minAvailDate;

  let targetFrom = commonAnchor;
  let targetTo = maxAvailDate;
  if (mode === "7D" && maxAvailDate) {
    const d7 = _shiftIsoDate(maxAvailDate, -7);
    targetFrom = (minAvailDate && d7 < minAvailDate) ? minAvailDate : d7;
  } else if (mode === "30D" && maxAvailDate) {
    const d30 = _shiftIsoDate(maxAvailDate, -30);
    targetFrom = (minAvailDate && d30 < minAvailDate) ? minAvailDate : d30;
  } else if (mode === "90D" && maxAvailDate) {
    const d90 = _shiftIsoDate(maxAvailDate, -90);
    targetFrom = (minAvailDate && d90 < minAvailDate) ? minAvailDate : d90;
  } else if (mode === "CUSTOM") {
    targetFrom = customFrom || commonAnchor || minAvailDate;
    targetTo = customTo || maxAvailDate;
    if (targetFrom && targetTo && targetFrom > targetTo) {
      const tmp = targetFrom;
      targetFrom = targetTo;
      targetTo = tmp;
    }
  }

  const map = {};
  let effStart = "";
  let effEnd = "";
  let commonSpyRet = null;
  let commonDays = 0;

  allEntries.forEach(([k, x]) => {
    const c = (x.equity_curve || []).slice().sort((a, b) => String(a.date).localeCompare(String(b.date)));
    if (!targetFrom || !targetTo || c.length === 0) {
      map[k] = {
        ok: false,
        hasRange: false,
        ret1x: Number(x.ret_pct || 0),
        pnlJpy: Number(x.total_pnl_jpy || 0),
        ret2x: x.ret_strict_2x_pct !== undefined ? Number(x.ret_strict_2x_pct) : null,
        dd: Number(x.dd_pct || 0),
        spyRet: Number(x.bench_ret_pct || 0),
        alpha: Number(x.alpha_vs_spy_pct || 0),
        startDate: x.started_at || "",
        endDate: x.last_date || "",
        subCurve: c,
      };
      return;
    }

    // endIdx: latest point <= targetTo
    let endIdx = -1;
    for (let i = c.length - 1; i >= 0; i -= 1) {
      if (c[i].date <= targetTo) {
        endIdx = i;
        break;
      }
    }
    if (endIdx < 0) {
      map[k] = {
        ok: true,
        hasRange: false,
        ret1x: 0,
        pnlJpy: 0,
        ret2x: null,
        dd: 0,
        spyRet: 0,
        alpha: 0,
        startDate: targetFrom,
        endDate: targetTo,
        subCurve: [],
      };
      return;
    }

    // startIdx: exact targetFrom, else latest point <= targetFrom, else first point >= targetFrom (up to endIdx)
    let startIdx = c.findIndex((p, idx) => idx <= endIdx && p.date === targetFrom);
    if (startIdx < 0) {
      for (let i = endIdx; i >= 0; i -= 1) {
        if (c[i].date <= targetFrom) {
          startIdx = i;
          break;
        }
      }
    }
    if (startIdx < 0) {
      startIdx = c.findIndex((p, idx) => idx <= endIdx && p.date >= targetFrom);
    }
    if (startIdx < 0) startIdx = 0;

    const sub = c.slice(startIdx, endIdx + 1);
    const p0 = sub[0];
    const p1 = sub[sub.length - 1];
    const hasRange = sub.length >= 2;

    const eq0 = Math.max(Number(p0.equity || 0), 1e-6);
    const eq1 = Number(p1.equity || eq0);
    const bn0 = Math.max(Number(p0.bench || 0), 1e-6);
    const bn1 = Number(p1.bench || bn0);

    const ret1x = hasRange ? Number((((eq1 / eq0) - 1.0) * 100.0).toFixed(2)) : 0.0;
    const pnlJpy = hasRange ? Math.round(eq1 - eq0) : 0;
    const spyRet = hasRange ? Number((((bn1 / bn0) - 1.0) * 100.0).toFixed(2)) : 0.0;
    const alpha = hasRange ? Number((ret1x - spyRet).toFixed(2)) : 0.0;

    let ret2x = null;
    if (hasRange && p0.equity_2x > 0 && p1.equity_2x > 0) {
      ret2x = Number((((Number(p1.equity_2x) / Number(p0.equity_2x)) - 1.0) * 100.0).toFixed(2));
    } else if (hasRange && mode === "COMMON" && x.common_ret_2x_pct !== undefined && x.common_ret_2x_pct !== null && x.common_start_date === p0.date) {
      ret2x = Number(x.common_ret_2x_pct);
    }

    // Period MaxDD (peak-to-trough inside selected range)
    let runPeak = eq0;
    let maxWinDd = 0.0;
    sub.forEach((p) => {
      const ev = Number(p.equity || 0);
      if (ev > runPeak) runPeak = ev;
      const curDd = ((ev / Math.max(runPeak, 1e-6)) - 1.0) * 100.0;
      if (curDd < maxWinDd) maxWinDd = curDd;
    });
    const dd = Number(maxWinDd.toFixed(2));

    if (hasRange) {
      if (!effStart || p0.date > effStart) effStart = p0.date;
      if (!effEnd || p1.date > effEnd) effEnd = p1.date;
      if (commonSpyRet === null && p0.date <= targetFrom) commonSpyRet = spyRet;
      if (sub.length > commonDays) commonDays = sub.length;
    }

    map[k] = {
      ok: true,
      hasRange,
      ret1x,
      pnlJpy,
      ret2x,
      dd,
      spyRet,
      alpha,
      startDate: p0.date,
      endDate: p1.date,
      subCurve: sub,
    };
  });

  if (commonSpyRet === null) {
    const firstValid = Object.values(map).find((m) => m.hasRange);
    if (firstValid) commonSpyRet = firstValid.spyRet;
  }

  return {
    anchorDate: commonAnchor,
    minAvailDate,
    maxAvailDate,
    targetFrom,
    targetTo,
    effStart: effStart || targetFrom,
    effEnd: effEnd || targetTo,
    spyRet: commonSpyRet,
    days: commonDays,
    byBot: map,
  };
}

function renderAutoPaperBot() {
  const bots = DATA.paper_bots || {};
  const lbEl = document.getElementById("botLeaderboardTable");
  const pillsEl = document.getElementById("paperBotPills");
  const bannerEl = document.getElementById("botBenchBanner");
  const rangeBarEl = document.getElementById("botCustomRangeBar");
  const inpFrom = document.getElementById("inpBotFrom");
  const inpTo = document.getElementById("inpBotTo");
  const allEntries = Object.entries(bots);
  const newEntries = allEntries.filter(([k, x]) => (x.generation || (isNewGenKey(k) ? "NEW" : "LEGACY")) === "NEW");
  const legacyEntries = allEntries.filter(([k, x]) => (x.generation || (isNewGenKey(k) ? "NEW" : "LEGACY")) !== "NEW");

  // Update generation pill counts & fallback if NEW hasn't run yet
  if (ACTIVE_BOT_GEN === "NEW" && newEntries.length === 0 && legacyEntries.length > 0) {
    ACTIVE_BOT_GEN = "LEGACY";
  }
  document.querySelectorAll("#botGenPills .pill").forEach((p) => {
    const g = p.dataset.bgen;
    p.classList.toggle("active", g === ACTIVE_BOT_GEN);
    if (g === "NEW") p.textContent = `✨ 新モデル (${newEntries.length}体)`;
    if (g === "LEGACY") p.textContent = `📦 旧モデル (${legacyEntries.length}体)`;
    if (g === "ALL") p.textContent = `すべて (${allEntries.length}体)`;
  });
  document.querySelectorAll("#botMetricPills .pill").forEach((p) => {
    p.classList.toggle("active", p.dataset.bmetric === ACTIVE_BOT_METRIC);
  });

  const unified = computeUnifiedBotMetrics(allEntries, ACTIVE_BOT_METRIC, BOT_RANGE_FROM, BOT_RANGE_TO);
  const useWindow = ACTIVE_BOT_METRIC !== "INCEPTION" && !!unified.maxAvailDate;

  // Sync date input bounds & values
  if (rangeBarEl) {
    rangeBarEl.classList.toggle("hidden", ACTIVE_BOT_METRIC !== "CUSTOM");
  }
  if (inpFrom && inpTo && unified.minAvailDate && unified.maxAvailDate) {
    inpFrom.min = unified.minAvailDate;
    inpFrom.max = unified.maxAvailDate;
    inpTo.min = unified.minAvailDate;
    inpTo.max = unified.maxAvailDate;
    if (!BOT_RANGE_FROM) BOT_RANGE_FROM = unified.anchorDate || unified.minAvailDate;
    if (!BOT_RANGE_TO) BOT_RANGE_TO = unified.maxAvailDate;
    if (ACTIVE_BOT_METRIC === "CUSTOM") {
      if (inpFrom.value !== BOT_RANGE_FROM) inpFrom.value = BOT_RANGE_FROM;
      if (inpTo.value !== BOT_RANGE_TO) inpTo.value = BOT_RANGE_TO;
    } else {
      inpFrom.value = unified.targetFrom || unified.minAvailDate;
      inpTo.value = unified.targetTo || unified.maxAvailDate;
    }
  }

  const getRowMetric = (k, x) => {
    if (useWindow && unified.byBot[k] && unified.byBot[k].ok) {
      return unified.byBot[k];
    }
    return {
      ok: false,
      hasRange: true,
      ret1x: Number(x.ret_pct || 0),
      pnlJpy: Number(x.total_pnl_jpy || 0),
      ret2x: x.ret_strict_2x_pct !== undefined ? Number(x.ret_strict_2x_pct) : null,
      dd: Number(x.dd_pct || 0),
      spyRet: Number(x.bench_ret_pct || 0),
      alpha: Number(x.alpha_vs_spy_pct || 0),
      startDate: x.started_at || "",
      endDate: x.last_date || "",
      subCurve: x.equity_curve || [],
    };
  };

  if (bannerEl) {
    if (useWindow) {
      const spyStr = unified.spyRet !== null ? `${unified.spyRet >= 0 ? "+" : ""}${unified.spyRet.toFixed(2)}%` : "--";
      const modeNameMap = { COMMON: "共通期間", "7D": "直近1週間", "30D": "直近1ヶ月", "90D": "直近3ヶ月", CUSTOM: "指定期間" };
      const modeLbl = modeNameMap[ACTIVE_BOT_METRIC] || "期間比較";
      bannerEl.innerHTML = unified.days >= 2
        ? `✅ <strong>${modeLbl}</strong>: ${unified.targetFrom}〜${unified.targetTo}（${unified.days}日） · 基準 円建SPY <strong>${spyStr}</strong>（全モデル同一期間）`
        : `⚠️ <strong>${modeLbl}</strong>: ${unified.targetFrom}〜${unified.targetTo}（比較には2営業日以上のデータが必要です · 記録範囲 ${unified.minAvailDate}〜${unified.maxAvailDate}）`;
    } else {
      bannerEl.innerHTML = `📊 <strong>各モデル通算</strong>: 各ボットの導入開始日からの累計成績（※開始日が異なるため対SPYの基準がモデルごとに異なります）`;
    }
  }

  const lbQuery = (document.getElementById("inpLbSearch")?.value || "").trim().toLowerCase();
  const filteredEntries = (ACTIVE_BOT_GEN === "NEW" ? newEntries : (ACTIVE_BOT_GEN === "LEGACY" ? legacyEntries : allEntries))
    .filter(([k, x]) => !lbQuery || String(x.label || "").toLowerCase().includes(lbQuery) || String(x.tier_label || "").toLowerCase().includes(lbQuery) || k.toLowerCase().includes(lbQuery));
  const botEntries = filteredEntries.slice().sort((a, b) => {
    const ma = getRowMetric(a[0], a[1]);
    const mb = getRowMetric(b[0], b[1]);
    if (ma.hasRange !== mb.hasRange) return mb.hasRange ? 1 : -1;
    return mb.ret1x - ma.ret1x;
  });

  if (botEntries.length > 0 && !botEntries.some(([k]) => k === ACTIVE_PAPER_BOT)) {
    ACTIVE_PAPER_BOT = botEntries[0][0];
  }

  // Dynamically render clean bot selector pills for current generation
  if (pillsEl) {
    pillsEl.innerHTML = filteredEntries.map(([k, x]) => `
      <button class="pill ${k === ACTIVE_PAPER_BOT ? "active" : ""}" data-bot="${k}">${x.label}</button>
    `).join("");
  }

  if (lbEl) {
    if (botEntries.length === 0) {
      lbEl.innerHTML = `<div class="card-meta">次回Actions実行からライブ比較が始まります</div>`;
    } else {
      lbEl.innerHTML = `
        <table class="mini-table">
          <thead><tr><th>モデル (区分)</th><th>現実1x</th><th>鬼2x</th><th>期間DD</th><th>対SPY</th></tr></thead>
          <tbody>
            ${botEntries.map(([k, x]) => {
              const m = getRowMetric(k, x);
              if (useWindow && !m.hasRange) {
                return `
                  <tr data-pick-bot="${k}" style="cursor:pointer;opacity:0.65;${k === ACTIVE_PAPER_BOT ? "background:rgba(52,211,153,0.10);" : ""}">
                    <td><strong>${x.label}</strong> <span class="acct-tag">${x.tier_label || ""}</span></td>
                    <td colspan="4" class="card-meta">選択期間内データ不足 (開始 ${x.started_at})</td>
                  </tr>
                `;
              }
              const rCls = m.ret1x >= 0 ? "accent-green" : "accent-red";
              const aCls = m.alpha >= 0 ? "accent-green" : "accent-red";
              const s2x = m.ret2x !== null && m.ret2x !== undefined ? `${m.ret2x >= 0 ? "+" : ""}${m.ret2x.toFixed(2)}%` : "--";
              const subDate = useWindow
                ? (m.startDate > unified.targetFrom ? ` <span style="font-size:10px;color:#F59E0B;">(${m.startDate.slice(5)}~)</span>` : "")
                : ` <span style="font-size:10px;color:#71717A;">(${(x.started_at || "").slice(5)}~)</span>`;
              return `
                <tr data-pick-bot="${k}" style="cursor:pointer;${k === ACTIVE_PAPER_BOT ? "background:rgba(52,211,153,0.10);" : ""}">
                  <td><strong>${x.label}</strong> <span class="acct-tag">${x.tier_label || ""}</span>${subDate}</td>
                  <td class="${rCls}"><strong>${m.ret1x >= 0 ? "+" : ""}${m.ret1x.toFixed(2)}%</strong></td>
                  <td>${s2x}</td>
                  <td class="${m.dd <= -25 ? "accent-red" : ""}">${m.dd.toFixed(1)}%</td>
                  <td class="${aCls}">${m.alpha >= 0 ? "+" : ""}${m.alpha.toFixed(2)}%</td>
                </tr>
              `;
            }).join("")}
          </tbody>
        </table>
      `;
    }
  }

  // Multi-model Leaderboard Comparison SVG Chart (Top 3 + Active + SPY)
  const lbChartEl = document.getElementById("botLeaderboardChart");
  if (lbChartEl) {
    const validForChart = botEntries
      .map(([k, x]) => ({ k, x, m: getRowMetric(k, x) }))
      .filter((item) => (!useWindow || item.m.hasRange) && Array.isArray(item.m.subCurve) && item.m.subCurve.length >= 2);
    if (!validForChart.length) {
      lbChartEl.innerHTML = "";
    } else {
      const picks = validForChart.slice(0, 3);
      if (!picks.some((p) => p.k === ACTIVE_PAPER_BOT)) {
        const act = validForChart.find((p) => p.k === ACTIVE_PAPER_BOT);
        if (act) picks.push(act);
      }
      const palette = ["#34D399", "#38BDF8", "#F59E0B", "#C084FC"];
      const series = picks.map((p, idx) => {
        const c = p.m.subCurve;
        const e0 = Math.max(Number(c[0].equity || 1), 1e-6);
        const pts = c.map((pt) => ((Number(pt.equity || e0) / e0) - 1) * 100);
        return { label: p.x.label, color: palette[idx % palette.length], pts, endRet: pts[pts.length - 1] };
      });
      const baseC = picks[0].m.subCurve;
      const b0 = Math.max(Number(baseC[0].bench || 1), 1e-6);
      const spyPts = baseC.map((pt) => ((Number(pt.bench || b0) / b0) - 1) * 100);
      const allVals = series.flatMap((s) => s.pts).concat(spyPts).concat([0]);
      let minV = Math.min(...allVals);
      let maxV = Math.max(...allVals);
      if (Math.abs(maxV - minV) < 0.2) { maxV += 0.2; minV -= 0.2; }
      const pad = (maxV - minV) * 0.1;
      minV -= pad; maxV += pad;
      const W = 640, H = 148, PL = 44, PR = 12, PT = 10, PB = 20;
      const cw = W - PL - PR, ch = H - PT - PB;
      const yMap = (v) => PT + ch - ((v - minV) / Math.max(maxV - minV, 1e-9)) * ch;
      const toPath = (pts) => pts.map((v, i) => {
        const x = PL + (pts.length > 1 ? (i / (pts.length - 1)) * cw : cw / 2);
        return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${yMap(v).toFixed(1)}`;
      }).join(" ");
      const yZero = yMap(0);
      const dStart = baseC[0].date || "";
      const dEnd = baseC[baseC.length - 1].date || "";
      const legendHtml = series.map((s) =>
        `<span style="margin-right:10px;"><span style="color:${s.color};">●</span> ${s.label.slice(0, 14)} <strong>${s.endRet >= 0 ? "+" : ""}${s.endRet.toFixed(2)}%</strong></span>`
      ).join("") + `<span><span style="color:#A1A1AA;">┈</span> 円建SPY <strong>${spyPts[spyPts.length - 1] >= 0 ? "+" : ""}${spyPts[spyPts.length - 1].toFixed(2)}%</strong></span>`;
      const showZeroLbl = Math.abs(yZero - (PT + 8)) > 14 && Math.abs(yZero - (H - PB)) > 14;
      lbChartEl.innerHTML = `
        <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;">
          <line x1="${PL}" y1="${yZero.toFixed(1)}" x2="${W - PR}" y2="${yZero.toFixed(1)}" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3,3" />
          <path d="${toPath(spyPts)}" fill="none" stroke="#A1A1AA" stroke-width="1.6" stroke-dasharray="4,3" />
          ${series.map((s) => `<path d="${toPath(s.pts)}" fill="none" stroke="${s.color}" stroke-width="2.1" />`).join("")}
          <text x="${PL - 4}" y="${PT + 8}" fill="#9CA3AF" font-size="10" text-anchor="end">${maxV >= 0 ? "+" : ""}${maxV.toFixed(1)}%</text>
          ${showZeroLbl ? `<text x="${PL - 4}" y="${(yZero + 3).toFixed(1)}" fill="#9CA3AF" font-size="10" text-anchor="end">0%</text>` : ""}
          <text x="${PL - 4}" y="${H - PB}" fill="#9CA3AF" font-size="10" text-anchor="end">${minV >= 0 ? "+" : ""}${minV.toFixed(1)}%</text>
          <text x="${PL}" y="${H - 4}" fill="#71717A" font-size="10">${dStart}</text>
          <text x="${W - PR}" y="${H - 4}" fill="#71717A" font-size="10" text-anchor="end">${dEnd}</text>
        </svg>
        <div style="font-size:10.5px;line-height:1.45;opacity:0.9;margin-top:4px;">${legendHtml}</div>
      `;
    }
  }

  const b = bots[ACTIVE_PAPER_BOT];
  const kpiEl = document.getElementById("botKpiGrid");
  const posEl = document.getElementById("botPositionsTable");
  const trEl = document.getElementById("botTradesList");
  const footEl = document.getElementById("botEquityFoot");
  const dailyLogEl = document.getElementById("botDailyLogTable");

  if (!b) {
    kpiEl.innerHTML = `<div class="kpi-item" style="grid-column:span 2;"><div class="kpi-sub">自動ペーパートレード待機中</div><div class="kpi-val" style="font-size:13px;">次回Actions実行から毎朝自動売買＆記録を開始します</div></div>`;
    posEl.innerHTML = `<div class="card-meta">初回実行待ち</div>`;
    trEl.innerHTML = `<div class="card-meta">まだ自動約定履歴はありません</div>`;
    if (dailyLogEl) dailyLogEl.innerHTML = `<div class="card-meta">データ待機中</div>`;
    footEl.textContent = "緑線: 自動売買ボット / 白破線: SPY(円建て)放置比較";
    return;
  }

  const bm = getRowMetric(ACTIVE_PAPER_BOT, b);
  const tierTag = b.tier_label ? ` [${b.tier_label}]` : "";
  const spanLabel = useWindow ? `選択 ${bm.startDate}〜${bm.endDate} (通算開始 ${b.started_at})` : `${b.started_at}〜${b.last_date}`;
  document.getElementById("botUpdatedMeta").textContent = `${spanLabel}${tierTag}`;
  const retCls = bm.ret1x >= 0 ? "accent-green" : "accent-red";
  const ddCls = bm.dd <= -38 ? "accent-red" : (bm.dd <= -25 ? "accent-amber" : "accent-green");
  const alphaCls = bm.alpha >= 0 ? "accent-green" : "accent-red";
  const pnlSubLabel = useWindow
    ? `選択期間の増減 (対SPY ${bm.alpha >= 0 ? "+" : ""}${bm.alpha.toFixed(2)}% · 通算 ${b.ret_pct >= 0 ? "+" : ""}${b.ret_pct}%)`
    : `トータル損益 (対SPY ${b.alpha_vs_spy_pct >= 0 ? "+" : ""}${b.alpha_vs_spy_pct}%)`;
  const pnlMainVal = useWindow
    ? `${fmtYen(bm.pnlJpy, true)} (${bm.ret1x >= 0 ? "+" : ""}${bm.ret1x.toFixed(2)}%)`
    : `${fmtYen(b.total_pnl_jpy, true)} (${b.ret_pct >= 0 ? "+" : ""}${b.ret_pct}%)`;

  kpiEl.innerHTML = `
    <div class="kpi-item">
      <div class="kpi-sub">現在仮想総資産 (現実1x / 税引後 ${fmtYen(b.equity_after_tax_jpy ?? b.equity_jpy)})</div>
      <div class="kpi-val mono">${fmtYen(b.equity_jpy)}</div>
    </div>
    <div class="kpi-item">
      <div class="kpi-sub">${pnlSubLabel}</div>
      <div class="kpi-val mono ${retCls}" style="font-size:${useWindow ? "13.5px" : "15px"};">${pnlMainVal}</div>
    </div>
    <div class="kpi-item">
      <div class="kpi-sub">${useWindow ? "期間 鬼2x / 通算 無コスト・鬼2x" : "通算コスト別比較 (無コスト / 鬼2xコスト)"}</div>
      <div class="kpi-val mono" style="font-size:12px;">${useWindow && bm.ret2x !== null ? `期間2x ${bm.ret2x >= 0 ? "+" : ""}${bm.ret2x.toFixed(2)}% / ` : ""}${b.ret_ideal_pct !== undefined ? `${b.ret_ideal_pct >= 0 ? "+" : ""}${b.ret_ideal_pct}% / ${b.ret_strict_2x_pct >= 0 ? "+" : ""}${b.ret_strict_2x_pct}%` : `--`}</div>
    </div>
    <div class="kpi-item">
      <div class="kpi-sub">${useWindow ? "期間内最大DD" : "現在DD"} (${b.governance_status === "BREAKER_50%" ? "🚨50%縮小中" : (b.governance_status === "WARN_DD25" ? "⚠️警戒" : "正常")}) · 累計コスト</div>
      <div class="kpi-val mono ${ddCls}" style="font-size:13px;">${bm.dd.toFixed(2)}% / -${fmtYen(b.total_cost_jpy)}</div>
    </div>
  `;

  // Equity Curve vs SPY Benchmark (normalized to 100 at selected range start in window mode!)
  const curve = (useWindow && bm.subCurve && bm.subCurve.length >= 2) ? bm.subCurve : (b.equity_curve || []);
  let eqPts, bnPts, fmtAxisFn;
  if (useWindow && curve.length >= 2) {
    const eq0 = Math.max(Number(curve[0].equity || 1), 1e-6);
    const bn0 = Math.max(Number(curve[0].bench || 1), 1e-6);
    eqPts = curve.map((p) => (Number(p.equity) / eq0) * 100.0);
    bnPts = curve.map((p) => (Number(p.bench) / bn0) * 100.0);
    fmtAxisFn = (v) => `${v.toFixed(2)}`;
  } else {
    eqPts = curve.length >= 2 ? curve.map((p) => p.equity) : [b.initial_capital, b.equity_jpy];
    bnPts = curve.length >= 2 ? curve.map((p) => p.bench) : [b.initial_capital, b.initial_capital];
    fmtAxisFn = (v) => `${(v / 1e4).toFixed(1)}万`;
  }
  renderAreaChart("botEquitySvg", eqPts, {
    stroke: bm.ret1x >= 0 ? "#34D399" : "#F87171",
    refs: [{ values: bnPts, color: "#A1A1AA" }],
    height: 125,
    fmtAxis: fmtAxisFn,
  });
  const cadenceTxt = b.cadence_label ? `ルール: ${b.cadence_label} · PIT保存: ${b.pit_snapshots_count || 0}日<br />` : "";
  const chartModeTxt = useWindow ? `[期間基準 ${bm.startDate}=100指数化] ` : "";
  footEl.innerHTML = `${cadenceTxt}執行判定: <strong>${b.last_exec_summary || "稼働中"}</strong><br />${chartModeTxt}緑線: ボット (${bm.ret1x >= 0 ? "+" : ""}${bm.ret1x.toFixed(2)}%) · 白破線: 円建SPY (${bm.spyRet >= 0 ? "+" : ""}${bm.spyRet.toFixed(2)}%) · <span class="${alphaCls}">超過α ${bm.alpha >= 0 ? "+" : ""}${bm.alpha.toFixed(2)}%</span> · 現金 ${fmtYen(b.cash_jpy)}`;

  // Day-by-Day Table inside selected period
  if (dailyLogEl) {
    if (!curve || curve.length === 0) {
      dailyLogEl.innerHTML = `<div class="card-meta">選択期間内の日別データがありません</div>`;
    } else {
      const baseEq = Math.max(Number(curve[0].equity || 1), 1e-6);
      const baseBn = Math.max(Number(curve[0].bench || 1), 1e-6);
      const rows = curve.map((p, idx) => {
        const eq = Number(p.equity || 0);
        const prevEq = idx > 0 ? Math.max(Number(curve[idx - 1].equity || 1), 1e-6) : eq;
        const dRet = idx > 0 ? ((eq / prevEq) - 1.0) * 100.0 : 0.0;
        const cumRet = ((eq / baseEq) - 1.0) * 100.0;
        const spyCum = ((Number(p.bench || baseBn) / baseBn) - 1.0) * 100.0;
        return { date: p.date, eq, dRet, cumRet, spyCum, isFirst: idx === 0 };
      }).reverse();
      dailyLogEl.innerHTML = `
        <table class="mini-table">
          <thead><tr><th>日付</th><th>仮想資産</th><th>前日比</th><th>開始日比</th><th>SPY比</th></tr></thead>
          <tbody>
            ${rows.map((r) => `
              <tr>
                <td class="mono">${r.date}</td>
                <td class="mono">${fmtYen(r.eq)}</td>
                <td class="mono ${r.isFirst ? "card-meta" : (r.dRet >= 0 ? "accent-green" : "accent-red")}">${r.isFirst ? "基準日" : `${r.dRet >= 0 ? "+" : ""}${r.dRet.toFixed(2)}%`}</td>
                <td class="mono ${r.cumRet >= 0 ? "accent-green" : "accent-red"}"><strong>${r.cumRet >= 0 ? "+" : ""}${r.cumRet.toFixed(2)}%</strong></td>
                <td class="mono ${r.cumRet - r.spyCum >= 0 ? "accent-green" : "accent-red"}">${r.cumRet - r.spyCum >= 0 ? "+" : ""}${(r.cumRet - r.spyCum).toFixed(2)}%</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      `;
    }
  }

  // Active Positions Table
  const positions = b.positions || [];
  document.getElementById("botPosCount").textContent = `${positions.length}銘柄`;
  if (positions.length === 0) {
    posEl.innerHTML = `<div class="card-meta">現在フルキャッシュ待機中</div>`;
  } else {
    posEl.innerHTML = `
      <table class="mini-table">
        <thead><tr><th>銘柄</th><th>数量</th><th>平均単価</th><th>現在値</th><th>含み損益</th></tr></thead>
        <tbody>
          ${positions.map((p) => `
            <tr>
              <td><strong>${assetDisplayName(p.asset)}</strong></td>
              <td>${p.qty}${p.unit}</td>
              <td>${p.avg_cost}</td>
              <td>${p.cur_price}</td>
              <td class="${p.pnl_jpy >= 0 ? "accent-green" : "accent-red"}"><strong>${fmtYen(p.pnl_jpy, true)}</strong></td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  }

  // Recent Auto-Executed Trades
  const trades = b.recent_trades || [];
  document.getElementById("botTradesCount").textContent = `直近${trades.length}件 (本日 ${b.trades_today}件)`;
  if (trades.length === 0) {
    trEl.innerHTML = `<div class="card-meta">まだ自動約定履歴はありません</div>`;
  } else {
    trEl.innerHTML = trades.map((t) => {
      const isBuy = t.side === "BUY";
      const pnlStr = t.realized_pnl_jpy ? ` · 実現 <strong class="${t.realized_pnl_jpy >= 0 ? "accent-green" : "accent-red"}">${fmtYen(t.realized_pnl_jpy, true)}</strong>` : "";
      return `
        <div class="trade-card">
          <div class="trade-card-top">
            <div class="act-name-wrap">
              <span class="act-asset">${assetDisplayName(t.asset)}</span>
              <span class="badge ${isBuy ? "add" : "close"}">${isBuy ? "自動買" : "自動売"}</span>
            </div>
            <span class="card-meta mono">${t.date}</span>
          </div>
          <div class="trade-card-mid mono">
            <span>${t.qty}${t.unit} @ ${t.exec_price}</span>
            <span>${fmtYen(t.notional_jpy)}</span>
          </div>
          <div class="trade-card-foot mono">
            <span>${t.reason ? `理由: ${t.reason} · ` : ""}コスト: -${fmtYen(t.cost_jpy)}${pnlStr}</span>
          </div>
        </div>
      `;
    }).join("");
  }
}

// ==================== Tab 2: Clean Holdings (Only Held Shown!) ====================
function buildHoldRowHtml(it) {
  const step = it.pLive.unit === "万通貨" ? "0.1" : (it.pLive.unit === "株" ? "1" : (it.asset === "BTC" ? "0.001" : "0.01"));
  const pUnit = priceUnitLabel(it.asset);
  const pnlStr = it.pnl.hasCost
    ? `<span class="mono ${it.pnl.pnlJpy >= 0 ? "accent-green" : "accent-red"}" style="font-size:11px;">${fmtYen(it.pnl.pnlJpy, true)} (${it.pnl.pnlPct >= 0 ? "+" : ""}${it.pnl.pnlPct.toFixed(1)}%)</span>`
    : `<span class="card-meta mono">現在 ${pUnit === "円" ? `¥${it.pLive.quote.toFixed(2)}` : `$${it.pLive.quote.toFixed(2)}`}</span>`;
  return `
    <div class="hold-row-dual">
      <div class="hold-row-top">
        <div>
          <div class="hold-info-name">${it.asset} <span class="acct-tag">${ACCOUNT_MAP[it.asset] || ""}</span></div>
          <div class="hold-info-sub mono">推奨 ${fmtQty(it.asset, it.tgtQty)} · 評価 ${fmtYen(it.curYen)}</div>
        </div>
        ${pnlStr}
      </div>
      <div class="hold-inputs-grid">
        <label class="hold-mini-field">
          <span>保有数量 (${it.pLive.unit})</span>
          <input type="number" inputmode="decimal" step="${step}" data-hold-input="${it.asset}" value="${it.curQty}" />
        </label>
        <label class="hold-mini-field">
          <span>平均取得単価 (${pUnit})</span>
          <input type="number" inputmode="decimal" step="any" data-cost-input="${it.asset}" value="${it.curCost}" />
        </label>
      </div>
    </div>
  `;
}

function renderHoldingsClean(items) {
  document.getElementById("holdingsSavedMeta").textContent = STATE.updated_at ? `保存: ${STATE.updated_at}` : "未保存";
  const byAsset = Object.fromEntries(items.map((it) => [it.asset, it]));
  const holdings = getActiveHoldings();
  const avgCost = getActiveAvgCost();
  const cap = getActiveCapital();

  const fullItems = ALL_ASSETS.map((a) => {
    if (byAsset[a]) return byAsset[a];
    const pLive = getLivePrice(a);
    const curQty = Number(holdings[a] || 0);
    const curCost = Number(avgCost[a] || 0);
    return {
      asset: a, pLive, tgtQty: 0, curQty, curCost,
      curYen: curQty * pLive.jpy_unit, curW: (curQty * pLive.jpy_unit) / Math.max(cap, 1),
      pnl: calcUnrealizedPnlJpy(a, curQty, curCost),
    };
  });

  const activeItems = fullItems.filter((it) => Math.abs(it.curQty) > 1e-6);
  const zeroItems = fullItems.filter((it) => Math.abs(it.curQty) <= 1e-6 && (CORE_ASSETS.includes(it.asset) || byAsset[it.asset]));

  const activeEl = document.getElementById("activeHoldingsList");
  if (activeItems.length === 0) {
    activeEl.innerHTML = `
      <div class="empty-state">
        現在保有中のポジションはありません（すべて 0）<br />
        「概要」の <strong>約定を記録</strong>、または上の <strong>📝 取引履歴・税金</strong> から記録できます。
      </div>
    `;
  } else {
    activeEl.innerHTML = activeItems.map(buildHoldRowHtml).join("");
  }

  document.getElementById("zeroHoldingsList").innerHTML = zeroItems.map(buildHoldRowHtml).join("");
}

// ==================== Tab 2 Sub: Annual Realized PnL & Tax / Dependent Checker ====================
function renderTaxChecker(trStats) {
  document.getElementById("taxYearBadge").textContent = `${trStats.curYear}年分 (${isDemoMode() ? "DEMO" : "LIVE"})`;
  const tokuteiTax = Math.max(0, trStats.realizedTokuteiYear) * 0.20315;
  const cryptoRem20 = Math.max(0, 200000 - Math.max(0, trStats.realizedCryptoYear));
  const parttime = Number(STATE.annual_parttime_jpy || 0);
  // 学生扶養目安: 給与所得控除55万 + 基礎控除48万 = 103万 (2025年改正後123万ライン参考)
  const combinedIncome = parttime + Math.max(0, trStats.realizedCryptoYear);
  const fuyoRem = Math.max(0, 1230000 - combinedIncome);

  document.getElementById("taxSummaryBox").innerHTML = `
    <div class="var-row">
      <div class="var-title">特定口座 (米国ETF・FX) 年間確定損益 · 申告分離 20.315%</div>
      <div class="var-vals">
        <span class="${trStats.realizedTokuteiYear >= 0 ? "accent-green" : "accent-red"}">${fmtYen(trStats.realizedTokuteiYear, true)}</span>
        <span class="card-meta">予想税額: ${fmtYen(tokuteiTax)}</span>
      </div>
    </div>
    <div class="var-row">
      <div class="var-title">仮想通貨 (雑所得) 年間確定損益 · 20万円確定申告ライン</div>
      <div class="var-vals">
        <span class="${trStats.realizedCryptoYear >= 200000 ? "accent-amber" : "accent-green"}">${fmtYen(trStats.realizedCryptoYear, true)}</span>
        <span class="card-meta">${trStats.realizedCryptoYear >= 200000 ? "⚠️ 確定申告対象" : `20万ラインまで残 ${fmtYen(cryptoRem20)}`}</span>
      </div>
    </div>
    <div class="var-row">
      <div class="var-title">学生扶養ライン目安 (バイト ${fmtYen(parttime)} + 雑所得利益)</div>
      <div class="var-vals">
        <span>合算: <strong>${fmtYen(combinedIncome)}</strong></span>
        <span class="${fuyoRem < 100000 ? "accent-red" : "accent-green"}">123万目安まで残 ${fmtYen(fuyoRem)}</span>
      </div>
    </div>
  `;
}

function renderTradeHistory() {
  const trades = getActiveTrades().slice().sort((a, b) => (b.date || "").localeCompare(a.date || ""));
  const filtered = trades.filter((t) => {
    const cat = ASSET_CATEGORY[t.asset] || "ETF";
    return ACTIVE_TRADE_FILTER === "ALL" || cat === ACTIVE_TRADE_FILTER;
  });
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

// ==================== Tab 2 Sub: VaR & Stress ====================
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
  items.forEach((it) => { wMy[it.asset] = it.curW; wTgt[it.asset] = it.tgtW; });
  const sigMy = calcPortfolioDailySigma(wMy);
  const sigTgt = calcPortfolioDailySigma(wTgt);
  if (sigMy === null || sigTgt === null) {
    el.innerHTML = `<div class="var-row"><div class="var-title">GitHub Actions を1回実行すると 252日共分散VaR が自動表示されます</div></div>`;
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

// ==================== Tab 3: Analytics ====================
function renderMarketAnalytics() {
  const an = DATA.analytics;
  const perfEl = document.getElementById("assetPerfList");
  const battleTableEl = document.getElementById("stratBattleTable");
  const featEl = document.getElementById("fxFeaturesGrid");

  if (!an) {
    perfEl.innerHTML = `<div class="card-meta">GitHub Actions (Crossandra Daily Run) を1回実行すると、全11銘柄の騰落率ランキングが表示されます</div>`;
    battleTableEl.innerHTML = `<div class="card-meta">GitHub Actions 実行後に直近1年の戦略パフォーマンス比較グラフが表示されます</div>`;
    featEl.innerHTML = `<div class="card-meta">GitHub Actions 実行後にAIの15特徴量データが表示されます</div>`;
    return;
  }

  // 1. Asset Performance Ranking (Sorted by selected period descending)
  const list = (an.asset_performance || []).slice().sort((a, b) => (b[ACTIVE_PERF_PERIOD] || 0) - (a[ACTIVE_PERF_PERIOD] || 0));
  const maxAbs = Math.max(1, ...list.map((r) => Math.abs(r[ACTIVE_PERF_PERIOD] || 0)));
  perfEl.innerHTML = list.map((r, i) => {
    const val = Number(r[ACTIVE_PERF_PERIOD] || 0);
    const up = val >= 0;
    const barW = Math.min(100, (Math.abs(val) / maxAbs) * 100);
    return `
      <div class="perf-row">
        <div class="perf-row-top">
          <span><strong>#${i + 1} ${r.asset}</strong> <span class="acct-tag">${ACCOUNT_MAP[r.asset] || "指数"}</span></span>
          <span class="mono ${up ? "accent-green" : "accent-red"}"><strong>${up ? "+" : ""}${val.toFixed(2)}%</strong></span>
        </div>
        <div class="perf-bar-track"><div class="perf-bar-fill ${up ? "up" : "dn"}" style="width:${barW.toFixed(1)}%"></div></div>
        <div class="perf-sub-nums">
          <span>1D:${r.r1d >= 0 ? "+" : ""}${r.r1d}% · 1W:${r.r1w >= 0 ? "+" : ""}${r.r1w}% · 1Y:${r.r1y >= 0 ? "+" : ""}${r.r1y}%</span>
          <span>高値比DD: ${r.dd1y}%</span>
        </div>
      </div>
    `;
  }).join("");

  // 2. 1-Year Strategy Performance Battle
  const bp = an.strategy_perf_1y;
  if (bp && bp.v2_hrp?.curve?.length >= 2) {
    renderAreaChart("stratBattleSvg", bp.v2_hrp.curve, {
      stroke: "#34D399",
      refs: [
        { values: bp.spy.curve, color: "#E4E4E7" },
        { values: bp.tqqq.curve, color: "#60A5FA" },
        { values: bp.btc.curve, color: "#F59E0B" },
      ],
      fmtAxis: (v) => v.toFixed(0),
    });
    const rows = [
      { name: "🟢 Crossandra V2 (HRP)", d: bp.v2_hrp },
      { name: "⚪ SPY (米国株1x)", d: bp.spy },
      { name: "🔵 TQQQ (米国3倍)", d: bp.tqqq },
      { name: "🟠 BTC (現物)", d: bp.btc },
    ];
    battleTableEl.innerHTML = `
      <table class="mini-table">
        <thead><tr><th>戦略 / 銘柄</th><th>1年リターン</th><th>最大DD</th><th>Sharpe</th></tr></thead>
        <tbody>
          ${rows.map((x) => `
            <tr>
              <td>${x.name}</td>
              <td class="${x.d.ret_1y >= 0 ? "accent-green" : "accent-red"}"><strong>${x.d.ret_1y >= 0 ? "+" : ""}${x.d.ret_1y.toFixed(1)}%</strong></td>
              <td class="accent-red">${x.d.max_dd.toFixed(1)}%</td>
              <td>${x.d.sharpe >= 0 ? "+" : ""}${x.d.sharpe.toFixed(2)}</td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  }

  // 3. AI 17 Macro & Credit Features Monitor
  const feats = an.fx_features_snapshot || [];
  featEl.innerHTML = feats.map((f) => `
    <div class="feat-item">
      <div class="feat-name">${f.name}</div>
      <div class="feat-val">${f.display}</div>
    </div>
  `).join("");
}

function renderTodayPulse() {
  const gridEl = document.getElementById("todayPulseGrid");
  const metaEl = document.getElementById("todayPulseMeta");
  if (!gridEl || !DATA) return;
  const sm = DATA.stockml_v3 || {};
  const r04 = sm.r04_state || {};
  const pi = sm.proprietary_indicators || {};
  const d4 = sm.d4_fx_hedge_state || {};
  const a4 = sm.a4_mot_governor || {};
  const fx35 = (DATA.v3 || {}).fx_v35a || {};
  const m = DATA.macro || {};
  if (metaEl) metaEl.textContent = `${DATA.market_date || "--"} · ${DATA.generated_at_jst || "--"}`;

  const r04Pct = r04.w_r04_us != null ? `${(Number(r04.w_r04_us) * 100).toFixed(0)}%` : "--";
  const gciVal = pi.GCI_crisis_0_100 ?? "--";
  const gciReg = pi.GCI_regime || "--";
  const ovPct = sm.overnight_flow_20d_pct != null ? `${Number(sm.overnight_flow_20d_pct) >= 0 ? "+" : ""}${sm.overnight_flow_20d_pct}%` : "--";
  const d4Txt = d4.active ? "🔴発動" : `🟢待機(IRX ${d4.irx_pct ?? "--"}%)`;
  const a4Txt = a4.active ? `🟡${a4.mult}x` : `🟢1.0x(ρ=${a4.corr60 ?? "--"})`;

  const fxPos = Number(fx35.usdjpy_net_pos || 0);
  const fxDir = fxPos > 0.02 ? "🟢ドルロング" : (fxPos < -0.02 ? "🔴ドルショート" : "⚪中立");
  const fxLongs = Array.isArray(fx35.g10_longs) ? fx35.g10_longs.join("/") : "--";
  const fxShorts = Array.isArray(fx35.g10_shorts) ? fx35.g10_shorts.join("/") : "--";

  gridEl.innerHTML = `
    <div class="pulse-item">
      <div class="pulse-head">🛡️ 本丸 V3.7-MiniAladdin</div>
      <div>R-04米株: <strong>${r04Pct}</strong> | GCI: <strong>${gciVal}</strong> (${gciReg}) | N5c夜間: <strong>${ovPct}</strong></div>
      <div class="card-meta mono">D4円高ヘッジ: ${d4Txt} · A4 MOT: ${a4Txt} · JP相関Z: ${sm.jp_corr_z ?? "--"}</div>
    </div>
    <div class="pulse-item">
      <div class="pulse-head">💱 新FX V3.5-A (21特徴+G10)</div>
      <div>USD/JPY: <strong>${fxDir} (${fxPos >= 0 ? "+" : ""}${fxPos.toFixed(2)}x)</strong> | CreditZ: <strong>${fx35.credit_z != null ? Number(fx35.credit_z).toFixed(2) : "--"}</strong></div>
      <div class="card-meta mono">G10 L:[${fxLongs}] S:[${fxShorts}] · Q10:${fx35.tail_brake != null ? Number(fx35.tail_brake).toFixed(2) : "--"}</div>
    </div>
    <div class="pulse-item" id="pulseW1Box">
      ${window.__W1_PULSE_HTML || `<div class="pulse-head">⚡ W1.1 1時間足</div><div class="card-meta">W1データ読込中... (VIX ${m.vix ?? "--"} / USDJPY ${m.usdjpy ?? "--"})</div>`}
    </div>
  `;
  const healthEl = document.getElementById("todayPulseHealth");
  if (healthEl) {
    const dh = (DATA.research_audit || {}).daily_health || {};
    const ec = (DATA.research_audit || {}).expectation_cone || {};
    const dhOk = dh.status === "OK";
    const ecAlerts = Array.isArray(ec.alerts) ? ec.alerts.length : 0;
    const dhBadge = dh.status ? `<strong class="${dhOk ? "accent-green" : "accent-amber"}">${dh.status}</strong>` : "--";
    const ecBadge = ec.status ? `<strong class="${ec.status === "OK" && ecAlerts === 0 ? "accent-green" : "accent-amber"}">${ec.status} (警報${ecAlerts}件)</strong>` : "--";
    healthEl.innerHTML = `🩺 日次監査: ${dhBadge} (US欠損:${dh.missing_us_count ?? 0} / JP欠損:${dh.missing_jp_count ?? 0} / 稼働:${dh.active_bots_count ?? "--"}体) &nbsp;|&nbsp; 📐 期待レンジ: ${ecBadge} &nbsp;|&nbsp; SHA: ${String(dh.code_git_sha || "--").slice(0, 8)}`;
  }
}

function renderV3Analytics() {
  // ★ 新モデル StockML V3.0 (2026-12-08) R-04(L=3) & 2027+ Monitors
  const sm = DATA?.stockml_v3;
  const smGrid = document.getElementById("smV3MonitorGrid");
  const smBadge = document.getElementById("smV3Badge");
  if (smGrid) {
    if (!sm || !sm.r04_state) {
      if (smBadge) smBadge.textContent = "次回Actions更新待ち";
      smGrid.innerHTML = `<div class="var-row"><div class="var-title card-meta">次回 GitHub Actions 実行後に新V3.0 (R-04 / JP5本柱 SE11 / Q-06b / Sheaf / Waterfill) が表示されます</div></div>`;
    } else {
      const r04 = sm.r04_state;
      const m27 = sm.monitors_2027 || {};
      const q06 = m27.q06_signals || {};
      const pi = sm.proprietary_indicators || {};
      const al = sm.aladdin_risk || {};
      const cr = al.crisis_replay || {};
      const stq = sm.stooq_crosscheck || {};
      const inv = sm.invariant_check || { passed: true, errors: [] };
      const exdivCnt = Object.keys(sm.jp_exdiv_excluded || {}).length;
      const stqTxt = Object.entries(stq).map(([k, v]) => `${k}:${v.status === "OK" ? `OK(${v.diff_pct}%)` : v.status}`).join(" / ") || "待機中";
      const wfTop = Object.entries(m27.jp_waterfill_top || {}).map(([tk, w]) => `${tk.replace(".T", "")}:${(w * 100).toFixed(1)}%`).join(" / ");
      const gciCls = (pi.GCI_crisis_0_100 || 0) >= 65 ? "accent-red" : ((pi.GCI_crisis_0_100 || 0) >= 30 ? "accent-amber" : "accent-green");
      if (smBadge) smBadge.textContent = `R-04 ${(r04.w_r04_us * 100).toFixed(0)}% · GCI ${pi.GCI_crisis_0_100 ?? "--"} · ${sm.us_data_date}`;
      smGrid.innerHTML = `
        <div class="var-row">
          <div class="var-title">① 米国株防御 R-04(L=3) × CTA自動循環 ＆ 独自危機監視</div>
          <div class="var-vals">
            <span>危機確率3日連続: <strong>${(r04.p_crisis_3d * 100).toFixed(1)}%</strong> · US株倍率: <strong class="${r04.w_r04_us < 0.85 ? "accent-amber" : "accent-green"}">${(r04.w_r04_us * 100).toFixed(0)}%</strong></span>
            <span class="${gciCls}">GCI: <strong>${pi.GCI_crisis_0_100 ?? "--"}/100 (${pi.GCI_regime || "--"})</strong> · CADS ${pi.CADS_divergence_pct !== undefined ? `${pi.CADS_divergence_pct >= 0 ? "+" : ""}${pi.CADS_divergence_pct}%` : "--"}</span>
          </div>
        </div>
        ${al.var99_1d_fhs_jpy !== undefined ? `
        <div class="var-row">
          <div class="var-title">② Mini-Aladdin 横断リスク監査 (E3ハイブリッド統合 300万基準)</div>
          <div class="var-vals">
            <span class="mono">1日99% FHS-VaR: <strong class="accent-amber">${fmtYen(al.var99_1d_fhs_jpy, true)} (${al.var99_1d_fhs_pct}%)</strong> / CVaR ${fmtYen(al.cvar99_1d_fhs_jpy, true)}</span>
            <span class="mono">EWMA年率Vol ${al.ann_vol_ewma_pct}% · 2日同期加重N_eff <strong>${al.effective_bets_rc_entropy}</strong></span>
          </div>
          <div class="var-vals">
            <span class="card-meta mono">2024年8月暴落実リプレイ: <strong>${fmtYen(cr.shock_2024Aug_actual_replay_jpy || 0, true)} (${cr.shock_2024Aug_actual_pct ?? "--"}%)</strong> · 円高10円ショック ${fmtYen(cr.shock_fx_10jpy_stronger_jpy || 0, true)}</span>
          </div>
        </div>
        ` : ""}
        <div class="var-row">
          <div class="var-title">③ 日本株5本柱 (+権利落ち2日前除外) ＆ 単元株参考ガイド</div>
          <div class="var-vals">
            <span>投資率: <strong>${((sm.jp_invested_w || 0) * 100).toFixed(1)}%</strong> (${(sm.jp_orders || []).length}銘柄 · 権利落ち除外 ${exdivCnt}件)</span>
            <span class="card-meta">J-Flow ${pi.J_Flow_Heat_0_100 ?? "--"}/100 · 参考100株最適化充足 ${sm.jp_lot100_opt_coverage_pct ?? "--"}% (自動はS株1株)</span>
          </div>
        </div>
        <div class="var-row">
          <div class="var-title">④ Stooq二重データ照合 ＆ 不変条件テスト</div>
          <div class="var-vals">
            <span class="mono" style="font-size:11px;">${stqTxt}</span>
            <span class="${inv.passed ? "accent-green" : "accent-red"} mono"><strong>${inv.passed ? "✓ INVARIANT PASS" : "🚨 INVARIANT FAIL"}</strong></span>
          </div>
        </div>
        <div class="var-row">
          <div class="var-title">⑤ 2027+非侵襲監視: Q-06b / Sheaf / Waterfill上位5</div>
          <div class="var-vals">
            <span>Q-06b株比: <strong>${Math.round((m27.q06_eq_target || 0) * 100)}%</strong> (G:${q06.growth ? "🟢" : "🔴"} C:${q06.credit ? "🟢" : "🔴"} YC:${q06.yield_curve === null ? "⚪" : (q06.yield_curve ? "🟢" : "🔴")}) · Sheaf λ_min: <strong>${m27.sheaf_frustration_lmin ?? "--"}</strong></span>
            <span class="mono" style="font-size:10.5px;">WF: ${wfTop || "--"}</span>
          </div>
        </div>
        ${sm.d4_fx_hedge_state || sm.a4_mot_governor ? `
        <div class="var-row">
          <div class="var-title">⑥ V3.6/V3.7 ゲート (N5c夜間フロー / N1a日本相関 / D4円高ヘッジ / A4 MOT)</div>
          <div class="var-vals">
            <span class="mono">N5c: <strong>${sm.overnight_flow_20d_pct >= 0 ? "+" : ""}${sm.overnight_flow_20d_pct ?? 0}%</strong> (${sm.overnight_flow_gate ?? 1}x) · N1a JP相関Z: <strong>${sm.jp_corr_z ?? 0}</strong> (${sm.jp_corr_brake_active ? "🔴0.5x" : "🟢通常"})</span>
          </div>
          <div class="var-vals">
            <span class="card-meta mono">D4円高ヘッジ: <strong>${sm.d4_fx_hedge_state?.active ? "🔴発動" : "待機"}</strong> (IRX:${sm.d4_fx_hedge_state?.irx_pct ?? "--"}%, 連続${sm.d4_fx_hedge_state?.streak_days ?? 0}日) · A4 MOT: <strong>${sm.a4_mot_governor?.mult ?? 1.0}x</strong> (ρ=${sm.a4_mot_governor?.corr60 ?? "--"}, Vol=${sm.a4_mot_governor?.port_vol20_pct ?? "--"}%)</span>
          </div>
        </div>
        ` : ""}
        ${sm.nisa_v35_n4_weights ? `
        <div class="var-row">
          <div class="var-title">⑦ 新NISA 無レバ決定版 N4 推奨配分 (50% R-04 + 30% Spinu ERC + 20% P3_LO)</div>
          <div class="var-vals">
            <span class="mono" style="font-size:11px;">${Object.entries(sm.nisa_v35_n4_weights).map(([tk, w]) => `${tk}:${(Number(w) * 100).toFixed(1)}%`).join(" / ")}</span>
          </div>
        </div>
        ` : ""}
      `;
    }
  }

  const v3 = DATA.v3;
  const armorGrid = document.getElementById("v3ArmorGrid");
  const fxGrid = document.getElementById("v3FxGrid");
  const ctaBox = document.getElementById("v3CtaBox");
  const hrpNetEl = document.getElementById("v3HrpNetTable");
  const hrpSlEl = document.getElementById("v3HrpSleevesTable");
  const govBox = document.getElementById("v3GovernanceBox");

  if (!v3) {
    const waitHtml = `<div class="var-row"><div class="var-title">GitHub Actions (Crossandra Daily Run) を1回実行すると V3.0 4軸物理装甲・14本HRP・FX V3.0 データが自動表示されます</div></div>`;
    armorGrid.innerHTML = waitHtml;
    fxGrid.innerHTML = waitHtml;
    ctaBox.innerHTML = `<div class="card-meta">Actions実行待ち</div>`;
    hrpNetEl.innerHTML = "";
    hrpSlEl.innerHTML = "";
    govBox.innerHTML = waitHtml;
    return;
  }

  const arm = v3.armors;
  const badgeColor = (w) => (w >= 0.85 ? "accent-green" : (w >= 0.65 ? "accent-amber" : "accent-red"));
  document.getElementById("v3ArmorFinalBadge").textContent = `4軸装甲 ${arm.w_us_final.toFixed(2)} · MOT ${arm.w_mot.toFixed(2)}`;
  armorGrid.innerHTML = `
    <div class="var-row">
      <div class="var-title">① SPD多様体 リーマン距離 (5資産 20日 vs 252日)</div>
      <div class="var-vals"><span>距離Z: <strong>${arm.spd_z >= 0 ? "+" : ""}${arm.spd_z}σ</strong></span><span class="${badgeColor(arm.w_spd)}">倍率 ${arm.w_spd.toFixed(2)}x</span></div>
    </div>
    <div class="var-row">
      <div class="var-title">② クープマン作用素 EDMD (振動/相転移 2軸)</div>
      <div class="var-vals"><span>振 ${arm.koop_osc.toFixed(2)} / 転 ${arm.koop_trn.toFixed(2)}</span><span class="${badgeColor(arm.w_koop)}">倍率 ${arm.w_koop.toFixed(2)}x</span></div>
    </div>
    <div class="var-row">
      <div class="var-title">③ 分散比 Hurst H_VR (90日レンジブレーキ)</div>
      <div class="var-vals"><span>H_VR: <strong>${arm.hurst_spy.toFixed(3)}</strong></span><span class="${badgeColor(arm.w_hurst_vr)}">倍率 ${arm.w_hurst_vr.toFixed(2)}x</span></div>
    </div>
    <div class="var-row">
      <div class="var-title">④ FRED 連銀金融ストレス (NFCI+STLFSI4 · 5日ラグ)</div>
      <div class="var-vals"><span>Stress: <strong>${arm.fed_stress >= 0 ? "+" : ""}${arm.fed_stress}</strong></span><span class="${badgeColor(arm.w_nfci)}">倍率 ${arm.w_nfci.toFixed(2)}x</span></div>
    </div>
    <div class="var-row">
      <div class="var-title">最外殻 MOT相関崩壊ブレーキ (v_act/v_sum) ＆ 日本株ER20</div>
      <div class="var-vals"><span class="${badgeColor(arm.w_mot)}">MOT ${arm.w_mot.toFixed(2)}x (${arm.mot_collapse})</span><span class="card-meta">N225 ER20: ${arm.w_er_n225.toFixed(2)}x · TV18目安: ${arm.tv18_mult}x</span></div>
    </div>
    <div class="var-row">
      <div class="var-title">参考2軸装甲 min(HYG/LQD CreditSmooth, VIX/VIX3M)</div>
      <div class="var-vals"><span>CreditZ ${arm.credit_z >= 0 ? "+" : ""}${arm.credit_z} · VIX比 ${arm.vix_ratio}</span><span class="card-meta">2軸倍率 ${arm.w_armor_2axis.toFixed(2)}x</span></div>
    </div>
  `;

  // FX Crossandra V3.0
  const fxp = v3.fx_v3_positions;
  const fxr = v3.fx_v3_rules;
  document.getElementById("v3FxPosBadge").textContent = `フル版 ${fxp.v3_full_jpy >= 0 ? "+" : ""}${fxp.v3_full_jpy.toFixed(2)}`;
  fxGrid.innerHTML = `
    <div class="var-row">
      <div class="var-title">V3.0 フル版 (70% V2.1 + 30% Carry + 25% 月末 + 20% COT)</div>
      <div class="var-vals"><span class="${fxp.v3_full_jpy >= 0 ? "accent-green" : "accent-red"}">USD/JPY: <strong>${fxp.v3_full_jpy >= 0 ? "+" : ""}${fxp.v3_full_jpy.toFixed(2)}</strong></span><span class="card-meta">シンプル版: ${fxp.v3_simple_jpy >= 0 ? "+" : ""}${fxp.v3_simple_jpy.toFixed(2)}</span></div>
    </div>
    <div class="var-row">
      <div class="var-title">① V2.1 17特徴LGBM (Credit_Z/Chg20 + Q10ブレーキ)</div>
      <div class="var-vals"><span>USD/JPY: ${fxp.v21_jpy >= 0 ? "+" : ""}${fxp.v21_jpy.toFixed(2)}</span><span class="card-meta">EUR/USD: ${fxp.v21_eur >= 0 ? "+" : ""}${fxp.v21_eur.toFixed(2)}</span></div>
    </div>
    <div class="var-row">
      <div class="var-title">② G10 Carry × Credit / ③ 月末実需 (SPY−EWJ) / ④ CFTC COT</div>
      <div class="var-vals"><span>Carry ${fxr.g10_carry_sig.toFixed(1)} · 月末 ${fxr.eom_sig >= 0 ? "+" : ""}${fxr.eom_sig.toFixed(2)}</span><span class="card-meta">COT: ${fxr.cot_status}</span></div>
    </div>
    ${v3.fx_v35a ? `
    <div class="var-row">
      <div class="var-title">★ 新FX Crossandra V3.5-A (21特徴 Flight-to-Fundamentals + Q10 + E-process)</div>
      <div class="var-vals">
        <span class="${Number(v3.fx_v35a.usdjpy_net_pos || 0) >= 0 ? "accent-green" : "accent-red"}">USD/JPY: <strong>${Number(v3.fx_v35a.usdjpy_net_pos || 0) >= 0 ? "+" : ""}${Number(v3.fx_v35a.usdjpy_net_pos || 0).toFixed(3)}x</strong> (21特徴: ${Number(v3.fx_v35a.v21_pos || 0).toFixed(3)}, Q10:${Number(v3.fx_v35a.tail_brake || 1).toFixed(2)})</span>
        <span class="card-meta mono">E-proc: ${v3.fx_v35a.e_process_val ?? "--"} (${v3.fx_v35a.e_process_status || "--"})</span>
      </div>
    </div>
    ` : ""}
  `;

  // CTA_NE6_VT12 & 14-Sleeve HRP Netting
  const cta = v3.cta_vt12;
  const hrp = v3.hrp14;
  document.getElementById("v3HrpVolBadge").textContent = `14本HRP 20日Vol ${hrp.vol20_pct}%`;
  const ctaMomStr = Object.entries(cta.mom60).map(([k, v]) => `${k}:${v >= 0 ? "+" : ""}${v}%`).join(" / ");
  const ctaAllocStr = Object.entries(cta.weights).map(([k, v]) => `<strong>${k} ${(v * 100).toFixed(1)}%</strong>`).join(" · ");
  ctaBox.innerHTML = `
    <div><strong>[第4の柱 CTA_NE6_VT12 今週の発注]</strong> ${ctaAllocStr}</div>
    <div class="mono" style="font-size:10.5px; color:var(--muted); margin-top:4px;">60日Mom: ${ctaMomStr} · USDJPY60d: ${cta.fx_mom60_pct >= 0 ? "+" : ""}${cta.fx_mom60_pct}%</div>
    <div class="mono" style="font-size:10.5px; color:var(--amber); margin-top:4px;">14本HRP 為替ヘッジ保険(H2/H7/H10) USD/JPY売目安: ${(hrp.usd_hedge_frac * 100).toFixed(1)}%</div>
  `;

  const cap = getActiveCapital();
  const netRows = Object.entries(hrp.net_alloc || {});
  hrpNetEl.innerHTML = `
    <table class="mini-table">
      <thead><tr><th>ETF / FX (14本合算)</th><th>比率</th><th>金額目安</th></tr></thead>
      <tbody>
        ${netRows.map(([tk, w]) => `
          <tr>
            <td><strong>${tk}</strong> <span class="acct-tag">${ACCOUNT_MAP[tk] || "ETF"}</span></td>
            <td>${(w * 100).toFixed(1)}%</td>
            <td>${fmtYen(cap * w)}</td>
          </tr>
        `).join("")}
      </tbody>
    </table>
  `;

  const slRows = Object.entries(hrp.sleeve_weights || {});
  hrpSlEl.innerHTML = `
    <table class="mini-table">
      <thead><tr><th>厳選14スリーブ (因果252日HRP)</th><th>配分比率</th></tr></thead>
      <tbody>
        ${slRows.map(([nm, w]) => `<tr><td>${nm}</td><td>${(w * 100).toFixed(1)}%</td></tr>`).join("")}
      </tbody>
    </table>
  `;

  // Live Governance & DD Protocol
  const gov = v3.governance || {};
  const freezeEnd = new Date(`${gov.freeze_end || "2027-06-06"}T00:00:00`);
  const remDays = Math.max(0, Math.ceil((freezeEnd - new Date()) / 86400000));
  const eqHist = getActiveEquityHistory();
  let curDdPct = 0;
  if (eqHist.length >= 2) {
    const peak = Math.max(...eqHist.map((p) => p.equity));
    const lastEq = eqHist[eqHist.length - 1].equity;
    curDdPct = peak > 0 ? ((lastEq / peak) - 1) * 100 : 0;
  }
  const ddCls = curDdPct <= (gov.dd_stop_pct || -38) ? "accent-red" : (curDdPct <= (gov.dd_warn_pct || -25) ? "accent-amber" : "accent-green");
  document.getElementById("v3FreezeBadge").textContent = remDays > 0 ? `ロジック凍結 残${remDays}日` : "凍結期間満了";
  govBox.innerHTML = `
    <div class="var-row">
      <div class="var-title">ロジック変更禁止期間 (事前登録ガバナンス)</div>
      <div class="var-vals"><span>${gov.freeze_start} 〜 ${gov.freeze_end}</span><span class="accent-green">残 ${remDays}日</span></div>
    </div>
    <div class="var-row">
      <div class="var-title">現在ドローダウン vs 撤退トリガー (警告 -25% / 強制縮小 -38%)</div>
      <div class="var-vals"><span class="${ddCls}">現在DD: <strong>${curDdPct.toFixed(2)}%</strong></span><span class="card-meta">${curDdPct <= -38 ? "🚨 強制50%縮小" : (curDdPct <= -25 ? "⚠️ 緊急点検" : "✓ 安全圏内")}</span></div>
    </div>
    <div class="var-row">
      <div class="var-title">実運用保守目安 (生存者・多重検定割引後)</div>
      <div class="var-vals"><span>CAGR ${gov.conservative_cagr} · SR ${gov.conservative_sharpe}</span><span class="card-meta">想定DD ${gov.conservative_dd}</span></div>
    </div>
  `;
}

function renderJpAndTdnet() {
  const js = DATA.jp_short;
  const td = DATA.tdnet;
  const macroBox = document.getElementById("jpMacroBox");
  const ordersEl = document.getElementById("jpOrdersTable");
  const newEntEl = document.getElementById("jpNewEntriesBox");
  const themesEl = document.getElementById("jpThemesGrid");
  const tdListEl = document.getElementById("tdnetList");

  if (!js) {
    macroBox.innerHTML = `<div class="card-meta">次回Actions実行後に日本株短期6エンジン・6大テーマデータが表示されます</div>`;
    ordersEl.innerHTML = "";
    newEntEl.innerHTML = "";
    themesEl.innerHTML = `<div class="var-row"><div class="var-title">Actions実行待ち</div></div>`;
  } else {
    document.getElementById("jpShortMeta").textContent = `${js.data_date} · 投資率 ${js.invested_pct}%`;
    macroBox.innerHTML = `
      <div><strong>日経225 ¥${js.n225_close.toLocaleString()}</strong> (MA100${js.n225_above_ma100 ? "上 🟢" : "下 🔴"} · H_VR ${js.n225_hurst_vr} · Vol20 ${js.n225_vol20_pct}%)</div>
      <div class="mono" style="font-size:11px; color:var(--muted); margin-top:4px;">大型30銘柄スイング60% (ST25/12/30/34) + 6大テーマ連想買い40% (TH6/TH5) · 円現金 ${js.cash_pct}%</div>
    `;

    const cap = Number(STATE.capital_jpy || 3000000);
    const orders = js.orders || [];
    ordersEl.innerHTML = orders.length ? `
      <table class="mini-table">
        <thead><tr><th>銘柄</th><th>現在値</th><th>目標</th><th>100株目安</th><th>前回比</th><th>判定</th></tr></thead>
        <tbody>
          ${orders.map((o) => {
            const amt = cap * o.weight;
            const sh100 = o.price_jpy > 0 ? Math.floor((amt / o.price_jpy) / 100) * 100 : 0;
            const actCls = o.action === "BUY" ? "accent-green" : (o.action === "SELL" ? "accent-red" : "card-meta");
            return `
              <tr>
                <td><strong>${o.code}</strong> ${o.name}</td>
                <td>¥${Math.round(o.price_jpy).toLocaleString()}</td>
                <td>${(o.weight * 100).toFixed(1)}%</td>
                <td>${sh100}株</td>
                <td>${o.diff_weight >= 0 ? "+" : ""}${(o.diff_weight * 100).toFixed(1)}%</td>
                <td class="${actCls}"><strong>${o.action}</strong></td>
              </tr>
            `;
          }).join("")}
        </tbody>
      </table>
    ` : `<div class="card-meta">該当発注なし（フルキャッシュ待機）</div>`;

    const entries = Object.entries(js.today_new_entries || {});
    newEntEl.innerHTML = entries.map(([ename, arr]) => `
      <div class="var-row">
        <div class="var-title">${ename}</div>
        <div style="font-size:11.5px; color:var(--text);">${arr.length ? arr.join(" / ") : "新規点火なし"}</div>
      </div>
    `).join("");

    themesEl.innerHTML = (js.themes || []).map((th) => `
      <div class="var-row">
        <div class="var-title">${th.theme} ${th.is_burst ? '<span class="badge add">★連想バースト</span>' : ""}</div>
        <div class="var-vals">
          <span class="${th.rel5_pct >= 0 ? "accent-green" : "accent-red"}">5日超過 ${th.rel5_pct >= 0 ? "+" : ""}${th.rel5_pct}%</span>
          <span class="card-meta">出来高 ${th.burst_pct}% · 報道 ${th.news_per_day >= 0 ? `${th.news_per_day}件/日` : "--"}</span>
        </div>
      </div>
    `).join("");
  }

  if (!td) {
    document.getElementById("tdnetMeta").textContent = "待機中";
    tdListEl.innerHTML = `<div class="trade-card"><div class="card-meta">次回Actions実行後に東証TDnet一次材料（PDF解析付）が表示されます</div></div>`;
  } else {
    document.getElementById("tdnetMeta").textContent = `${td.scan_date} · ${td.hits_count}件 / 全${td.scanned_total}開示`;
    const hits = td.hits || [];
    tdListEl.innerHTML = hits.length ? hits.map((h) => {
      const tierCls = h.tier === "S-TIER" ? "close" : (h.tier === "A-TIER" ? "add" : "trim");
      const linkHtml = h.pdf_url ? `<a href="${h.pdf_url}" target="_blank" rel="noopener noreferrer" class="mini-btn" style="text-decoration:none;">📄 PDFを開く</a>` : "";
      return `
        <div class="trade-card">
          <div class="trade-card-top">
            <div class="act-name-wrap">
              <span class="act-asset">${h.code} ${h.name}</span>
              <span class="badge ${tierCls}">${h.tier} (${h.score})</span>
            </div>
            <span class="card-meta mono">${h.time}</span>
          </div>
          <div style="font-size:12px; color:var(--text); margin:4px 0;">${h.title}</div>
          <div class="trade-card-foot">
            <span class="mono" style="font-size:10.5px;">${h.tags}${h.pdf_note ? ` | ${h.pdf_note}` : ""}</span>
            ${linkHtml}
          </div>
        </div>
      `;
    }).join("") : `<div class="trade-card"><div class="card-meta">高スコア一次好材料なし (最低スコア22)</div></div>`;
  }
}

function renderResearchAudit() {
  const ra = DATA?.research_audit;
  const healthEl = document.getElementById("resHealthBox");
  const coneEl = document.getElementById("resConeTable");
  const coneRefEl = document.getElementById("resConeRefBox");
  const v3IcEl = document.getElementById("resV3IcBox");
  const statsEl = document.getElementById("resStatsTable");
  const icEl = document.getElementById("resJpIcBox");
  const armEl = document.getElementById("resArmorBox");
  const corrEl = document.getElementById("resCorrTable");
  const driftEl = document.getElementById("resDriftBox");
  if (!statsEl) return;

  if (!ra || !ra.model_stats) {
    statsEl.innerHTML = `<div class="card-meta">次回 GitHub Actions 実行後からライブ統計監査・DSR・RankIC・特徴量ドリフトが表示されます</div>`;
    if (healthEl) healthEl.innerHTML = `<div class="var-row"><div class="var-title">次回Actions実行後から稼働ヘルスが表示されます</div></div>`;
    if (coneEl) coneEl.innerHTML = `<div class="card-meta">次回Actions実行後から期待レンジ(コーン)が表示されます</div>`;
    if (v3IcEl) v3IcEl.innerHTML = `<div class="var-row"><div class="var-title">データ待機中</div></div>`;
    if (icEl) icEl.innerHTML = `<div class="var-row"><div class="var-title">データ待機中</div></div>`;
    if (armEl) armEl.innerHTML = `<div class="var-row"><div class="var-title">データ待機中</div></div>`;
    if (corrEl) corrEl.innerHTML = `<div class="card-meta">データ待機中</div>`;
    if (driftEl) driftEl.innerHTML = `<div class="var-row"><div class="var-title">データ待機中</div></div>`;
    return;
  }

  // 0A. Daily System Health & Code Version Check
  if (healthEl) {
    const hc = ra.daily_health;
    const hmEl = document.getElementById("resHealthMeta");
    if (!hc) {
      if (hmEl) hmEl.textContent = "次回Actions反映";
      healthEl.innerHTML = `<div class="var-row"><div class="var-title card-meta">次回Actions実行からコード版数・鮮度・欠損ログが毎日自動記録されます</div></div>`;
    } else {
      const hCls = hc.status === "ALERT" ? "accent-red" : (hc.status === "WARN" ? "accent-amber" : "accent-green");
      if (hmEl) {
        hmEl.textContent = `${hc.status} · Code:${hc.code_git_sha || "--"}`;
        hmEl.className = `card-meta mono ${hCls}`;
      }
      const issHtml = (hc.issues && hc.issues.length > 0)
        ? hc.issues.map((s) => `<div class="var-row"><div class="var-title accent-amber">⚠️ ${s}</div></div>`).join("")
        : `<div class="var-row"><div class="var-title accent-green">✓ 全チェック正常 (欠損・遅延・異常なし)</div><div class="var-vals"><span class="card-meta">ヘルス履歴 ${hc.days_logged || 1}日蓄積 · 新V3.0 ${hc.new_bots_ok || 0}/${hc.new_bots_expected || 6}体稼働</span></div></div>`;
      healthEl.innerHTML = `
        <div class="var-row">
          <div class="var-title">データ鮮度 ＆ 欠損銘柄数</div>
          <div class="var-vals">
            <span class="mono">US: ${hc.market_date || "--"} (遅延${hc.us_lag_days ?? "--"}日 / 欠損${hc.missing_us_count ?? 0})</span>
            <span class="mono">JP: ${hc.jp_data_date || "--"} (遅延${hc.jp_lag_days ?? "--"}日 / 欠損${hc.missing_jp_count ?? 0})</span>
          </div>
        </div>
        <div class="var-row">
          <div class="var-title">コード・設定ハッシュ (改ざん・変更台帳)</div>
          <div class="var-vals"><span class="mono">Git: ${hc.code_git_sha || "--"} · Config: ${hc.config_hash || "--"}</span><span class="card-meta">${hc.checked_at_jst || ""}</span></div>
        </div>
        ${issHtml}
      `;
    }
  }

  // 0B. Conservative Expectation Cone (mean_scale=0.5 Fault / Too-Good-To-Be-True Detector)
  if (coneEl) {
    const ec = ra.expectation_cone;
    const cmEl = document.getElementById("resConeMeta");
    if (!ec || !ec.models || ec.models.length === 0) {
      if (cmEl) cmEl.textContent = "次回Actions反映";
      coneEl.innerHTML = `<div class="card-meta">次回Actions実行から保守的期待レンジ(p05..p95)の自動故障検知が表示されます</div>`;
      if (coneRefEl) coneRefEl.textContent = "";
    } else {
      const cCls = ec.status === "ALERT" ? "accent-red" : (ec.status === "WARN" ? "accent-amber" : "accent-green");
      if (cmEl) {
        cmEl.textContent = `${ec.status} (平均0.5x保守割引)`;
        cmEl.className = `card-meta mono ${cCls}`;
      }
      const coneGaugeEl = document.getElementById("resConeGauge");
      if (coneGaugeEl) {
        const gMin = Math.min(-10, ...ec.models.map((m) => Math.min(Number(m.p05 || 0), Number(m.actual_pct || 0)))) - 1;
        const gMax = Math.max(10, ...ec.models.map((m) => Math.max(Number(m.p95 || 0), Number(m.actual_pct || 0)))) + 1;
        const gSpan = Math.max(gMax - gMin, 1e-6);
        const pct = (v) => Math.max(0, Math.min(100, ((Number(v) - gMin) / gSpan) * 100));
        coneGaugeEl.innerHTML = ec.models.map((m) => {
          const dotColor = m.status === "BELOW_P05" ? "#F87171" : (m.status === "ABOVE_P95" ? "#F59E0B" : "#34D399");
          return `
            <div class="cone-row">
              <div class="cone-label"><span>${m.label}</span><strong style="color:${dotColor};">${m.actual_pct >= 0 ? "+" : ""}${m.actual_pct.toFixed(2)}%</strong></div>
              <div class="cone-track">
                <div class="cone-outer" style="left:${pct(m.p05)}%;width:${Math.max(0.5, pct(m.p95) - pct(m.p05))}%;"></div>
                <div class="cone-inner" style="left:${pct(m.p25)}%;width:${Math.max(0.5, pct(m.p75) - pct(m.p25))}%;"></div>
                <div class="cone-mid" style="left:${pct(m.p50)}%;"></div>
                <div class="cone-dot" style="left:${pct(m.actual_pct)}%;background:${dotColor};" title="実績 ${m.actual_pct}% (p05:${m.p05}% / p50:${m.p50}% / p95:${m.p95}%)"></div>
              </div>
            </div>
          `;
        }).join("") + `<div class="card-meta" style="font-size:10px;margin-top:4px;">薄帯: p05〜p95 · 濃帯: p25〜p75 · 縦線: 中央値p50 · 点: 現在実績</div>`;
      }
      coneEl.innerHTML = `
        <table class="mini-table">
          <thead><tr><th>新V3.0モデル</th><th>日数</th><th>実績</th><th>下端p05</th><th>中央p50</th><th>上端p95</th><th>判定</th></tr></thead>
          <tbody>
            ${ec.models.map((m) => {
              const stCls = m.status === "BELOW_P05" ? "accent-red" : (m.status === "ABOVE_P95" ? "accent-amber" : (m.status === "IN_RANGE" ? "accent-green" : "card-meta"));
              const stTxt = m.status === "BELOW_P05" ? "🚨下端割れ" : (m.status === "ABOVE_P95" ? "⚠️出来すぎ" : (m.status === "IN_RANGE" ? "🟢正常" : "蓄積中"));
              return `
                <tr>
                  <td><strong>${m.label}</strong></td>
                  <td>${m.n_ret}d</td>
                  <td class="${m.actual_pct >= 0 ? "accent-green" : "accent-red"}"><strong>${m.actual_pct >= 0 ? "+" : ""}${m.actual_pct.toFixed(2)}%</strong></td>
                  <td>${m.p05 >= 0 ? "+" : ""}${m.p05.toFixed(1)}%</td>
                  <td>${m.p50 >= 0 ? "+" : ""}${m.p50.toFixed(1)}%</td>
                  <td>${m.p95 >= 0 ? "+" : ""}${m.p95.toFixed(1)}%</td>
                  <td class="${stCls}"><strong>${stTxt}</strong></td>
                </tr>
              `;
            }).join("")}
          </tbody>
        </table>
      `;
      if (coneRefEl && ec.ref_master_horizons) {
        const h3 = ec.ref_master_horizons["3m_63d"];
        const h6 = ec.ref_master_horizons["6m_126d"];
        const h12 = ec.ref_master_horizons["1y_252d"];
        const fmtBand = (o) => o ? `[p05 ${o.p05 >= 0 ? "+" : ""}${o.p05}% .. p50 ${o.p50 >= 0 ? "+" : ""}${o.p50}% .. p95 ${o.p95 >= 0 ? "+" : ""}${o.p95}%]` : "--";
        const edet = ra.sf_edet;
        const edetHtml = edet && edet.models && edet.models.length
          ? `<br />🛡️ <strong>SF-EDET逐次劣化監視</strong> (停止閾値 B=${edet.stop_threshold}): <strong>${edet.status}</strong> — `
            + edet.models.slice(0, 4).map((x) => `${x.label.replace(/^★?新V3\.\d\s*/, "")} R=${x.R_t}(${x.status})`).join(" / ")
          : "";
        coneRefEl.innerHTML = `📌 統合マスター保守基準帯 (平均0.5x): 3ヶ月 ${fmtBand(h3)} / 半年 ${fmtBand(h6)} / 1年 ${fmtBand(h12)}${edetHtml}<br />※ 下位5%割れ＝バグ・コスト想定違い・構造変化を要点検 ／ 上位5%超え＝先読み・約定理想化バグを要点検`;
      }
    }
  }

  // 1. Live Statistical Audit & Implementation Shortfall (Generation Filtered)
  const nTrials = ra.n_trials_ledger || 120;
  const allStats = ra.model_stats || [];
  const newStats = allStats.filter((m) => (m.generation || (isNewGenKey(m.bot_key) ? "NEW" : "LEGACY")) === "NEW");
  const legStats = allStats.filter((m) => (m.generation || (isNewGenKey(m.bot_key) ? "NEW" : "LEGACY")) !== "NEW");
  if (ACTIVE_RES_GEN === "NEW" && newStats.length === 0 && legStats.length > 0) ACTIVE_RES_GEN = "LEGACY";
  document.querySelectorAll("#resGenPills .pill").forEach((p) => p.classList.toggle("active", p.dataset.rgen === ACTIVE_RES_GEN));
  const showStats = ACTIVE_RES_GEN === "NEW" ? newStats : (ACTIVE_RES_GEN === "LEGACY" ? legStats : allStats);

  document.getElementById("resStatsMeta").textContent = `試行台帳 N=${nTrials}補正 · 表示${showStats.length}/${allStats.length}体`;
  if (showStats.length === 0) {
    statsEl.innerHTML = `<div class="card-meta">paper_equity.csv 蓄積待ちです</div>`;
  } else {
    statsEl.innerHTML = `
      <table class="mini-table">
        <thead>
          <tr><th>モデル</th><th>日数</th><th>現実1x</th><th>無コスト</th><th>鬼2x</th><th>コスト差</th><th>Sharpe</th><th>DSR</th><th>対SPY IR</th><th>MaxDD</th></tr>
        </thead>
        <tbody>
          ${showStats.map((m) => {
            const ready = Boolean(m.stat_ready) && m.sharpe != null;
            const readyTag = ready ? "" : " <span class='card-meta'>(蓄積中)</span>";
            const srText = ready ? `${m.sharpe >= 0 ? "+" : ""}${Number(m.sharpe).toFixed(2)}` : `<span class='card-meta'>--</span>`;
            const srCls = ready ? (m.sharpe >= 0 ? "accent-green" : "accent-red") : "";
            const dsrText = ready && m.dsr_pct != null ? `${Number(m.dsr_pct).toFixed(1)}%` : `<span class='card-meta'>--</span>`;
            const dsrCls = ready && m.dsr_pct != null ? (m.dsr_pct >= 95 ? "accent-green" : (m.dsr_pct < 50 ? "accent-red" : "accent-amber")) : "";
            const irText = ready && m.ir_vs_spy != null ? `${m.ir_vs_spy >= 0 ? "+" : ""}${Number(m.ir_vs_spy).toFixed(2)}` : `<span class='card-meta'>--</span>`;
            return `
              <tr>
                <td><strong>${m.label}</strong>${readyTag}</td>
                <td>${m.n_days}</td>
                <td class="${m.ret_pct >= 0 ? "accent-green" : "accent-red"}">${m.ret_pct >= 0 ? "+" : ""}${m.ret_pct.toFixed(2)}%</td>
                <td>${m.ret_ideal_pct >= 0 ? "+" : ""}${m.ret_ideal_pct.toFixed(2)}%</td>
                <td class="${m.ret_2x_pct >= 0 ? "accent-green" : "accent-red"}">${m.ret_2x_pct >= 0 ? "+" : ""}${m.ret_2x_pct.toFixed(2)}%</td>
                <td class="accent-amber">-${m.cost_drag_1x_pct.toFixed(2)}%</td>
                <td class="${srCls}">${srText}</td>
                <td class="${dsrCls}">${dsrText}</td>
                <td>${irText}</td>
                <td class="accent-red">${m.max_dd_pct.toFixed(2)}%</td>
              </tr>
            `;
          }).join("")}
        </tbody>
      </table>
      <div class="card-meta" style="margin-top:6px;">
        ※ DSRは試行台帳N=${nTrials}補正後の真のエッジ確率。e-LORDオンラインFDR(α=10%): <strong>${ra.elord_fdr?.status || "蓄積中"}</strong>（20営業日未満は参考値）。
      </div>
    `;
  }

  // 2A. New V3.0 JP 50-Stock Live Cross-Sectional RankIC
  if (v3IcEl) {
    const v3ic = ra.v3_jp5_live_ic || { dates_logged: 0, stocks_per_day: 0, horizons: {} };
    const v3Meta = document.getElementById("resV3IcMeta");
    if (v3Meta) v3Meta.textContent = `記録 ${v3ic.dates_logged}日 · ${v3ic.stocks_per_day}銘柄/日`;
    const hKeysV3 = ["1d", "5d", "20d"];
    const hasV3Ic = hKeysV3.some((hk) => (v3ic.horizons?.[hk]?.blend_weight?.n || 0) > 0);
    if (!hasV3Ic) {
      v3IcEl.innerHTML = `
        <div class="var-row">
          <div class="var-title">新V3.0 全50銘柄・毎日生スコア蓄積中 (${v3ic.dates_logged}日記録済)</div>
          <div class="var-vals"><span class="card-meta">v3_jp5_scores_log.csv に5本柱全銘柄を毎日記録中。2営業日〜で1D/5D/20D RankICを自動採点します</span></div>
        </div>
      `;
    } else {
      v3IcEl.innerHTML = hKeysV3.map((hk) => {
        const h = v3ic.horizons?.[hk] || {};
        const fmtIc = (obj) => {
          if (!obj || !obj.n) return `<span class="card-meta">待機(0日)</span>`;
          const cls = obj.mean_ic >= 0.03 ? "accent-green" : (obj.mean_ic < 0 ? "accent-red" : "");
          return `<span class="mono ${cls}"><strong>${obj.mean_ic >= 0 ? "+" : ""}${obj.mean_ic.toFixed(4)}</strong> (IR ${obj.ic_ir}, 正率${obj.pos_rate}%, n=${obj.n})</span>`;
        };
        return `
          <div class="var-row">
            <div class="var-title">${hk.toUpperCase()} 先リターン断面 RankIC (新V3.0 5本柱)</div>
            <div class="var-vals"><span>5本柱合算: ${fmtIc(h.blend_weight)}</span></div>
            <div class="var-vals"><span class="card-meta">ST25(-IBS): ${fmtIc(h.neg_ibs)} · SE11(52w高値比): ${fmtIc(h.near52w)} · MF8資金流: ${fmtIc(h.mf8_flow)}</span></div>
          </div>
        `;
      }).join("");
    }
  }

  // 2B. Legacy JP 50-Stock Live Cross-Sectional RankIC
  const jic = ra.jp_live_ic || { dates_logged: 0, stocks_per_day: 0, horizons: {} };
  document.getElementById("resJpIcMeta").textContent = `記録 ${jic.dates_logged}日 · ${jic.stocks_per_day}銘柄/日`;
  const hKeys = ["1d", "5d", "20d"];
  const hasAnyIc = hKeys.some((hk) => (jic.horizons?.[hk]?.blend_weight?.n || 0) > 0);
  if (!hasAnyIc) {
    icEl.innerHTML = `
      <div class="var-row">
        <div class="var-title">全50銘柄ログ蓄積中 (${jic.dates_logged}日記録済)</div>
        <div class="var-vals"><span class="card-meta">2営業日以上で1D RankIC、6営業日以上で5D RankIC、21営業日以上で20D RankICを自動採点します</span></div>
      </div>
    `;
  } else {
    icEl.innerHTML = hKeys.map((hk) => {
      const h = jic.horizons?.[hk] || {};
      const fmtIc = (obj) => {
        if (!obj || !obj.n) return `<span class="card-meta">待機(0日)</span>`;
        const cls = obj.mean_ic >= 0.03 ? "accent-green" : (obj.mean_ic < 0 ? "accent-red" : "");
        return `<span class="mono ${cls}"><strong>${obj.mean_ic >= 0 ? "+" : ""}${obj.mean_ic.toFixed(4)}</strong> (IR ${obj.ic_ir}, 正率${obj.pos_rate}%, n=${obj.n})</span>`;
      };
      return `
        <div class="var-row">
          <div class="var-title">${hk.toUpperCase()} 先リターン断面 RankIC</div>
          <div class="var-vals"><span>6エンジン合算: ${fmtIc(h.blend_weight)}</span></div>
          <div class="var-vals"><span class="card-meta">逆張り(-IBS): ${fmtIc(h.neg_ibs)} · 20日モメンタム: ${fmtIc(h.mom_20d)}</span></div>
        </div>
      `;
    }).join("");
  }

  // 3. Armor & MOT Counterfactual & Regimes
  const aa = ra.armor_audit || { n_snapshots: 0, unarmored_spy_pct: 0, armored_spy_pct: 0, armor_net_alpha_pct: 0, avg_armor_mult: 1, regimes: [] };
  document.getElementById("resArmorMeta").textContent = `PIT ${aa.n_snapshots}日 · 平均倍率 ${aa.avg_armor_mult}x`;
  const alphaCls = aa.armor_net_alpha_pct >= 0 ? "accent-green" : "accent-red";
  armEl.innerHTML = `
    <div class="var-row">
      <div class="var-title">無装甲 SPY vs 4軸装甲×MOT 適用SPY (ライブ純寄与)</div>
      <div class="var-vals">
        <span>無装甲: <strong>${aa.unarmored_spy_pct >= 0 ? "+" : ""}${aa.unarmored_spy_pct.toFixed(2)}%</strong> / 装甲済: <strong>${aa.armored_spy_pct >= 0 ? "+" : ""}${aa.armored_spy_pct.toFixed(2)}%</strong></span>
        <span class="${alphaCls}">純寄与: <strong>${aa.armor_net_alpha_pct >= 0 ? "+" : ""}${aa.armor_net_alpha_pct.toFixed(2)}%</strong></span>
      </div>
    </div>
    ${(aa.regimes || []).map((rg) => `
      <div class="var-row">
        <div class="var-title">${rg.name} (${rg.days}日)</div>
        <div class="var-vals">
          <span class="card-meta">無装甲 ${rg.unarmored_pct >= 0 ? "+" : ""}${rg.unarmored_pct.toFixed(2)}% vs 装甲 ${rg.armored_pct >= 0 ? "+" : ""}${rg.armored_pct.toFixed(2)}%</span>
          <span class="${rg.armor_diff_pct >= 0 ? "accent-green" : "accent-red"}">差 ${rg.armor_diff_pct >= 0 ? "+" : ""}${rg.armor_diff_pct.toFixed(2)}%</span>
        </div>
      </div>
    `).join("") || `<div class="var-row"><div class="var-title card-meta">PITスナップショット2日以上でレジーム別分解が表示されます</div></div>`}
  `;

  // 4. 8-Model Live Correlation Matrix
  const cm = ra.corr_matrix || { labels: [], matrix: [], n_days: 0 };
  document.getElementById("resCorrMeta").textContent = cm.n_days >= 3 ? `実測 ${cm.n_days}営業日` : "3営業日以上で算出";
  if (!cm.labels || cm.labels.length < 2 || cm.n_days < 3) {
    corrEl.innerHTML = `<div class="card-meta">全8モデルの日次リターンが3営業日以上溜まると実測相関マトリクスが表示されます</div>`;
  } else {
    const corrAlertsEl = document.getElementById("resCorrAlerts");
    if (corrAlertsEl) {
      const hiPairs = [];
      for (let i = 0; i < cm.labels.length; i++) {
        for (let j = i + 1; j < cm.labels.length; j++) {
          const val = Number((cm.matrix[i] || [])[j] || 0);
          if (val >= 0.8) hiPairs.push(`${cm.labels[i]} × ${cm.labels[j]} (${val.toFixed(2)})`);
        }
      }
      corrAlertsEl.innerHTML = hiPairs.length
        ? `<div class="card-meta" style="color:#F59E0B;">⚠️ 高相関ペア (分散重複注意 ≥0.80): <strong>${hiPairs.join(" / ")}</strong></div>`
        : `<div class="card-meta accent-green">✓ 高相関重複ペア (≥0.80) なし — 良好な分散状態です</div>`;
    }
    corrEl.innerHTML = `
      <table class="mini-table">
        <thead>
          <tr><th>Model</th>${cm.labels.map((lb) => `<th>${lb}</th>`).join("")}</tr>
        </thead>
        <tbody>
          ${cm.matrix.map((row, i) => `
            <tr>
              <td><strong>${cm.labels[i]}</strong></td>
              ${row.map((v, j) => {
                const cls = i === j ? "card-meta" : (v >= 0.7 ? "accent-red" : (v <= 0.1 ? "accent-green" : ""));
                return `<td class="${cls}">${v.toFixed(2)}</td>`;
              }).join("")}
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  }

  // 5. FX 17-Feature Drift Alert
  const fd = ra.feature_drift || { status: "NORMAL", max_abs_z: 0, alert_count: 0, alerts: [] };
  const fdCls = fd.status === "DRIFT_ALERT" ? "accent-red" : (fd.status === "DRIFT_WARN" ? "accent-amber" : "accent-green");
  const driftMetaEl = document.getElementById("resDriftMeta");
  driftMetaEl.textContent = `${fd.status} (最大 |Z|=${fd.max_abs_z}σ)`;
  driftMetaEl.className = `card-meta mono ${fdCls}`;
  if (!fd.alerts || fd.alerts.length === 0) {
    driftEl.innerHTML = `
      <div class="var-row">
        <div class="var-title accent-green">✓ 学習分布との乖離なし (全17特徴量 |Z| &lt; 2.0σ)</div>
        <div class="var-vals"><span class="card-meta">LightGBM学習時の特徴量分布内で安定稼働しています</span></div>
      </div>
    `;
  } else {
    driftEl.innerHTML = fd.alerts.map((al) => `
      <div class="var-row">
        <div class="var-title">
          <span class="badge ${al.severity === "ALERT" ? "close" : "trim"}">${al.severity}</span> ${al.name}
        </div>
        <div class="var-vals">
          <span class="mono">${al.display}</span>
          <span class="${al.severity === "ALERT" ? "accent-red" : "accent-amber"} mono">Z = ${al.z >= 0 ? "+" : ""}${al.z.toFixed(2)}σ</span>
        </div>
      </div>
    `).join("");
  }

  // 6. Meta-Labeling 2nd-Stage Shadow AI Audit (Existing Models Untouched)
  const ml = DATA?.meta_labeling;
  const metaBox = document.getElementById("resMetaBox");
  const metaTbl = document.getElementById("resMetaJpTable");
  const metaBadge = document.getElementById("resMetaBadge");
  if (metaBox) {
    if (!ml || !ml.jp_oos) {
      metaBadge.textContent = "次回Actions学習待機";
      metaBox.innerHTML = `<div class="var-row"><div class="var-title card-meta">次回 GitHub Actions 実行時に Purged Walk-Forward で自動学習し、シャドウ2体（日本株×メタML / FX×メタML）のOOS監査結果を表示します</div></div>`;
      if (metaTbl) metaTbl.innerHTML = "";
    } else {
      metaBadge.textContent = `${ml.saved_at || ""} · 既存不変`;
      const jo = ml.jp_oos || {};
      const fo = ml.fx_oos || {};
      const fxd = ml.fx_decision || {};
      const stCls = (st) => st === "VALIDATED_EDGE" ? "accent-green" : (st === "WEAK_EDGE" ? "accent-amber" : "accent-red");
      metaBox.innerHTML = `
        <div class="var-row">
          <div class="var-title">🇯🇵 日本株6エンジン × メタAI (Purged WF OOS · n=${jo.oos_n_events || 0}) <span class="mono ${stCls(jo.status)}">[${jo.status || "--"}]</span></div>
          <div class="var-vals">
            <span>OOS AUC: <strong>${jo.oos_auc ?? "--"}</strong></span>
            <span>勝率: ${jo.base_win_rate ?? "--"}% → <strong class="${(jo.win_rate_lift || 0) >= 0 ? "accent-green" : "accent-red"}">${jo.meta_win_rate ?? "--"}% (${(jo.win_rate_lift || 0) >= 0 ? "+" : ""}${jo.win_rate_lift ?? 0}%)</strong></span>
          </div>
          <div class="var-vals">
            <span class="card-meta">通過率 ${jo.pass_rate_pct ?? "--"}%</span>
            <span class="card-meta">OOS Sharpe: ${jo.oos_sharpe_base ?? "--"} → <strong>${jo.oos_sharpe_meta ?? "--"}</strong></span>
          </div>
        </div>
        <div class="var-row">
          <div class="var-title">💱 FX V3.0 × メタAI (Purged WF OOS · n=${fo.oos_n_events || 0}) <span class="mono ${stCls(fo.status)}">[${fo.status || "--"}]</span></div>
          <div class="var-vals">
            <span>OOS AUC: <strong>${fo.oos_auc ?? "--"}</strong></span>
            <span>勝率: ${fo.base_win_rate ?? "--"}% → <strong class="${(fo.win_rate_lift || 0) >= 0 ? "accent-green" : "accent-red"}">${fo.meta_win_rate ?? "--"}% (${(fo.win_rate_lift || 0) >= 0 ? "+" : ""}${fo.win_rate_lift ?? 0}%)</strong></span>
          </div>
          <div class="var-vals">
            <span>本日のFX判定: <strong class="${fxd.verdict === "PASS" ? "accent-green" : "accent-amber"}">${fxd.verdict || "--"}</strong> (勝率予測 ${fxd.p_meta_pct ?? "--"}% · 倍率 ${fxd.scale ?? 1}x)</span>
            <span class="card-meta">USD/JPY ${fxd.primary_jpy ?? 0} → ${fxd.meta_jpy ?? 0}</span>
          </div>
        </div>
      `;
      const jds = ml.jp_decisions || [];
      if (metaTbl) {
        metaTbl.innerHTML = jds.length ? `
          <table class="mini-table">
            <thead><tr><th>銘柄</th><th>判定</th><th>勝率予測</th><th>倍率</th><th>1次%</th><th>メタ%</th></tr></thead>
            <tbody>
              ${jds.map((d) => `
                <tr>
                  <td><strong>${d.code}</strong> ${d.name}</td>
                  <td class="${d.verdict === "PASS" ? "accent-green" : "accent-red"}"><strong>${d.verdict === "PASS" ? "通過" : "見送り"}</strong></td>
                  <td>${d.p_meta_pct.toFixed(1)}%</td>
                  <td>${d.scale.toFixed(2)}x</td>
                  <td>${d.primary_w.toFixed(1)}%</td>
                  <td><strong>${d.meta_w.toFixed(1)}%</strong></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        ` : `<div class="card-meta">本日の日本株メタ判定対象なし</div>`;
      }
    }
  }
}

function renderExecutionLab() {
  const elab = DATA?.execution_lab;
  const tblEl = document.getElementById("execLabTable");
  const safeBox = document.getElementById("execSafetyBox");
  const safeBadge = document.getElementById("execSafetyBadge");
  const dtMeta = document.getElementById("execLabDateMeta");
  if (!tblEl) return;

  if (!elab || !elab.sleeves || Object.keys(elab.sleeves).length === 0) {
    if (dtMeta) dtMeta.textContent = "次回Actions待機";
    tblEl.innerHTML = `<div class="card-meta">次回 GitHub Actions 実行後から、6つの自動売買執行方式（終値基準 / 翌朝Open / ATR指値 / GP最適速度 / イベント回避 / 税金最適化）の同時A/B検証が開始されます</div>`;
    if (safeBox) safeBox.innerHTML = `<div class="var-row"><div class="var-title card-meta">データ待機中</div></div>`;
    return;
  }

  document.querySelectorAll("#execSleevePills .pill").forEach((p) => p.classList.toggle("active", p.dataset.esleeve === ACTIVE_EXEC_SLEEVE));
  const sl = elab.sleeves[ACTIVE_EXEC_SLEEVE] || Object.values(elab.sleeves)[0];
  if (dtMeta) dtMeta.textContent = `${sl.date || "--"} · ${sl.policies?.length || 0}方式並走`;

  const pols = sl.policies || [];
  const exChartEl = document.getElementById("execLabChart");
  if (exChartEl && pols.length) {
    const maxAbs = Math.max(0.5, ...pols.map((p) => Math.abs(Number(p.after_tax_ret_pct || 0))));
    exChartEl.innerHTML = pols.map((p) => {
      const r = Number(p.after_tax_ret_pct || 0);
      const w = Math.max(2, (Math.abs(r) / maxAbs) * 100);
      const col = r >= 0 ? "#34D399" : "#F87171";
      return `<div class="alloc-row">
        <div class="alloc-head"><span>${p.label}</span><strong style="color:${col};">${r >= 0 ? "+" : ""}${r.toFixed(2)}%</strong></div>
        <div class="alloc-track"><div class="alloc-fill" style="width:${w.toFixed(1)}%;background:${col};"></div></div>
      </div>`;
    }).join("");
  }
  tblEl.innerHTML = `
    <table class="mini-table">
      <thead>
        <tr><th>執行方式 (SRL実測)</th><th>税引後</th><th>基準差</th><th>約定有利</th><th>MO+1D/+5D</th><th>回転率</th><th>コスト+税</th></tr>
      </thead>
      <tbody>
        ${pols.map((p) => {
          const rCls = p.after_tax_ret_pct >= 0 ? "accent-green" : "accent-red";
          const dCls = p.diff_vs_base_pct > 0 ? "accent-green" : (p.diff_vs_base_pct < 0 ? "accent-red" : "");
          const rs = p.avg_rs_bps ?? 0;
          const rsCls = rs >= 0 ? "accent-green" : "accent-red";
          const mo1 = p.mo1d_bps !== null && p.mo1d_bps !== undefined ? `${p.mo1d_bps >= 0 ? "+" : ""}${p.mo1d_bps}` : "--";
          const mo5 = p.mo5d_bps !== null && p.mo5d_bps !== undefined ? `${p.mo5d_bps >= 0 ? "+" : ""}${p.mo5d_bps}` : "--";
          const costTax = (p.cost_jpy || 0) + (p.est_tax_jpy || 0);
          return `
            <tr>
              <td><strong>${p.label}</strong></td>
              <td class="${rCls}"><strong>${p.after_tax_ret_pct >= 0 ? "+" : ""}${p.after_tax_ret_pct.toFixed(2)}%</strong></td>
              <td class="${dCls}">${p.diff_vs_base_pct >= 0 ? "+" : ""}${p.diff_vs_base_pct.toFixed(2)}%</td>
              <td class="${rsCls}">${rs >= 0 ? "+" : ""}${rs.toFixed(1)}bp</td>
              <td class="mono">${mo1} / ${mo5}</td>
              <td>${p.turnover_pct.toFixed(0)}% (${p.trades_total}件)</td>
              <td>${fmtYen(costTax)}</td>
            </tr>
          `;
        }).join("")}
      </tbody>
    </table>
  `;

  // Safety Layer + TSE SRL Capacity Audit Card
  const sa = elab.safety_audit || {};
  const srlCap = elab.srl_capacity || [];
  const saCls = sa.status === "ALL_CLEAR" ? "accent-green" : (sa.status === "WARN_SANITIZED" ? "accent-amber" : "accent-red");
  if (safeBadge) {
    safeBadge.textContent = `${sa.status || "--"} (${sa.passed_tickers || 0}/${sa.checked_tickers || 0})`;
    safeBadge.className = `card-meta mono ${saCls}`;
  }
  if (safeBox) {
    const blkTxt = (sa.blocked || []).length
      ? sa.blocked.map((b) => `${b.ticker}:${b.reason}`).join(" / ")
      : "異常スパイク (±25%超・ゼロ価格) なし";
    const srlTxt = srlCap.length
      ? srlCap.map((x) => `${x.capital}: <strong>${x.oneway_srl_bps}bp</strong>`).join(" / ")
      : "次回Actions計測待ち";
    safeBox.innerHTML = `
      <div class="var-row">
        <div class="var-title">① 異常価格スパイク検知 ＆ 冪等性二重発注ガード</div>
        <div class="var-vals">
          <span class="${saCls}"><strong>${sa.blocked_count || 0}件ブロック</strong> / 補正 ${sa.sanitized_count || 0}件</span>
          <span class="card-meta">${blkTxt}</span>
        </div>
      </div>
      <div class="var-row">
        <div class="var-title">② 東証SRL (Sato &amp; Kanazawa 2025) 実ADVキャパシティ監査 (片道コスト)</div>
        <div class="var-vals"><span class="mono" style="font-size:11px;">${srlTxt}</span></div>
      </div>
      <div class="var-row">
        <div class="var-title">③ N4米国急騰 / H11下降トレンド 執行ゲート状態</div>
        <div class="var-vals">
          <span>QQQ前日比: <strong>${(sa.qqq_ret1d_pct || 0) >= 0 ? "+" : ""}${sa.qqq_ret1d_pct ?? 0}%</strong> (${sa.us_hot_night ? "⚠️N4高値回避ON" : "通常"})</span>
          <span class="card-meta">SPY60日: ${(sa.spy_mom60_pct || 0) >= 0 ? "+" : ""}${sa.spy_mom60_pct ?? 0}% (${sa.us_downtrend_60d ? "🛡️H11買増凍結ON" : "上昇"})</span>
        </div>
      </div>
    `;
  }
}

function renderAnalytics() {
  renderV3Analytics();
  renderExecutionLab();
  renderJpAndTdnet();
  renderResearchAudit();
  renderMarketAnalytics();
  const ch = DATA.charts;
  const usdjpy = LIVE_QUOTES.usdjpy || DATA.macro.usdjpy;
  const explainEl = document.getElementById("chart1Explain");

  if (ACTIVE_CHART1 === "usdjpy") {
    const v = ch.usdjpy_close;
    document.getElementById("chart1Title").textContent = "USD/JPY (90D)";
    document.getElementById("chart1Range").textContent = `${Math.min(...v).toFixed(2)} – ${Math.max(...v).toFixed(2)}`;
    renderAreaChart("chart1Svg", v, { stroke: "#F4F4F5", fmtAxis: (x) => x.toFixed(1) });
    document.getElementById("chart1Foot").textContent = `最新: ${usdjpy.toFixed(2)}円 · 米10年債 ${DATA.macro.tnx}% · 米3ヶ月 ${DATA.macro.irx}% · YC ${DATA.macro.yield_curve >= 0 ? "+" : ""}${DATA.macro.yield_curve}%`;
    explainEl.textContent = "💡 直近90営業日のドル円推移。下の「FX ML POSITION」と見比べて、トレンドにAIが順張りできているかを確認します。";
  } else if (ACTIVE_CHART1 === "btc") {
    const v = ch.btc_close;
    document.getElementById("chart1Title").textContent = "BTC 4H CHANNEL (90D)";
    document.getElementById("chart1Range").textContent = `$${Math.round(Math.min(...v)).toLocaleString()} – $${Math.round(Math.max(...v)).toLocaleString()}`;
    const refs = [];
    if (ch.btc_hh42) refs.push({ values: ch.btc_hh42, color: "#34D399" });
    if (ch.btc_ll21) refs.push({ values: ch.btc_ll21, color: "#F87171" });
    renderAreaChart("chart1Svg", v, { stroke: "#60A5FA", refs, fmtAxis: (x) => `${(x / 1000).toFixed(0)}k` });
    document.getElementById("chart1Foot").textContent = `緑破線: 7日高 ($${DATA.triggers.BTC.buy_7d.toLocaleString()}) · 赤破線: 3.5日安 ($${DATA.triggers.BTC.stop_3_5d.toLocaleString()})`;
    explainEl.textContent = "💡 BTC価格（青）と4時間足チャネル。緑破線（7日高値）を上抜けると強気買い、赤破線（3.5日安値）を割ると撤退警戒です。";
  } else {
    const v = ch.qqq_close;
    document.getElementById("chart1Title").textContent = "QQQ vs MA200 (120D)";
    document.getElementById("chart1Range").textContent = `$${Math.min(...v).toFixed(1)} – $${Math.max(...v).toFixed(1)}`;
    renderAreaChart("chart1Svg", v, { stroke: "#60A5FA", refValues: ch.qqq_ma200, fmtAxis: (x) => x.toFixed(0) });
    document.getElementById("chart1Foot").textContent = `QQQ $${DATA.macro.qqq_price} vs MA200 $${DATA.macro.qqq_ma200} (${DATA.macro.us3x_on ? "3倍ETF ON" : "現金避難"})`;
    explainEl.textContent = "💡 米国3倍ETF（Boost V1）のON/OFFスイッチ。青線（QQQ）が赤破線（200日移動平均）より上なら攻めON、下なら全額現金/SHYへ避難します。";
  }

  // Chart 2: FX ML Position
  const posV = ch.usdjpy_pos;
  document.getElementById("chart2Range").textContent = `${Math.min(...posV).toFixed(2)} – ${Math.max(...posV).toFixed(2)}`;
  renderAreaChart("chart2Svg", posV, { stroke: "#34D399", fmtAxis: (x) => x.toFixed(2) });
  document.getElementById("chart2Foot").textContent = `ML勝率 ${DATA.macro.jpy_p_mh}% · Z=${DATA.macro.jpy_z >= 0 ? "+" : ""}${DATA.macro.jpy_z} · テールブレーキ ${DATA.macro.jpy_tail_brake}x · 乗数 ${DATA.macro.jpy_mult}x`;

  // Recent 5D FX Signal Table
  const rec5 = DATA.fx_recent_5d || [];
  const tblEl = document.getElementById("fxRecent5dTable");
  if (rec5.length > 0) {
    tblEl.innerHTML = `
      <table class="mini-table">
        <thead><tr><th>日付</th><th>USD/JPY</th><th>Base</th><th>勝率</th><th>Z</th><th>Brake</th><th>最終Pos</th></tr></thead>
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
    tblEl.innerHTML = `<div class="card-meta">GitHub Actions 実行後に直近5営業日の推移テーブルが表示されます</div>`;
  }

  // FX Detail Breakdown + TreeSHAP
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
  const renderRows = (arr, cls) => arr.length
    ? arr.map((f) => `<div class="shap-row"><span>${f.name} <span class="card-meta mono">(${f.value})</span></span><span class="mono ${cls}">${f.impact >= 0 ? "+" : ""}${f.impact.toFixed(3)}</span></div>`).join("")
    : `<div class="shap-row"><span class="card-meta">該当要因なし</span></div>`;
  document.getElementById("shapContainer").innerHTML = `
    <div class="shap-group-title accent-green">▲ 強気・維持押し上げ TOP3</div>
    ${renderRows(sh.bull, "accent-green")}
    <div class="shap-group-title accent-red">▼ 警戒・縮小ブレーキ TOP3</div>
    ${renderRows(sh.bear, "accent-red")}
  `;

  // Price Triggers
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

  // Data Freshness & Model Health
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
    ${mm.policy_rate_source ? `<div class="mono" style="font-size:11px; color:var(--green);">政策金利 (${mm.policy_rate_source}): 日銀 ${mm.jp_policy_rate}% / ECB ${mm.eu_policy_rate}%</div>` : ""}
    <div class="mono" style="font-size:11px; color:var(--text);">配分ウェイト: ${rwStr}</div>
    <div class="fresh-grid">
      ${keysShow.map((k) => `<div class="fresh-chip"><span>${k}</span>${ld[k] || "--"}</div>`).join("")}
    </div>
  `;
}

// ==================== Tab 4: Settings & Logs ====================
function renderSettingsAndLogs() {
  document.getElementById("inpCapitalV2").value = STATE.capital_jpy;
  document.getElementById("inpCapitalBoost").value = STATE.boost_capital_jpy;
  document.getElementById("inpGoalBoost").value = STATE.boost_goal_jpy || 500000;
  document.getElementById("inpThreshold").value = Math.round((STATE.rebalance_threshold || 0.05) * 100);
  document.getElementById("inpTotalSavings").value = STATE.total_savings_jpy ?? 60000;
  document.getElementById("inpLockedReserve").value = STATE.locked_reserve_jpy ?? 150000;
  document.getElementById("inpMonthlyDeposit").value = STATE.monthly_deposit_jpy ?? 25000;
  document.getElementById("inpAnnualParttime").value = STATE.annual_parttime_jpy ?? 300000;
  document.getElementById("chkAlertOnly").checked = Boolean(STATE.alert_only_notify);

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

// ==================== GitHub Cloud Sync ====================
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
    holdings: { ...makeZeroMap(), ...(decoded.holdings || {}) },
    avg_cost: { ...makeZeroMap(), ...(decoded.avg_cost || {}) },
    trades: Array.isArray(decoded.trades) ? decoded.trades : STATE.trades,
    equity_history: Array.isArray(decoded.equity_history) ? decoded.equity_history : STATE.equity_history,
    demo_holdings: { ...makeZeroMap(), ...(decoded.demo_holdings || {}) },
    demo_avg_cost: { ...makeZeroMap(), ...(decoded.demo_avg_cost || {}) },
    demo_trades: Array.isArray(decoded.demo_trades) ? decoded.demo_trades : STATE.demo_trades,
    demo_equity_history: Array.isArray(decoded.demo_equity_history) ? decoded.demo_equity_history : STATE.demo_equity_history,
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
  // Account Mode Toggle (DEMO <-> LIVE)
  document.getElementById("btnToggleAccountMode").addEventListener("click", () => {
    STATE.account_mode = isDemoMode() ? "LIVE" : "DEMO";
    saveLocalState();
    resetTradeForm();
    renderAll();
  });

  // Live Refresh Button
  document.getElementById("btnRefreshLive").addEventListener("click", () => fetchLiveMarketQuotes(true));

  // Bottom Nav Tabs (4 Tabs)
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${target}`));
    });
  });

  // Sub-tabs inside 保有 Tab
  document.getElementById("holdingsSubPills").addEventListener("click", (e) => {
    if (!e.target.matches(".pill")) return;
    ACTIVE_HOLD_SUB = e.target.dataset.hsub;
    document.querySelectorAll("#holdingsSubPills .pill").forEach((p) => p.classList.toggle("active", p === e.target));
    document.querySelectorAll(".sub-panel").forEach((sp) => sp.classList.toggle("active", sp.id === `hsub-${ACTIVE_HOLD_SUB}`));
  });

  // Strategy Generation Switcher (✨ 新モデル vs 📦 旧モデル)
  const stratGenEl = document.getElementById("stratGenPills");
  if (stratGenEl) {
    stratGenEl.addEventListener("click", (e) => {
      if (!e.target.matches(".pill")) return;
      ACTIVE_STRAT_GEN = e.target.dataset.sgen;
      syncStrategyDropdown();
      saveLocalState();
      renderAll();
    });
  }

  // Bot Generation Switcher (✨ 新モデル / 📦 旧モデル / すべて)
  const botGenEl = document.getElementById("botGenPills");
  if (botGenEl) {
    botGenEl.addEventListener("click", (e) => {
      if (!e.target.matches(".pill")) return;
      ACTIVE_BOT_GEN = e.target.dataset.bgen;
      renderAutoPaperBot();
    });
  }

  // Bot Comparison Basis Switcher (📅 共通期間 / 1週間 / 1ヶ月 / 3ヶ月 / 🔍 期間指定 / 📊 通算)
  const botMetricEl = document.getElementById("botMetricPills");
  if (botMetricEl) {
    botMetricEl.addEventListener("click", (e) => {
      if (!e.target.matches(".pill")) return;
      ACTIVE_BOT_METRIC = e.target.dataset.bmetric;
      renderAutoPaperBot();
    });
  }

  const inpBotFrom = document.getElementById("inpBotFrom");
  const inpBotTo = document.getElementById("inpBotTo");
  const btnBotReset = document.getElementById("btnBotRangeReset");
  if (inpBotFrom) {
    inpBotFrom.addEventListener("change", () => {
      BOT_RANGE_FROM = inpBotFrom.value;
      ACTIVE_BOT_METRIC = "CUSTOM";
      renderAutoPaperBot();
    });
  }
  if (inpBotTo) {
    inpBotTo.addEventListener("change", () => {
      BOT_RANGE_TO = inpBotTo.value;
      ACTIVE_BOT_METRIC = "CUSTOM";
      renderAutoPaperBot();
    });
  }
  if (btnBotReset) {
    btnBotReset.addEventListener("click", () => {
      BOT_RANGE_FROM = "";
      BOT_RANGE_TO = "";
      ACTIVE_BOT_METRIC = "COMMON";
      renderAutoPaperBot();
    });
  }

  // Research Audit Generation Switcher
  const resGenEl = document.getElementById("resGenPills");
  if (resGenEl) {
    resGenEl.addEventListener("click", (e) => {
      if (!e.target.matches(".pill")) return;
      ACTIVE_RES_GEN = e.target.dataset.rgen;
      renderResearchAudit();
    });
  }

  // Paper Bot Selector Pills & Leaderboard Row Click
  document.getElementById("paperBotPills").addEventListener("click", (e) => {
    if (!e.target.matches(".pill")) return;
    ACTIVE_PAPER_BOT = e.target.dataset.bot;
    renderAutoPaperBot();
  });

  document.getElementById("botLeaderboardTable").addEventListener("click", (e) => {
    const tr = e.target.closest("[data-pick-bot]");
    if (!tr) return;
    ACTIVE_PAPER_BOT = tr.dataset.pickBot;
    renderAutoPaperBot();
  });

  // Strategy Selector
  document.getElementById("strategySelect").addEventListener("change", (e) => {
    STATE.active_strategy = e.target.value;
    saveLocalState();
    renderAll();
  });

  // Record Today's Equity Snapshot
  document.getElementById("btnRecordEquity").addEventListener("click", async () => {
    const cap = getActiveCapital();
    const trStats = analyzeTradesAndPositions(getActiveTrades());
    const holdings = getActiveHoldings();
    const avgCost = getActiveAvgCost();
    let unr = 0;
    ALL_ASSETS.forEach((a) => { unr += calcUnrealizedPnlJpy(a, holdings[a], avgCost[a]).pnlJpy; });
    recordEquitySnapshot(cap, trStats.realizedTotalAll, unr);
    saveLocalState();
    renderAll();
    try { await pushHoldingsToGitHub(); } catch (_) {}
  });

  // Action Filter Pills
  document.getElementById("actionFilterPills").addEventListener("click", (e) => {
    if (!e.target.matches(".pill")) return;
    ACTIVE_FILTER = e.target.dataset.filter;
    document.querySelectorAll("#actionFilterPills .pill").forEach((p) => p.classList.toggle("active", p === e.target));
    renderAll();
  });

  // Quick Execution Modal
  document.getElementById("actionList").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-exec-asset]");
    if (!btn) return;
    const asset = btn.dataset.execAsset;
    const diffQty = Number(btn.dataset.execDiff);
    const side = diffQty >= 0 ? "BUY" : "SELL";
    const pLive = getLivePrice(asset);
    PENDING_EXEC = { asset, side };
    document.getElementById("execModalTitle").textContent = `${asset} ${side === "BUY" ? "買い" : "売り/決済"} 約定記録 (${isDemoMode() ? "DEMO" : "LIVE"})`;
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
    getActiveTrades().push({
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
    const cap = getActiveCapital();
    const trStats = analyzeTradesAndPositions(getActiveTrades());
    let unr = 0;
    ALL_ASSETS.forEach((a) => { unr += calcUnrealizedPnlJpy(a, getActiveHoldings()[a], getActiveAvgCost()[a]).pnlJpy; });
    recordEquitySnapshot(cap, trStats.realizedTotalAll, unr);
    saveLocalState();
    closeModal();
    renderAll();
    try { await pushHoldingsToGitHub(); } catch (_) {}
  });

  // Holdings Direct Inputs (Both Active & Zero Collapsible Lists)
  document.getElementById("hsub-positions").addEventListener("change", (e) => {
    if (e.target.matches("[data-hold-input]")) {
      getActiveHoldings()[e.target.dataset.holdInput] = Number(e.target.value || 0);
      saveLocalState();
      renderAll();
    } else if (e.target.matches("[data-cost-input]")) {
      getActiveAvgCost()[e.target.dataset.costInput] = Number(e.target.value || 0);
      saveLocalState();
      renderAll();
    }
  });

  document.getElementById("btnApplyTarget").addEventListener("click", () => {
    const st = getActiveStrat();
    const cap = getActiveCapital();
    const h = getActiveHoldings();
    const c = getActiveAvgCost();
    ALL_ASSETS.forEach((a) => {
      if (a in st.alloc && DATA.prices[a]) {
        const pLive = getLivePrice(a);
        const q = (Number(st.alloc[a]) * cap) / Math.max(pLive.jpy_unit, 1e-6);
        const dec = pLive.unit === "万通貨" ? 2 : (pLive.unit === "株" ? 1 : (a === "BTC" ? 4 : 3));
        h[a] = Number(q.toFixed(dec));
        if (!c[a]) c[a] = Number(pLive.quote.toFixed(a === "EUR/USD" ? 4 : 2));
      } else {
        h[a] = 0;
      }
    });
    saveLocalState();
    renderAll();
    showToast("saveToast", "推奨数量を全反映しました（「保存」でGitHubへ同期できます）");
  });

  document.getElementById("btnSaveHoldings").addEventListener("click", async () => {
    const h = getActiveHoldings();
    const c = getActiveAvgCost();
    document.querySelectorAll("[data-hold-input]").forEach((inp) => { h[inp.dataset.holdInput] = Number(inp.value || 0); });
    document.querySelectorAll("[data-cost-input]").forEach((inp) => { c[inp.dataset.costInput] = Number(inp.value || 0); });
    saveLocalState();
    renderAll();
    try {
      const r = await pushHoldingsToGitHub();
      showToast("saveToast", r.msg);
    } catch (err) {
      showToast("saveToast", `スマホ保存済 / GitHub同期エラー: ${err.message}`);
    }
  });

  // Trade History Form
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

    const trades = getActiveTrades();
    if (id) {
      const idx = trades.findIndex((t) => t.id === id);
      if (idx >= 0) trades[idx] = { id, date, asset, side, qty, price, fee_jpy, note };
    } else {
      trades.push({ id: `tr_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`, date, asset, side, qty, price, fee_jpy, note });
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
      const tr = getActiveTrades().find((t) => t.id === editBtn.dataset.editTrade);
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
      setActiveTrades(getActiveTrades().filter((t) => t.id !== delBtn.dataset.delTrade));
      recalcHoldingsFromTrades();
      saveLocalState();
      renderAll();
      try { await pushHoldingsToGitHub(); } catch (_) {}
      showToast("tradeToast", "取引を削除し、保有数を再計算しました");
    }
  });

  // Execution Lab Sleeve Switcher
  const execSleeveEl = document.getElementById("execSleevePills");
  if (execSleeveEl) {
    execSleeveEl.addEventListener("click", (e) => {
      if (!e.target.matches(".pill")) return;
      ACTIVE_EXEC_SLEEVE = e.target.dataset.esleeve;
      renderExecutionLab();
    });
  }

  // Analytics Sub-tabs & Period Pills
  document.getElementById("analyticsSubPills").addEventListener("click", (e) => {
    if (!e.target.matches(".pill")) return;
    const sub = e.target.dataset.asub;
    document.querySelectorAll("#analyticsSubPills .pill").forEach((p) => p.classList.toggle("active", p === e.target));
    document.querySelectorAll(".asub-panel").forEach((sp) => sp.classList.toggle("active", sp.id === `asub-${sub}`));
  });

  const btnExportResearch = document.getElementById("btnExportResearchJson");
  if (btnExportResearch) {
    btnExportResearch.addEventListener("click", () => {
      if (!DATA) return;
      const exportObj = {
        exported_at: new Date().toISOString(),
        market_date: DATA.market_date || "",
        research_audit: DATA.research_audit || {},
        meta_labeling: DATA.meta_labeling || {},
        execution_lab: DATA.execution_lab || {},
        paper_bots: DATA.paper_bots || {},
        v3_macro: DATA.v3_macro || {},
        jp_short_term: DATA.jp_short_term || {},
      };
      const blob = new Blob([JSON.stringify(exportObj, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `crossandra_research_audit_${DATA.market_date || "latest"}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    });
  }

  const btnJumpW1 = document.getElementById("btnJumpW1");
  if (btnJumpW1) {
    btnJumpW1.addEventListener("click", () => {
      const holdNav = document.querySelector('.bottom-nav .nav-item[data-tab="holdings"]');
      if (holdNav) holdNav.click();
      const autoPill = document.querySelector('#holdingsSubPills .pill[data-hsub="autobot"]');
      if (autoPill) autoPill.click();
      setTimeout(() => {
        document.getElementById("w1HoldingsTabCard")?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 60);
    });
  }

  const btnCopyPulse = document.getElementById("btnCopyPulse");
  if (btnCopyPulse) {
    btnCopyPulse.addEventListener("click", async () => {
      if (!DATA) return;
      const sm = DATA.stockml_v3 || {};
      const r04 = sm.r04_state || {};
      const pi = sm.proprietary_indicators || {};
      const d4 = sm.d4_fx_hedge_state || {};
      const a4 = sm.a4_mot_governor || {};
      const fx35 = (DATA.v3 || {}).fx_v35a || {};
      const dh = (DATA.research_audit || {}).daily_health || {};
      const w1Txt = (document.getElementById("pulseW1Box")?.textContent || "").replace(/\s+/g, " ").trim();
      const topRow = document.querySelector("#botLeaderboardTable tbody tr");
      const topTxt = topRow ? Array.from(topRow.querySelectorAll("td")).map((td) => td.textContent.replace(/\s+/g, " ").trim()).join(" | ") : "--";
      const summary = [
        `【Crossandra 本日の判定】${DATA.market_date || "--"} (${DATA.generated_at_jst || "--"})`,
        `・本丸 V3.7: R-04=${r04.w_r04_us != null ? (Number(r04.w_r04_us) * 100).toFixed(0) + "%" : "--"} / GCI=${pi.GCI_crisis_0_100 ?? "--"}(${pi.GCI_regime || "--"}) / N5c=${sm.overnight_flow_20d_pct ?? "--"}% / D4=${d4.active ? "発動" : "待機"} / A4=${a4.active ? a4.mult + "x" : "1.0x"}`,
        `・新FX V3.5-A: USDJPY=${Number(fx35.usdjpy_net_pos || 0).toFixed(2)}x / CreditZ=${fx35.credit_z ?? "--"} / Q10=${fx35.tail_brake ?? "--"}`,
        `・W1 1h: ${w1Txt}`,
        `・Leaderboard首位: ${topTxt}`,
        `・日次監査: ${dh.status || "--"} (US欠損:${dh.missing_us_count ?? 0}, JP欠損:${dh.missing_jp_count ?? 0})`,
      ].join("\n");
      try {
        await navigator.clipboard.writeText(summary);
        const orig = btnCopyPulse.textContent;
        btnCopyPulse.textContent = "✅ コピー済";
        setTimeout(() => { btnCopyPulse.textContent = orig; }, 2000);
      } catch (_) {}
    });
  }

  const inpLbSearch = document.getElementById("inpLbSearch");
  if (inpLbSearch) {
    inpLbSearch.addEventListener("input", () => {
      if (!DATA) return;
      renderAutoPaperBot();
    });
  }

  const btnExportLbCsv = document.getElementById("btnExportLbCsv");
  if (btnExportLbCsv) {
    btnExportLbCsv.addEventListener("click", () => {
      const tbl = document.querySelector("#botLeaderboardTable table");
      if (!tbl) return;
      const csvRows = Array.from(tbl.querySelectorAll("tr")).map((tr) =>
        Array.from(tr.querySelectorAll("th,td"))
          .map((cell) => `"${String(cell.textContent || "").replace(/\s+/g, " ").trim().replace(/"/g, '""')}"`)
          .join(",")
      );
      if (!csvRows.length) return;
      const blob = new Blob(["\uFEFF" + csvRows.join("\r\n")], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `crossandra_leaderboard_${ACTIVE_BOT_GEN}_${ACTIVE_BOT_METRIC}_${(DATA && DATA.market_date) || "latest"}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    });
  }

  document.getElementById("perfPeriodPills").addEventListener("click", (e) => {
    if (!e.target.matches(".pill")) return;
    ACTIVE_PERF_PERIOD = e.target.dataset.period;
    document.querySelectorAll("#perfPeriodPills .pill").forEach((p) => p.classList.toggle("active", p === e.target));
    renderMarketAnalytics();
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

  // Settings: Apply Surplus to Boost Capital
  document.getElementById("btnApplySurplusCap").addEventListener("click", () => {
    const sav = Number(document.getElementById("inpTotalSavings").value || 0);
    const lock = Number(document.getElementById("inpLockedReserve").value || 0);
    const surplus = Math.max(0, sav - lock);
    document.getElementById("inpCapitalBoost").value = surplus;
    showToast("settingsToast", `余剰資金 ${fmtYen(surplus)} を Boost 運用資金欄へセットしました（「設定を保存」で確定）`);
  });

  // Settings Save & GitHub
  document.getElementById("btnSaveSettings").addEventListener("click", async () => {
    STATE.capital_jpy = Number(document.getElementById("inpCapitalV2").value || 3000000);
    STATE.boost_capital_jpy = Number(document.getElementById("inpCapitalBoost").value || 100000);
    STATE.boost_goal_jpy = Number(document.getElementById("inpGoalBoost").value || 500000);
    STATE.rebalance_threshold = Math.max(0.01, Number(document.getElementById("inpThreshold").value || 5) / 100);
    STATE.total_savings_jpy = Number(document.getElementById("inpTotalSavings").value || 0);
    STATE.locked_reserve_jpy = Number(document.getElementById("inpLockedReserve").value || 0);
    STATE.monthly_deposit_jpy = Number(document.getElementById("inpMonthlyDeposit").value || 0);
    STATE.annual_parttime_jpy = Number(document.getElementById("inpAnnualParttime").value || 0);
    STATE.alert_only_notify = document.getElementById("chkAlertOnly").checked;
    saveLocalState();
    renderAll();
    try {
      const r = await pushHoldingsToGitHub();
      showToast("settingsToast", r.msg);
    } catch (_) {
      showToast("settingsToast", "設定をスマホへ保存しました");
    }
  });

  // Reset DEMO account only (never touches LIVE or automated 8 bots)
  const btnResetDemo = document.getElementById("btnResetDemo");
  if (btnResetDemo) {
    btnResetDemo.addEventListener("click", async () => {
      if (!confirm("🧪 DEMO帳簿の保有数・取引履歴・資産推移をすべてゼロに初期化しますか？\n（※LIVE本番帳簿と🤖自動売買ボット8体のデータには影響しません）")) return;
      STATE.demo_holdings = makeZeroMap();
      STATE.demo_avg_cost = makeZeroMap();
      STATE.demo_trades = [];
      STATE.demo_equity_history = [];
      saveLocalState();
      renderAll();
      try { await pushHoldingsToGitHub(); } catch (_) {}
      showToast("demoResetToast", "🧪 DEMO帳簿をリセットしました（保有・履歴・資産推移を初期化）");
    });
  }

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

  const btnWide = document.getElementById("btnToggleWideMode");
  if (btnWide) {
    const applyWidePref = (slim) => {
      document.body.classList.toggle("force-slim", slim);
      btnWide.textContent = slim ? "🖥️ ワイド" : "📱 スリム";
    };
    applyWidePref(localStorage.getItem("crossandra_pc_slim") === "1");
    btnWide.addEventListener("click", () => {
      const nextSlim = !document.body.classList.contains("force-slim");
      localStorage.setItem("crossandra_pc_slim", nextSlim ? "1" : "0");
      applyWidePref(nextSlim);
      requestAnimationFrame(() => renderAll());
    });
  }
}

async function boot() {
  const res = await fetch(`./data/latest.json?t=${Date.now()}`);
  DATA = await res.json();
  STATE = loadLocalState(DATA.default_user_config);
  wireEvents();
  resetTradeForm();
  renderAll();
  fetchLiveMarketQuotes(false);
  setInterval(() => fetchLiveMarketQuotes(false), 15000);
}

boot().catch((err) => {
  document.getElementById("actionList").innerHTML = `<div class="act-card urgent-close">データ読込エラー: ${err.message}</div>`;
});


// ==================== W1 1時間足 自動売買モニタ (Phase LXII: 概要 & 保有タブ共通) ====================
function renderUsdJpyDetailChart() {
  const svgEl = document.getElementById("usdjpyDetailSvg");
  const kpiEl = document.getElementById("usdjpyKpiStrip");
  const metaEl = document.getElementById("usdjpyDetailMeta");
  if (!svgEl || !DATA || !DATA.charts) return;
  const dates = DATA.charts.fx_dates || [];
  const closes = (DATA.charts.usdjpy_close || []).map(Number);
  if (dates.length < 5 || closes.length < 5) {
    svgEl.innerHTML = `<div class="card-meta" style="padding:10px;">USD/JPYデータ待機中</div>`;
    return;
  }
  const n = closes.length;
  const ma = (win) => closes.map((_, i) => {
    if (i < win - 1) return null;
    let s = 0;
    for (let k = i - win + 1; k <= i; k++) s += closes[k];
    return s / win;
  });
  const ma20 = ma(20);
  const ma60 = ma(60);
  const lastPx = closes[n - 1];
  const lastMa20 = ma20[n - 1];
  const slice20 = closes.slice(Math.max(0, n - 20));
  const hi20 = Math.max(...slice20), lo20 = Math.min(...slice20);
  const base60 = closes[Math.max(0, n - 60)];
  const chg60 = ((lastPx / Math.max(base60, 1e-6)) - 1) * 100;
  const dev20 = lastMa20 ? ((lastPx / lastMa20) - 1) * 100 : 0;
  if (metaEl) metaEl.textContent = `${dates[0]} 〜 ${dates[n - 1]} (${n}営業日)`;
  if (kpiEl) {
    kpiEl.innerHTML = `
      <div class="kpi-item"><div class="kpi-sub">現在値</div><div class="kpi-val mono">¥${lastPx.toFixed(2)}</div></div>
      <div class="kpi-item"><div class="kpi-sub">20日高安</div><div class="kpi-val mono" style="font-size:12px;">${hi20.toFixed(2)} / ${lo20.toFixed(2)}</div></div>
      <div class="kpi-item"><div class="kpi-sub">60日騰落</div><div class="kpi-val mono ${chg60 >= 0 ? "accent-green" : "accent-red"}">${chg60 >= 0 ? "+" : ""}${chg60.toFixed(2)}%</div></div>
      <div class="kpi-item"><div class="kpi-sub">MA20乖離</div><div class="kpi-val mono ${dev20 >= 0 ? "accent-green" : "accent-red"}">${dev20 >= 0 ? "+" : ""}${dev20.toFixed(2)}%</div></div>
    `;
  }
  const allVals = closes.concat(ma20.filter((v) => v !== null), ma60.filter((v) => v !== null));
  let yMin = Math.min(...allVals), yMax = Math.max(...allVals);
  const pad = Math.max((yMax - yMin) * 0.1, 0.3);
  yMin -= pad; yMax += pad;
  const W = 640, H = 200, PL = 12, PR = 54, PT = 14, PB = 22;
  const xPos = (i) => PL + (n <= 1 ? 0 : (i / (n - 1)) * (W - PL - PR));
  const yPos = (v) => PT + ((yMax - v) / Math.max(yMax - yMin, 1e-6)) * (H - PT - PB);
  const makePath = (arr) => {
    let d = "", open = false;
    for (let i = 0; i < arr.length; i++) {
      if (arr[i] === null || arr[i] === undefined) { open = false; continue; }
      d += `${open ? "L" : "M"}${xPos(i).toFixed(1)},${yPos(arr[i]).toFixed(1)} `;
      open = true;
    }
    return d;
  };
  const closePath = makePath(closes);
  const areaPath = `${closePath} L${xPos(n - 1).toFixed(1)},${H - PB} L${xPos(0).toFixed(1)},${H - PB} Z`;

  // Overlay W1 USD/JPY trade markers if cached
  const dateIdx = new Map(dates.map((dt, i) => [dt, i]));
  const w1Tr = (window.__W1_TRADES_CACHE || []).filter((tr) => String(tr.inst || "").includes("USD") && String(tr.inst || "").includes("JPY"));
  const markers = w1Tr.map((tr) => {
    const dtStr = String(tr.t || "").slice(0, 10);
    const idx = dateIdx.has(dtStr) ? dateIdx.get(dtStr) : n - 1;
    const px = Number(tr.px || closes[idx]);
    const y = yPos(Math.max(yMin, Math.min(yMax, px)));
    const x = xPos(idx);
    const fr = Number(tr.from || 0), to = Number(tr.to || 0), dl = Number(tr.delta || 0);
    let shape = "";
    const tip = `W1 ${dtStr} ${tr.inst} ¥${fr.toLocaleString()}→¥${to.toLocaleString()} (${dl >= 0 ? "+" : ""}¥${dl.toLocaleString()}) @${px.toFixed(2)}`;
    if (to === 0 && fr !== 0) shape = `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="#F4F4F5" stroke="#09090B" stroke-width="1.2"><title>${tip}</title></circle>`;
    else if (dl >= 0) shape = `<polygon points="${x.toFixed(1)},${(y - 6).toFixed(1)} ${(x - 5).toFixed(1)},${(y + 4).toFixed(1)} ${(x + 5).toFixed(1)},${(y + 4).toFixed(1)}" fill="#34D399" stroke="#09090B" stroke-width="1"><title>${tip}</title></polygon>`;
    else shape = `<polygon points="${x.toFixed(1)},${(y + 6).toFixed(1)} ${(x - 5).toFixed(1)},${(y - 4).toFixed(1)} ${(x + 5).toFixed(1)},${(y - 4).toFixed(1)}" fill="#F87171" stroke="#09090B" stroke-width="1"><title>${tip}</title></polygon>`;
    return shape;
  }).join("");

  svgEl.innerHTML = `
    <div class="mono" style="font-size:10.5px;margin-bottom:4px;display:flex;flex-wrap:wrap;gap:6px 12px;opacity:0.9;">
      <span><span style="color:#F4F4F5;">━</span> USD/JPY</span>
      <span><span style="color:#F59E0B;">━</span> MA20 (${lastMa20 ? lastMa20.toFixed(2) : "--"})</span>
      <span><span style="color:#C084FC;">┈</span> MA60 (${ma60[n - 1] ? ma60[n - 1].toFixed(2) : "--"})</span>
      <span>▲W1買/L ▼W1売/S ●決済 (${w1Tr.length}件)</span>
    </div>
    <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;background:rgba(255,255,255,0.02);border:1px solid #1E1E24;border-radius:10px;">
      <path d="${areaPath}" fill="rgba(52,211,153,0.08)" />
      <path d="${makePath(ma60)}" fill="none" stroke="#C084FC" stroke-width="1.5" stroke-dasharray="4,3" />
      <path d="${makePath(ma20)}" fill="none" stroke="#F59E0B" stroke-width="1.6" />
      <path d="${closePath}" fill="none" stroke="#F4F4F5" stroke-width="2" stroke-linejoin="round" />
      ${markers}
      <line x1="${PL}" y1="${yPos(lastPx).toFixed(1)}" x2="${W - PR}" y2="${yPos(lastPx).toFixed(1)}" stroke="rgba(255,255,255,0.16)" stroke-dasharray="2,3" />
      <text x="${W - PR + 4}" y="${(yPos(lastPx) + 3.5).toFixed(1)}" fill="#34D399" font-size="10" font-family="monospace" font-weight="700">${lastPx.toFixed(2)}</text>
      <text x="${W - PR + 4}" y="${PT + 8}" fill="#8B8B94" font-size="9.5" font-family="monospace">${yMax.toFixed(1)}</text>
      <text x="${W - PR + 4}" y="${H - PB}" fill="#8B8B94" font-size="9.5" font-family="monospace">${yMin.toFixed(1)}</text>
      <text x="${PL}" y="${H - 5}" fill="#71717A" font-size="9.5" font-family="monospace">${dates[0]}</text>
      <text x="${W - PR}" y="${H - 5}" text-anchor="end" fill="#71717A" font-size="9.5" font-family="monospace">${dates[n - 1]}</text>
    </svg>
  `;
}

function renderBotScatterChart() {
  const svgEl = document.getElementById("botScatterSvg");
  const metaEl = document.getElementById("botScatterMeta");
  if (!svgEl || !DATA || !DATA.paper_bots) return;
  const entries = Object.entries(DATA.paper_bots);
  if (!entries.length) return;
  const pts = entries.map(([k, x]) => ({
    k,
    label: x.label || k,
    isNew: (x.generation || (isNewGenKey(k) ? "NEW" : "LEGACY")) === "NEW",
    dd: Math.abs(Number(x.dd_pct || 0)),
    ret: Number(x.ret_pct || 0),
  }));
  const spyRet = Number(entries[0][1].bench_ret_pct || 0);
  const maxDd = Math.max(2, ...pts.map((p) => p.dd)) * 1.15;
  const rets = pts.map((p) => p.ret).concat([spyRet, 0]);
  let minR = Math.min(...rets), maxR = Math.max(...rets);
  const padR = Math.max((maxR - minR) * 0.16, 0.5);
  minR -= padR; maxR += padR;
  const W = 640, H = 220, PL = 46, PR = 20, PT = 18, PB = 28;
  const xPos = (dd) => PL + (dd / maxDd) * (W - PL - PR);
  const yPos = (r) => PT + ((maxR - r) / Math.max(maxR - minR, 1e-6)) * (H - PT - PB);
  if (metaEl) metaEl.textContent = `${pts.length}モデル (左上ほど高効率)`;
  const sortedTop = pts.slice().sort((a, b) => b.ret - a.ret).slice(0, 3).map((p) => p.k);
  const placedLblY = [];
  const dots = pts.map((p) => {
    const col = p.isNew ? "#34D399" : "#60A5FA";
    const x = xPos(p.dd), y = yPos(p.ret);
    let lbl = "";
    if (sortedTop.includes(p.k)) {
      let ly = y + 3;
      while (placedLblY.some((py) => Math.abs(py - ly) < 12)) ly += 12;
      placedLblY.push(ly);
      lbl = `<text x="${Math.min(x + 7, W - PR - 68).toFixed(1)}" y="${Math.min(ly, H - PB - 2).toFixed(1)}" fill="${col}" font-size="9.5" font-family="sans-serif">${p.label.slice(0, 10)}</text>`;
    }
    return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${p.isNew ? 5.5 : 4.2}" fill="${col}" fill-opacity="0.88" stroke="#09090B" stroke-width="1"><title>${p.label}: リターン ${p.ret >= 0 ? "+" : ""}${p.ret.toFixed(2)}% / DD -${p.dd.toFixed(2)}%</title></circle>${lbl}`;
  }).join("");
  const yZero = yPos(0), ySpy = yPos(spyRet);
  svgEl.innerHTML = `
    <div class="mono" style="font-size:10.5px;margin-bottom:4px;display:flex;gap:12px;">
      <span><span style="color:#34D399;">●</span> 新モデル</span>
      <span><span style="color:#60A5FA;">●</span> 旧モデル</span>
      <span><span style="color:#F59E0B;">┈</span> 円建SPY (${spyRet >= 0 ? "+" : ""}${spyRet.toFixed(2)}%)</span>
    </div>
    <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;background:rgba(255,255,255,0.02);border:1px solid #1E1E24;border-radius:10px;">
      <line x1="${PL}" y1="${yZero.toFixed(1)}" x2="${W - PR}" y2="${yZero.toFixed(1)}" stroke="#3F3F46" stroke-dasharray="3,3" />
      <line x1="${PL}" y1="${ySpy.toFixed(1)}" x2="${W - PR}" y2="${ySpy.toFixed(1)}" stroke="#F59E0B" stroke-dasharray="4,3" stroke-width="1.2" />
      ${dots}
      <text x="${PL - 6}" y="${PT + 8}" text-anchor="end" fill="#8B8B94" font-size="9.5" font-family="monospace">${maxR >= 0 ? "+" : ""}${maxR.toFixed(1)}%</text>
      <text x="${PL - 6}" y="${H - PB}" text-anchor="end" fill="#8B8B94" font-size="9.5" font-family="monospace">${minR >= 0 ? "+" : ""}${minR.toFixed(1)}%</text>
      <text x="${PL}" y="${H - 8}" fill="#71717A" font-size="9.5" font-family="monospace">DD 0% (安全)</text>
      <text x="${W - PR}" y="${H - 8}" text-anchor="end" fill="#71717A" font-size="9.5" font-family="monospace">DD -${maxDd.toFixed(1)}% (高リスク)</text>
    </svg>
  `;
}

function renderNisaAllocChart() {
  const el = document.getElementById("nisaAllocChart");
  if (!el || !DATA) return;
  const n4 = (DATA.stockml_v3 || {}).nisa_v35_n4_weights || {};
  const entries = Object.entries(n4).map(([k, v]) => [k, Number(v || 0) * 100]).filter(([, v]) => v > 0.01).sort((a, b) => b[1] - a[1]);
  if (!entries.length) {
    el.innerHTML = `<div class="card-meta">次回Actions実行後に新NISA N4配分バーが表示されます</div>`;
    return;
  }
  const colors = ["#34D399", "#38BDF8", "#F59E0B", "#C084FC", "#FB7185", "#94A3B8"];
  el.innerHTML = entries.map(([k, pct], idx) => `
    <div class="alloc-row">
      <div class="alloc-head"><strong>${k}</strong><span class="mono">${pct.toFixed(1)}%</span></div>
      <div class="alloc-track"><div class="alloc-fill" style="width:${Math.min(100, pct).toFixed(1)}%;background:${colors[idx % colors.length]};"></div></div>
    </div>
  `).join("");
}

function renderW1EquityChartSvg(mainCurve, v30Curve, shadowCurve, mainTrades) {
  const series = [
    { name: "W1.1 (50%メイン)", color: "#34D399", dash: "", pts: Array.isArray(mainCurve) ? mainCurve : [] },
    { name: "W1.1 (30%控えめ)", color: "#60A5FA", dash: "", pts: Array.isArray(v30Curve) ? v30Curve : [] },
    { name: "W1.0 (物理なし)", color: "#9CA3AF", dash: "4,3", pts: Array.isArray(shadowCurve) ? shadowCurve : [] },
  ].filter((s) => s.pts.length >= 2);
  if (!series.length) {
    return `<div class="card-meta" style="padding:8px 0;">📈 推移データ蓄積中（2時間分以上で折れ線グラフ表示）</div>`;
  }
  const allTimes = Array.from(new Set(series.flatMap((s) => s.pts.map((p) => p.t)))).sort();
  const timeIdx = new Map(allTimes.map((t, i) => [t, i]));
  const vals = series.flatMap((s) => s.pts.map((p) => Number(p.ret || 0)));
  let yMin = Math.min(0, ...vals);
  let yMax = Math.max(0, ...vals);
  if (Math.abs(yMax - yMin) < 0.05) {
    yMin -= 0.1;
    yMax += 0.1;
  } else {
    const pad = (yMax - yMin) * 0.14;
    yMin -= pad;
    yMax += pad;
  }
  const W = 560, H = 138, PL = 42, PR = 10, PT = 10, PB = 22;
  const xPos = (i) => PL + (allTimes.length <= 1 ? 0 : (i / (allTimes.length - 1)) * (W - PL - PR));
  const yPos = (v) => PT + ((yMax - v) / Math.max(yMax - yMin, 1e-6)) * (H - PT - PB);
  const yZero = yPos(0);

  const paths = series.map((s) => {
    const d = s.pts.map((p, idx) => `${idx === 0 ? "M" : "L"}${xPos(timeIdx.get(p.t)).toFixed(1)},${yPos(Number(p.ret || 0)).toFixed(1)}`).join(" ");
    const lastP = s.pts[s.pts.length - 1];
    const lx = xPos(timeIdx.get(lastP.t)).toFixed(1);
    const ly = yPos(Number(lastP.ret || 0)).toFixed(1);
    return `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2" ${s.dash ? `stroke-dasharray="${s.dash}"` : ""} stroke-linejoin="round" stroke-linecap="round" />`
      + `<circle cx="${lx}" cy="${ly}" r="3" fill="${s.color}" />`;
  }).join("");

  // Overlay major trade markers on mainCurve (W1.1 50%)
  let tradeMarkers = "";
  const mPts = Array.isArray(mainCurve) ? mainCurve : [];
  const majorTr = (Array.isArray(mainTrades) ? mainTrades : []).filter(
    (tr) => Math.abs(Number(tr.delta || 0)) >= 1000 || Number(tr.from || 0) === 0 || Number(tr.to || 0) === 0
  );
  if (mPts.length >= 2 && majorTr.length) {
    const mTimesMs = mPts.map((p) => new Date(p.t).getTime());
    tradeMarkers = majorTr.map((tr) => {
      const tMs = new Date(tr.t).getTime();
      if (!Number.isFinite(tMs)) return "";
      let bestI = 0, bestD = Infinity;
      for (let i = 0; i < mTimesMs.length; i++) {
        const diff = Math.abs(mTimesMs[i] - tMs);
        if (diff < bestD) { bestD = diff; bestI = i; }
      }
      const pt = mPts[bestI];
      const cx = xPos(timeIdx.get(pt.t));
      const cy = yPos(Number(pt.ret || 0));
      const fr = Number(tr.from || 0), to = Number(tr.to || 0), dl = Number(tr.delta || 0);
      const act = (to === 0 && fr !== 0) ? "全決済" : (fr === 0 && to > 0 ? "新規L" : (fr === 0 && to < 0 ? "新規S" : (dl >= 0 ? "買増" : "売減")));
      const tip = `${tr.inst} ${act} (${dl >= 0 ? "+" : ""}¥${dl.toLocaleString()}) @${Number(tr.px || 0).toLocaleString()}`;
      if (to === 0 && fr !== 0) {
        return `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4.2" fill="#F4F4F5" stroke="#09090B" stroke-width="1.2"><title>${tip}</title></circle>`;
      }
      if (dl >= 0) {
        return `<polygon points="${cx.toFixed(1)},${(cy - 6.5).toFixed(1)} ${(cx - 4.8).toFixed(1)},${(cy + 3.5).toFixed(1)} ${(cx + 4.8).toFixed(1)},${(cy + 3.5).toFixed(1)}" fill="#34D399" stroke="#09090B" stroke-width="1"><title>${tip}</title></polygon>`;
      }
      return `<polygon points="${cx.toFixed(1)},${(cy + 6.5).toFixed(1)} ${(cx - 4.8).toFixed(1)},${(cy - 3.5).toFixed(1)} ${(cx + 4.8).toFixed(1)},${(cy - 3.5).toFixed(1)}" fill="#F87171" stroke="#09090B" stroke-width="1"><title>${tip}</title></polygon>`;
    }).join("");
  }

  const fmtJst = (iso) => {
    try {
      const dt = new Date(iso);
      const j = new Date(dt.getTime() + 9 * 3600 * 1000);
      return `${String(j.getUTCMonth() + 1).padStart(2, "0")}/${String(j.getUTCDate()).padStart(2, "0")} ${String(j.getUTCHours()).padStart(2, "0")}:00`;
    } catch (_) { return ""; }
  };
  const legendHtml = series.map((s) => {
    const last = s.pts[s.pts.length - 1];
    const r = Number(last.ret || 0);
    return `<span style="display:inline-flex;align-items:center;gap:4px;margin-right:10px;"><span style="width:10px;height:2px;background:${s.color};display:inline-block;"></span>${s.name} <strong>${r >= 0 ? "+" : ""}${r.toFixed(2)}%</strong></span>`;
  }).join("");

  return `
    <div class="mono" style="font-size:11px;margin-bottom:4px;display:flex;flex-wrap:wrap;gap:2px 6px;">${legendHtml}<span style="opacity:0.75;">▲買/L ▼売/S ●決済 (${majorTr.length}点)</span></div>
    <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;background:rgba(255,255,255,0.02);border:1px solid #1E1E24;border-radius:10px;">
      <line x1="${PL}" y1="${yZero.toFixed(1)}" x2="${W - PR}" y2="${yZero.toFixed(1)}" stroke="#3F3F46" stroke-dasharray="3,3" stroke-width="1" />
      <text x="4" y="${(PT + 8)}" fill="#8B8B94" font-size="9.5" font-family="monospace">${yMax >= 0 ? "+" : ""}${yMax.toFixed(2)}%</text>
      <text x="4" y="${(H - PB)}" fill="#8B8B94" font-size="9.5" font-family="monospace">${yMin >= 0 ? "+" : ""}${yMin.toFixed(2)}%</text>
      ${paths}
      ${tradeMarkers}
      <text x="${PL}" y="${H - 5}" fill="#71717A" font-size="9" font-family="monospace">${fmtJst(allTimes[0])}</text>
      <text x="${W - PR}" y="${H - 5}" text-anchor="end" fill="#71717A" font-size="9" font-family="monospace">${fmtJst(allTimes[allTimes.length - 1])} JST (${allTimes.length}pt)</text>
    </svg>
  `;
}

(async function loadW1LiveCard() {
  const targets = [
    { meta: document.getElementById("w1UpdatedMeta"), sum: document.getElementById("w1SummaryRow"), chart: document.getElementById("w1EquityChart"), list: document.getElementById("w1HoldingsList") },
    { meta: document.getElementById("w1HoldMeta"), sum: document.getElementById("w1HoldSummary"), chart: document.getElementById("w1HoldEquityChart"), list: document.getElementById("w1HoldList") },
  ].filter((t) => t.meta && t.sum && t.list);
  if (!targets.length) return;
  try {
    const res = await fetch(`./data/w1_live.json?t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const d = await res.json();
    const ps = d.paper_state || {};
    const cap = Number(ps.initial_capital_jpy || d.capital_jpy || 1000000);
    const eq = Number(ps.equity_jpy || cap);
    const retPct = ((eq / cap) - 1) * 100;
    const retColor = retPct >= 0 ? "accent-green" : "accent-red";
    const metaText = (d.generated_utc || "--").replace("T", " ").replace("Z", " UTC");
    let freshBadgeHtml = "";
    if (d.generated_utc) {
      const ageMin = Math.max(0, Math.round((Date.now() - new Date(d.generated_utc).getTime()) / 60000));
      const isFresh = ageMin <= 75;
      const ageTxt = ageMin < 60 ? `${ageMin}分前` : `${Math.floor(ageMin / 60)}時間${ageMin % 60}分前`;
      freshBadgeHtml = `<span class="freshness-pill ${isFresh ? "fresh" : "stale"}">${isFresh ? "●" : "⚠"} ${ageTxt}</span>`;
    }
    const sumHtml = `
      <div class="kpi-item"><div class="kpi-sub">ペーパー資産</div><div class="kpi-val mono">¥${Math.round(eq).toLocaleString()}</div></div>
      <div class="kpi-item"><div class="kpi-sub">通算損益</div><div class="kpi-val mono ${retColor}">${retPct >= 0 ? "+" : ""}${retPct.toFixed(2)}%</div></div>
      <div class="kpi-item"><div class="kpi-sub">目標ボラ</div><div class="kpi-val mono">${Math.round((d.target_vol || 0.3) * 100)}%</div></div>
      <div class="kpi-item"><div class="kpi-sub">実効レバ</div><div class="kpi-val mono">${Number(d.gross_leverage || 0).toFixed(2)}x</div></div>
    `;
    const posMap = ps.positions || {};
    const rows = [];
    rows.push(`<div style="opacity:0.75;margin-bottom:4px;">【FamA 1時間足 (70%) — 現在保有 ＆ シグナル】</div>`);
    for (const [nm, s] of Object.entries(d.fam_a_1h || {})) {
      const held = Number(posMap[nm] || 0);
      const heldPct = eq > 0 ? (Math.abs(held) / eq) * 100 : 0;
      const badge = s.side === "LONG" ? "🟢LONG" : (s.side === "SHORT" ? "🔴SHORT" : "⚪FLAT");
      const tp = s.tp_price != null ? ` / 利確TP:${Number(s.tp_price).toFixed(2)}` : "";
      const lotStr = s.lot_text ? ` | 数量: <strong>${s.lot_text}</strong>` : "";
      let holdStr = "";
      if (s.side !== "FLAT" && s.entry_px != null) {
        const dir = s.side === "LONG" ? 1 : -1;
        const unrlPct = dir * ((Number(s.close) / Math.max(Number(s.entry_px), 1e-9)) - 1) * 100;
        const uCls = unrlPct >= 0 ? "accent-green" : "accent-red";
        const hh = s.hold_hours != null ? `${s.hold_hours}時間保有` : "保有中";
        holdStr = `<div style="font-size:11px;opacity:0.9;margin-top:2px;">⏱️ ${hh} (建値:${Number(s.entry_px).toFixed(2)} → 現在:${Number(s.close).toFixed(2)} <span class="${uCls}"><strong>${unrlPct >= 0 ? "+" : ""}${unrlPct.toFixed(2)}%</strong></span>) | 撤退EMA20:${Number(s.exit_ema20).toFixed(2)}${tp}</div>`;
      } else {
        holdStr = `<div style="font-size:11px;opacity:0.72;margin-top:2px;">現在:${Number(s.close).toFixed(2)} (撤退EMA20:${Number(s.exit_ema20).toFixed(2)})</div>`;
      }
      const mlTag = s.color_logit_pwin != null ? ` | 🎨色密度:${(Number(s.color_logit_pwin)*100).toFixed(0)}%(x${Number(s.color_logit_mult||1).toFixed(2)})` : "";
      rows.push(`<div style="padding:5px 0;border-bottom:1px solid rgba(255,255,255,0.06);">
        <div><strong>${nm}</strong> ${badge} (${s.status}) | 保有: <strong>¥${Math.round(held).toLocaleString()}</strong> (資産比 ${heldPct.toFixed(1)}%)${lotStr}${mlTag}</div>
        ${holdStr}
      </div>`);
    }
    const onActive = Object.entries((d.daily_sleeves || {}).overnight || {}).filter(([, v]) => v.active).map(([k]) => `${k}(¥${Math.round(posMap["OVERNIGHT_" + k] || 0).toLocaleString()})`);
    const rsiActive = Object.entries((d.daily_sleeves || {}).rsi2 || {}).filter(([, v]) => v.active).map(([k]) => `${k}(¥${Math.round(posMap["RSI2_" + k] || 0).toLocaleString()})`);
    rows.push(`<div style="margin-top:6px;opacity:0.85;">🌙 Overnight(15%): ${onActive.length ? onActive.join(", ") : "CASH"} &nbsp;|&nbsp; 📉 RSI2(15%): ${rsiActive.length ? rsiActive.join(", ") : "CASH"}</div>`);

    const fxMac = (d.daily_sleeves || {}).fx_macro || {};
    if (Object.keys(fxMac).length) {
      const fxRows = Object.entries(fxMac).map(([k, v]) => {
        const held = Number(posMap["FX_MACRO_" + k] || 0);
        const heldPct = eq > 0 ? (Math.abs(held) / eq) * 100 : 0;
        const px = Number(v.close || 0);
        const units = px > 0 ? Math.round(Math.abs(held) / px) : 0;
        const ccy = k.slice(0, 3);
        const badge = v.side === "LONG" ? "🟢L" : (v.side === "SHORT" ? "🔴S" : "⚪C");
        return `${k.replace("_", " ")} ${badge}(¥${Math.round(held).toLocaleString()} / 資産比${heldPct.toFixed(1)}% / ${units.toLocaleString()}${ccy} @${px.toFixed(2)})`;
      });
      rows.push(`<div style="margin-top:4px;opacity:0.9;">🌍 FXマクロ(5%): ${fxRows.join(" &nbsp;|&nbsp; ")}</div>`);
    }

    const fxScr = (d.daily_sleeves || {}).fx_screening || {};
    if (Object.keys(fxScr).length) {
      const scrItems = Object.entries(fxScr).map(([nm, s]) => {
        const arrow = s.trend === "UP" ? "↗" : "↘";
        const zCol = Math.abs(s.z) >= 1.8 ? "color:#fbbf24;font-weight:700;" : "opacity:0.8;";
        return `<span style="${zCol}">${nm} ${arrow} z:${Number(s.z).toFixed(2)}</span>`;
      });
      rows.push(`<div style="margin-top:5px;padding-top:5px;border-top:1px dashed rgba(255,255,255,0.12);font-size:11px;line-height:1.5;">🔍 他通貨1h監視(参考): ${scrItems.join(" &nbsp;/&nbsp; ")}</div>`);
    }
    let v30Curve = [];
    let shCurve = [];
    let v30Trades = [];
    let shTrades = [];
    let v30Info = null;
    let shInfo = null;
    try {
      const r30 = await fetch(`./data/w1_live_v30.json?t=${Date.now()}`, { cache: "no-store" });
      if (r30.ok) {
        const d30 = await r30.json();
        v30Curve = d30.equity_curve || [];
        v30Trades = d30.recent_trades || [];
        const p30 = d30.paper_state || {};
        const c30 = Number(p30.initial_capital_jpy || d30.capital_jpy || 100000);
        const e30 = Number(p30.equity_jpy || c30);
        const rt30 = ((e30 / c30) - 1) * 100;
        v30Info = { eq: e30, ret: rt30, lev: Number(d30.gross_leverage || 0) };
      }
    } catch (_) {}
    let rtsh = null;
    try {
      const rsh = await fetch(`./data/w1_shadow_pure.json?t=${Date.now()}`, { cache: "no-store" });
      if (rsh.ok) {
        const dsh = await rsh.json();
        shCurve = dsh.equity_curve || [];
        shTrades = dsh.recent_trades || [];
        const psh = dsh.paper_state || {};
        const csh = Number(psh.initial_capital_jpy || dsh.capital_jpy || 100000);
        const esh = Number(psh.equity_jpy || csh);
        rtsh = ((esh / csh) - 1) * 100;
        shInfo = { eq: esh, ret: rtsh, lev: Number(dsh.gross_leverage || 0) };
      }
    } catch (_) {}

    const calcW1Stats = (curve) => {
      if (!Array.isArray(curve) || !curve.length) return { n: 0, maxEq: eq, minEq: eq, maxDdPct: 0 };
      let peak = -Infinity, maxEq = -Infinity, minEq = Infinity, maxDd = 0;
      for (const pt of curve) {
        const v = Number(pt.eq || 0);
        if (v <= 0) continue;
        if (v > maxEq) maxEq = v;
        if (v < minEq) minEq = v;
        if (v > peak) peak = v;
        const dd = peak > 0 ? ((v / peak) - 1) * 100 : 0;
        if (dd < maxDd) maxDd = dd;
      }
      return {
        n: curve.length,
        maxEq: maxEq === -Infinity ? eq : maxEq,
        minEq: minEq === Infinity ? eq : minEq,
        maxDdPct: maxDd,
      };
    };
    const stMain = calcW1Stats(d.equity_curve || []);
    const stV30 = v30Info ? calcW1Stats(v30Curve) : null;
    const stSh = shInfo ? calcW1Stats(shCurve) : null;
    const diffHtml = rtsh !== null
      ? ` | vs旧W1.0: <strong class="${retPct - rtsh >= 0 ? "accent-green" : "accent-red"}">${retPct - rtsh >= 0 ? "+" : ""}${(retPct - rtsh).toFixed(2)}%</strong>`
      : "";
    const w1CmpRows = [
      { name: "W1.1 50% (主)", eq, ret: retPct, dd: stMain.maxDdPct, lev: Number(d.gross_leverage || 0), nTr: (d.recent_trades || []).length },
      ...(v30Info ? [{ name: "W1.1 30% (控)", eq: v30Info.eq, ret: v30Info.ret, dd: stV30.maxDdPct, lev: v30Info.lev, nTr: v30Trades.length }] : []),
      ...(shInfo ? [{ name: "W1.0 物理なし", eq: shInfo.eq, ret: shInfo.ret, dd: stSh.maxDdPct, lev: shInfo.lev, nTr: shTrades.length }] : []),
    ];
    const w1CmpHtml = `
      <div class="mini-table-wrap" style="margin-bottom:6px;">
        <table class="mini-table" style="font-size:11px;">
          <thead><tr><th>モデル</th><th>資産</th><th>通算</th><th>期間DD</th><th>レバ</th><th>取引</th></tr></thead>
          <tbody>
            ${w1CmpRows.map((r) => `<tr>
              <td><strong>${r.name}</strong></td>
              <td>¥${Math.round(r.eq).toLocaleString()}</td>
              <td class="${r.ret >= 0 ? "accent-green" : "accent-red"}"><strong>${r.ret >= 0 ? "+" : ""}${r.ret.toFixed(2)}%</strong></td>
              <td class="accent-red">${r.dd.toFixed(2)}%</td>
              <td>${r.lev.toFixed(2)}x</td>
              <td>${r.nTr}件</td>
            </tr>`).join("")}
          </tbody>
        </table>
      </div>
    `;
    const w1StatsHtml = `${w1CmpHtml}<div style="font-size:11px;opacity:0.88;margin:4px 0 6px;padding:5px 8px;border-radius:8px;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.06);">📊 記録: <strong>${stMain.n}時間</strong> | 期間MaxDD: <strong class="accent-red">${stMain.maxDdPct.toFixed(2)}%</strong> | 最高 ¥${Math.round(stMain.maxEq).toLocaleString()} / 最安 ¥${Math.round(stMain.minEq).toLocaleString()}${diffHtml}</div>`;

    const famEntries = Object.entries(d.fam_a_1h || {});
    const famSummary = famEntries.length
      ? famEntries.map(([nm, s]) => {
          const b = s.side === "LONG" ? "🟢L" : (s.side === "SHORT" ? "🔴S" : "⚪FLAT");
          const hh = s.side !== "FLAT" && s.hold_hours != null ? ` (${s.hold_hours}h)` : "";
          return `${nm} ${b}${hh}`;
        }).join(" / ")
      : "--";
    const pulseW1Html = `
      <div class="pulse-head"><span>⚡ W1 1h</span><strong class="${retColor}">${retPct >= 0 ? "+" : ""}${retPct.toFixed(2)}%</strong></div>
      <div class="kpi-sub">¥${Math.round(eq).toLocaleString()} · レバ${Number(d.gross_leverage || 0).toFixed(2)}x · DD ${stMain.maxDdPct.toFixed(2)}%</div>
      <div class="kpi-sub">${famSummary}</div>
    `;
    window.__W1_PULSE_HTML = pulseW1Html;
    const pulseW1Box = document.getElementById("pulseW1Box");
    if (pulseW1Box) {
      pulseW1Box.innerHTML = pulseW1Html;
    }

    window.__W1_TRADES_CACHE = d.recent_trades || [];
    try {
      if (DATA) renderUsdJpyDetailChart();
    } catch (chartErr) {
      console.warn("USD/JPY chart overlay error:", chartErr);
    }
    const chartHtml = w1StatsHtml + renderW1EquityChartSvg(d.equity_curve || [], v30Curve, shCurve, d.recent_trades || []);
    const tradesByModel = { main: d.recent_trades || [], v30: v30Trades, shadow: shTrades };
    const fmtTrJst = (iso) => {
      try {
        const j = new Date(new Date(iso).getTime() + 9 * 3600 * 1000);
        return `${String(j.getUTCMonth() + 1).padStart(2, "0")}/${String(j.getUTCDate()).padStart(2, "0")} ${String(j.getUTCHours()).padStart(2, "0")}:${String(j.getUTCMinutes()).padStart(2, "0")}`;
      } catch (_) { return String(iso).slice(0, 16); }
    };
    const renderW1TradesTable = (modelKey, majorOnly) => {
      const raw = tradesByModel[modelKey] || [];
      const list = majorOnly ? raw.filter((x) => Math.abs(Number(x.delta || 0)) >= 1000 || Number(x.from || 0) === 0 || Number(x.to || 0) === 0) : raw;
      if (!list.length) return `<div class="card-meta" style="padding:6px 0;">該当する取引履歴がありません</div>`;
      return `
        <div class="mini-table-wrap" style="max-height:280px;overflow-y:auto;">
          <table class="mini-table">
            <thead><tr><th>日時(JST)</th><th>銘柄</th><th>売買</th><th>前→後</th><th>増減</th><th>価格</th></tr></thead>
            <tbody>
              ${list.map((tr) => {
                const fr = Number(tr.from || 0), to = Number(tr.to || 0), dl = Number(tr.delta || 0);
                let act = dl > 0 ? "🟢 買増" : "🔴 売減";
                if (fr === 0 && to > 0) act = "🟢 新規L";
                else if (fr === 0 && to < 0) act = "🔴 新規S";
                else if (to === 0 && fr !== 0) act = "⚪ 全決済";
                else if (fr * to < 0) act = "🔄 ドテン";
                const dCls = dl >= 0 ? "accent-green" : "accent-red";
                return `<tr>
                  <td>${fmtTrJst(tr.t)}</td>
                  <td><strong>${tr.inst.replace("FX_MACRO_", "").replace("OVERNIGHT_", "🌙").replace("RSI2_", "📉")}</strong></td>
                  <td>${act}</td>
                  <td>¥${fr.toLocaleString()}→¥${to.toLocaleString()}</td>
                  <td class="${dCls}">${dl >= 0 ? "+" : ""}¥${dl.toLocaleString()}</td>
                  <td>${Number(tr.px || 0).toLocaleString()}</td>
                </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>
      `;
    };
    const tradesBoxHtml = `
      <details class="manual-details w1-trades-details" style="margin-top:10px;" open>
        <summary>📜 W1 過去の取引履歴 (メイン ${(tradesByModel.main).length}件 / 切替可)</summary>
        <div class="pill-row w1-tr-pills" style="margin:8px 0 6px;">
          <button class="pill active" data-w1m="main">W1.1 50%</button>
          <button class="pill" data-w1m="v30">30%控えめ</button>
          <button class="pill" data-w1m="shadow">W1.0物理なし</button>
          <button class="pill active" data-w1f="major">主要売買のみ</button>
          <button class="pill" data-w1f="all">全リバランス</button>
          <button class="pill" data-w1export="csv" style="margin-left:auto;">📥 CSV</button>
        </div>
        <div class="w1-trades-body">${renderW1TradesTable("main", true)}</div>
      </details>
    `;
    const diagCalc = (trList, baseCap) => {
      const list = Array.isArray(trList) ? trList : [];
      const totalTurn = list.reduce((s, x) => s + Math.abs(Number(x.delta || 0)), 0);
      const majorCnt = list.filter((x) => Math.abs(Number(x.delta || 0)) >= 1000 || Number(x.from || 0) === 0 || Number(x.to || 0) === 0).length;
      const dustCnt = list.length - majorCnt;
      const byInst = {};
      for (const x of list) {
        const k = String(x.inst || "OTHER").replace("FX_MACRO_", "").replace("OVERNIGHT_", "🌙").replace("RSI2_", "📉");
        if (!byInst[k]) byInst[k] = { cnt: 0, turn: 0, dust: 0 };
        const absD = Math.abs(Number(x.delta || 0));
        byInst[k].cnt += 1;
        byInst[k].turn += absD;
        if (absD < 1000 && Number(x.from || 0) !== 0 && Number(x.to || 0) !== 0) byInst[k].dust += 1;
      }
      return { n: list.length, majorCnt, dustCnt, dustPct: list.length ? (dustCnt / list.length) * 100 : 0, totalTurn, turnMult: baseCap > 0 ? totalTurn / baseCap : 0, byInst };
    };
    const dgMain = diagCalc(d.recent_trades || [], cap);
    const dgSh = shInfo ? diagCalc(shTrades || [], 100000) : null;
    const turnDiffTxt = dgSh && dgSh.totalTurn > 0
      ? ` | vs旧W1.0回転: <strong class="${dgMain.totalTurn <= dgSh.totalTurn ? "accent-green" : "accent-amber"}">${((dgMain.totalTurn / dgSh.totalTurn - 1) * 100).toFixed(1)}%</strong>`
      : "";
    const instRows = Object.entries(dgMain.byInst).sort((a, b) => b[1].turn - a[1].turn);
    const topDustInst = Object.entries(dgMain.byInst).sort((a, b) => b[1].dust - a[1].dust)[0];
    const barColors = ["#34D399", "#38BDF8", "#F59E0B", "#C084FC", "#FB7185", "#94A3B8"];
    const w1DiagHtml = dgMain.n > 0 ? `
      <details class="manual-details" style="margin-top:8px;" open>
        <summary>📊 W1 取引診断 (回転率・ダスト率・銘柄別売買代金)</summary>
        <div style="font-size:11px;line-height:1.5;margin:6px 0 8px;padding:6px 8px;border-radius:8px;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.06);">
          総売買代金: <strong>¥${Math.round(dgMain.totalTurn).toLocaleString()}</strong> (元本比 <strong>${dgMain.turnMult.toFixed(2)}x</strong>)${turnDiffTxt}<br />
          小口ダスト調整 (&lt;¥1,000): <strong class="${dgMain.dustPct >= 50 ? "accent-amber" : "accent-green"}">${dgMain.dustCnt}/${dgMain.n}件 (${dgMain.dustPct.toFixed(1)}%)</strong>
          ${topDustInst && topDustInst[1].dust > 0 ? ` · 最多: <strong>${topDustInst[0]}</strong> (${topDustInst[1].dust}回)` : ""}
        </div>
        ${instRows.map(([nm, info], idx) => {
          const share = dgMain.totalTurn > 0 ? (info.turn / dgMain.totalTurn) * 100 : 0;
          return `<div class="alloc-row">
            <div class="alloc-head"><span><strong>${nm}</strong> (${info.cnt}回 / ダスト${info.dust})</span><span class="mono">¥${Math.round(info.turn).toLocaleString()} (${share.toFixed(1)}%)</span></div>
            <div class="alloc-track"><div class="alloc-fill" style="width:${Math.max(1, share).toFixed(1)}%;background:${barColors[idx % barColors.length]};"></div></div>
          </div>`;
        }).join("")}
      </details>
    ` : "";
    const listHtml = rows.join("") + w1DiagHtml + tradesBoxHtml;
    for (const t of targets) {
      t.meta.innerHTML = metaText + freshBadgeHtml;
      t.sum.innerHTML = sumHtml;
      if (t.chart) t.chart.innerHTML = chartHtml;
      t.list.innerHTML = listHtml;
      let curM = "main";
      let curMajor = true;
      const box = t.list.querySelector(".w1-trades-details");
      if (box) {
        box.addEventListener("click", (ev) => {
          const btn = ev.target.closest("button.pill");
          if (!btn) return;
          if (btn.dataset.w1export === "csv") {
            const raw = tradesByModel[curM] || [];
            const list = curMajor ? raw.filter((x) => Math.abs(Number(x.delta || 0)) >= 1000 || Number(x.from || 0) === 0 || Number(x.to || 0) === 0) : raw;
            const lines = ["日時(JST),モデル,銘柄,前(円),後(円),増減(円),価格"];
            for (const tr of list) {
              const cells = [fmtTrJst(tr.t), curM, tr.inst || "", Number(tr.from || 0), Number(tr.to || 0), Number(tr.delta || 0), Number(tr.px || 0)];
              lines.push(cells.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(","));
            }
            const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8;" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `w1_trades_${curM}_${curMajor ? "major" : "all"}.csv`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
            return;
          }
          if (btn.dataset.w1m) {
            curM = btn.dataset.w1m;
            box.querySelectorAll("button[data-w1m]").forEach((b) => b.classList.toggle("active", b.dataset.w1m === curM));
          } else if (btn.dataset.w1f) {
            curMajor = btn.dataset.w1f === "major";
            box.querySelectorAll("button[data-w1f]").forEach((b) => b.classList.toggle("active", b.dataset.w1f === (curMajor ? "major" : "all")));
          }
          const bodyEl = box.querySelector(".w1-trades-body");
          if (bodyEl) bodyEl.innerHTML = renderW1TradesTable(curM, curMajor);
        });
      }
    }
  } catch (e) {
    console.error("W1 load error:", e);
    for (const t of targets) {
      t.meta.textContent = "読込エラー";
      t.list.textContent = `W1データの読込・描画に失敗しました: ${e && e.message ? e.message : e}`;
    }
  }
})();
