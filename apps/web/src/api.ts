import { createClient } from "@supabase/supabase-js";
import { config } from "./config";

export const supabase = config.supabaseUrl ? createClient(config.supabaseUrl, config.supabaseKey) : null;

export type PortfolioRow = {
  label: string;
  mode: string;
  currency: string;
  initial_equity: string;
  as_of: string | null;
  trading_equity: string | null;
  economic_equity: string | null;
  high_water_mark: string | null;
  quality: string | null;
  stale: boolean;
  return: string | null;          // fraction of initial equity, from economic equity
  drawdown: string | null;        // fraction below the peak of economic equity
  exposure_share: string | null;  // BTC exposure / economic equity at the last mark
};
export type EquityPoint = {
  at: string;
  trading_equity: string;
  economic_equity: string;
  mark_price: string | null;
  exposure: string | null;
  quality: string;
  return: string;
  drawdown: string;
};
export type EquitySeries = {
  label: string;
  mode: string;
  currency: string;
  initial_equity: string;
  points: EquityPoint[];
  max_drawdown: string;
};
export type ComparePoint = { day: string; equity: string; return: string; drawdown: string };
export type CompareBook = {
  label: string; version: string; arm: string; kind: "spot" | "perp" | "hedge"; benchmark: boolean;
  opened_on: string; as_of: string; days: number; initial_equity: string; equity: string;
  return: string | null;            // fraction since the common start day ("from")
  return_since_open: string;        // fraction since the book opened
  drawdown: string | null; max_drawdown: string;   // inside the window
  fees: string; funding_received: string;           // totals since open; funding < 0 means paid
  mark_price: string | null; spot_qty: string; perp_qty: string;
  spot_share: string | null; perp_share: string | null;   // signed leg value / equity at the last close
  points: ComparePoint[];
};
export type PaperCompare = { from: string | null; default_from: string | null; earliest: string | null; focus: string; books: CompareBook[] };
export type Overview = { mode: string; live_enabled: boolean; portfolios: PortfolioRow[] };
export type ApiError = { code: string; request_id: string | null; retryable: boolean; message: string };

export async function apiGet<T>(path: string): Promise<T> {
  return apiRequest<T>(path);
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  return apiRequest<T>(path, body);
}

async function apiRequest<T>(path: string, payload?: unknown): Promise<T> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout>;
  const timeout = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(new Error("การเชื่อมต่อหมดเวลา กรุณาตรวจว่า Backend ทำงานอยู่แล้วลองใหม่"));
    }, 10_000);
  });
  try {
    return await Promise.race([timeout, (async () => {
      const session = supabase ? (await supabase.auth.getSession()).data.session : null;
      const res = await fetch(`${config.apiBase}${path}`, {
        method: payload === undefined ? "GET" : "POST",
        headers: { ...(session ? { Authorization: `Bearer ${session.access_token}` } : {}), ...(payload === undefined ? {} : { "Content-Type": "application/json" }) },
        body: payload === undefined ? undefined : JSON.stringify(payload),
        signal: controller.signal,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        if (res.status === 422 && Array.isArray(body?.detail)) {
          throw new Error("ค่าตั้งไม่ถูกต้อง: " + body.detail.map((d: { loc?: string[]; msg?: string }) => `${d.loc?.slice(1).join(".") ?? ""}: ${d.msg ?? "invalid"}`).join(" · "));
        }
        throw body?.message ? body as ApiError : new Error(`API ตอบกลับผิดพลาด (${res.status})`);
      }
      return await res.json() as T;
    })()]);
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error("เชื่อมต่อ Backend ไม่ได้ กรุณารัน npm run dev จากโฟลเดอร์หลักของโปรเจกต์");
    }
    throw error;
  } finally {
    clearTimeout(timer!);
  }
}

export type DraftRule = { number: number; version: string; timeframe: string; params: Record<string, number> };
export type DraftRecipe = {
  schema_version: "bot-recipe-draft-v1"; status: "draft"; name: string; instrument: "BTCUSDT_SPOT"; timeframe: string;
  setup_mode: "custom" | "preset"; preset_profile: PresetSnapshot | null; preset_strategy_versions: Record<string, string>;
  trend_filter: DraftRule | null; entry: DraftRule | null;
  stop_loss: { kind: "atr" | "trailing_atr" | "fixed_percent"; atr_period: number | null; atr_multiple: number | null; percent: number | null };
  exit_kind: "entry_signal" | "strategy_signal"; exit_rule: DraftRule | null;
  risk_per_trade_percent: number; max_exposure_percent: number; notes: string;
};
export type ProfileDraft = { profile_id: string; revision: number; profile: DraftRecipe; saved_at: string; saved_by: string; hash: string; execution_supported: false };
export type ProfileDrafts = { items: ProfileDraft[]; can_edit: boolean };
export type PresetSnapshot = {
  profile_id: string; version: number; name: string; status: "draft"; instrument: "BTCUSDT_SPOT"; decision_clock: "1d";
  combine: "average" | "main_with_filters"; risk_profile: string; ai_mode: "off"; notes: string;
  strategies: { number: number; timeframe: string; params: Record<string, number> }[];
};
export type RiskStatus = { label: string; halted: boolean; halted_since: string | null; halt_reason: string | null };
export type RiskStatusResponse = { available: boolean; portfolios: RiskStatus[] };
export type AgentDecision = {
  proposal_id: string;
  kind: "filter" | "diagnostic";
  decided_on: string;
  current_weight: string | null;
  target_weight: string | null;
  decision: string | null;
  outcome: string;               // the decision on SUCCESS, else the attempt's failure (TIMEOUT, INVALID, ...)
  reason_code: string | null;
  reason: string | null;
  attempt_status: string | null;
  error_category: string | null;
  model_id: string | null;
  cost_usd: string | null;
  latency_ms: number | null;
  decided_at: string;
};
export type DecisionsResponse = {
  available: boolean;
  items: AgentDecision[];
  counts: Record<string, Record<string, number>>;
  cost_usd: string;
  limit: number;
};

export type AiSettings = {
  experiment_id: string;
  graph_version: string;
  locked: boolean;
  capability_stage: string;
  model_id: string;
  effort: string;
  prompt_version: string;
  prompt_hash: string;
  policy_version: string;
  context_profile: string;
  tools: string[];
  timeout_ms: number;
  max_attempts: number;
  max_run_cost_usd: string;
  daily_cost_cap_usd: string;
  monthly_cap_usd: string;
  timebox_days: number;
};
export type Verdict = "avoided_loss" | "missed_gain" | "allowed_gain" | "allowed_loss" | "flat" | "pending";
export type ScorecardItem = {
  proposal_id: string;
  kind: "filter" | "diagnostic";
  decided_on: string;
  outcome: string;
  forward_return: string | null;   // BTC close change over horizon_days, decimal string
  verdict: Verdict;
};
export type ScorecardResponse = {
  available: boolean;
  horizon_days: number;
  items: ScorecardItem[];
  counts: Record<string, Partial<Record<Verdict, number>>>;
  diagnostic_only: boolean;
};

export type BacktestPoint = { day: string; strategy: string; buy_and_hold: string; strategy_drawdown: string; buy_and_hold_drawdown: string };
export type BacktestTrade = {
  n: number;
  side: "long" | "short";
  entry_day: string;
  entry_price: string;
  qty: string;
  exit_day: string | null;        // null while still held at the end of the run
  exit_price: string | null;
  open: boolean;
  days: number;
  pnl: string;                    // after fees, slippage and funding while held
  return: string;
};
export type Backtest = {
  id: string;
  name: string;
  market: string;
  instrument: string;
  status: string;                 // dev_passed_unconfirmed, ...
  plan: string;
  commit: string;
  set: string;
  range: [string, string];
  initial_equity: string;
  summary: {
    net: string; sharpe: string; max_dd: string; bh_net: string; bh_sharpe: string; bh_max_dd: string;
    flips: number; days_long: number; days_short: number; fees: string; funding_paid: string;
    log_return_long_days: string; log_return_short_days: string; passes: boolean;
  };
  note: string;
  points: BacktestPoint[];
  trades?: BacktestTrade[];
  trade_stats?: {
    count: number; wins: number; long_pnl: string; short_pnl: string;
    closed: number; closed_wins: number; win_rate: string | null;   // closed trades only
    closed_pnl: string; open_pnl: string; net_pnl: string;
  };
};

export type ParamBound = { default: number; min: number; max: number; integer?: boolean };
export type LibraryStrategy = {
  number: number;
  template_id: string;
  version: string;
  name: string;
  family: string;                 // trend | momentum | mean_reversion
  timeframes: string[];
  default_timeframe: string;
  summary: string;
  params: Record<string, ParamBound>;
  evidence: string;               // untested until a pre-declared backtest says otherwise
};
export type ProfileStrategy = { number: number; template_id: string; version: string; name: string; timeframe: string; params: Record<string, number> };
export type BotProfile = {
  profile_id: string;
  version: number;
  name: string;
  status: "draft" | "active" | "retired";
  instrument: string;
  decision_clock: string;
  combine: "average" | "main_with_filters";
  risk_profile: string;
  ai_mode: string;
  notes: string;
  strategies: ProfileStrategy[];
  hash: string;
};

export type AssetInfo = { symbol: string; base: string; name: string; live_stream: string };
export type TrendState = "up" | "down" | "mixed";
export type Timeframe = { timeframe: "1h" | "4h" | "1d"; bar_open: string | null; close: string | null; ema20: string | null; ema50: string | null; state: TrendState | null };
export type AssetStatus = AssetInfo & {
  available: boolean;
  loading?: boolean;            // first download still running
  failed?: boolean;             // last download failed and nothing is cached yet
  refreshing?: boolean;
  fetched_at?: string;
  data_through?: string;        // last closed UTC day in the figures
  stale?: boolean;
  close?: string | null;
  change?: { d1: string | null; d7: string | null; d30: string | null };
  range_30d?: { high: string | null; low: string | null };
  regime?: { sma100: string | null; dist_to_sma: string | null; trend_up: boolean | null };
  timeframes?: Timeframe[];
  funding?: { per_8h_7d: string | null; hot: boolean | null; estimated: boolean };
  vol_30d?: string | null;
  drawdown_365d?: string | null;
  open_interest?: { usdt: string | null; change_7d: string | null } | null;
  events?: string[];
  missing_inputs?: string[];
};
export type StreamStatus = { connected: boolean; connects: number; silent_ms: number | null; error: string | null };
export type WorkerExecution = {
  safety: string;
  open_orders: number;
  unresolved: { client_order_id: string; state: string; for_s: number }[];
  waiting: number;
  orders_today: number;
  cancels_today: number;
  counts: Record<string, number>;
  last_error: string | null;
  conformance: { book: string; cycle: string | null; cycles_done: number; note: string } | null;
  r10a?: { book: string; allocation: string; note: string } | null;   // the daily bot this account runs (R10a or AI r2)
  guardian?: {
    profile: string;
    books: { book: string; allocation: string; equity: string | null; hwm?: string; drawdown?: string; day_open?: string }[];
    price_off?: string | null;
  } | null;
};

export type WorkerStatus = {
  account: string;
  owner: string;
  host: string;
  started_at: string | null;
  last_tick_at: string | null;
  updated_at: string | null;
  silent: boolean;
  mode: string | null;
  execution_enabled: boolean | null;
  safety: string | null;
  lease_token: number | null;
  clock: { offset_ms: number | null; status: string | null; signing_paused: boolean | null };
  account_ok: boolean | null;
  deadman_ok: boolean | null;
  streams: Record<string, StreamStatus>;
  quote_age_ms: number | null;
  bars: { last_1m: number | null; last_1d: number | null; gaps: number | null; revisions: number | null };
  persist: { ok: boolean | null; pending: number; epoch: number | null } | null;
  execution: WorkerExecution | null;
  epoch: { epoch: number; opened_at: string | null } | null;
  reconcile: { verdict: string; checked_at: string | null; differences: string[]; open_orders: number } | null;
  balances: { asset: string; free: string; locked: string }[];
  asset_count: number;
  trades: number;
};
export type WorkerOrder = {
  client_order_id: string; book: string; leg: string; side: "BUY" | "SELL"; type: "MARKET" | "LIMIT"; qty: string;
  limit_price: string | null; created_at: string; state: string; filled_qty: string; updated_at: string; reason: string;
  avg_price: string | null;
};

export type WorkerTrade = {
  traded_at: string; epoch: number; trade_id: number; side: "BUY" | "SELL"; qty: string; price: string; quote_qty: string;
  commission: string; commission_asset: string | null; client_order_id: string | null; book: string | null; leg: string | null;
};

export type WorkerPnl = {
  epoch: number | null; opened_at: string | null; mark: string | null; mark_source: "quote" | "last_trade" | null;
  balances: { asset: string; opening: string; now: string | null; change: string | null }[];
  equity_change_usdt: string | null;
  books: { book: string | null; buys: number; sells: number; btc_net: string; usdt_net: string; bnb_fees: string; volume: string;
           pnl_usdt: string | null }[];
};

export type WorkerActivity = { available: boolean; orders: WorkerOrder[]; trades: WorkerTrade[]; pnl: WorkerPnl | null };

export type StrategyDecision = {
  day: string; book: string; action: "OPEN" | "REBALANCE" | "HOLD" | "NO_DECISION"; weight: string | null; previous_weight: string | null;
  notes: string; attempts: number; outcome: string | null; decided_at: string | null; executed_at: string | null;
  ai?: AiProposal | null;
};
// The r2 proposal stored beside an AI book's decision (runtime/ai_r2.py); R10a's weight is kept for comparison only.
export type AiProposal = {
  accepted: boolean; target_weight: string | null; reason_code: string | null; error_category: string | null; reason: string | null;
  cost_usd: string | null; code_weight: string | null; model_id: string | null; latency_ms: number | null;
};
export type RiskEvent = { at: string; book: string | null; kind: string; detail: string; epoch: number; equity: string | null; hwm: string | null };
export type OperatorRequestRow = {
  id: number; kind: "HALT" | "RESUME"; actor: string; reason: string; requested_at: string; handled_at: string | null; outcome: string | null;
};
export type WorkerControl = {
  available: boolean; decisions: StrategyDecision[]; risk_events: RiskEvent[]; requests: OperatorRequestRow[];
  ai_month?: { book: string; calls: number; cost_usd: string }[];
};

export type WorkersResponse = { available: boolean; workers: WorkerStatus[] };

// Futures desk (GET /api/v1/futures/desk; docs/futures-desk-plan.md §6). Amounts are decimal strings.
export type FuturesPosition = {
  symbol: string; side: "LONG" | "SHORT"; qty: string; entry_price: string; break_even_price: string; mark_price: string;
  liquidation_price: string | null; unrealized_pnl: string; notional: string; margin: string; margin_type: "ISOLATED" | "CROSS";
  leverage: number | null; updated_at: string | null;
  stop_price: string | null; take_profit: string | null; has_stop: boolean;
  loss_at_stop?: string; loss_at_stop_pct?: string | null; initial_risk?: string; initial_risk_pct?: string | null; over_rule?: boolean;
  liq_distance_pct?: string | null; stop_before_liq?: boolean;
};
export type FuturesOrder = {
  source: "order" | "algo"; id: string; symbol: string; side: "BUY" | "SELL"; type: string;
  kind: "SL" | "TP" | "ENTRY" | "CLOSE" | "TRAILING"; price: string; trigger_price: string | null; qty: string;
  close_position: boolean; reduce_only: boolean; created_at: string | null;
};
export type FuturesTrade = {
  symbol: string; side: "LONG" | "SHORT"; opened_at: string; closed_at: string | null; open: boolean; qty: string;
  entry_price: string | null; exit_price: string | null; exit_qty: string; realized_pnl: string; fees: string; funding: string;
  net_pnl: string; return_pct: string | null; fills: number; order_ids: number[];
};
export type FuturesCap = { loss: string; cap: string; used: string; level: "OK" | "NEAR" | "BLOCKED"; room: string };
export type FuturesDesk =
  | { available: false; reason: "no_tables" | "no_worker"; accounts: string[] }
  | {
      available: true; accounts: string[]; account: string; venue: string; synced_at: string; stale: boolean;
      worker: { orders_enabled: boolean; last_error: string | null; started_at: string | null; host: string | null };
      equity: string; wallet_balance: string; available_balance: string; unrealized_pnl: string;
      rules: { risk_per_trade: string; day_loss_cap: string; total_loss_cap: string; symbols: string[] };
      caps: null | { day: FuturesCap & { day_open: string; day: string }; total: FuturesCap & { hwm: string; hwm_at: string };
        blocked: boolean; reasons: string[] };
      start_equity: string; started_at: string | null;
      positions: FuturesPosition[]; orders: FuturesOrder[]; unprotected: string[];
      markets: Record<string, { mark: string; funding_rate: string; next_funding: string | null; tick_size: string; step_size: string;
        min_qty: string; min_notional: string }>;
      trades: FuturesTrade[];
      summary: { count: number; closed: number; open: number; wins: number; losses: number; win_rate: string | null;
        net_pnl: string; fees: string; funding: string; today_net: string; avg_win: string | null; avg_loss: string | null };
      requests: FuturesRequest[]; can_trade: boolean; max_leverage: number;
    };
export type FuturesRequest = {
  id: number; kind: "OPEN" | "CLOSE" | "MOVE_STOP"; symbol: string; side: "LONG" | "SHORT" | null; stop_price: string | null;
  take_profit: string | null; leverage: number | null; qty: string | null; risk_usdt: string | null; actor: string;
  requested_at: string; status: "PENDING" | "SENT" | "DONE" | "REFUSED" | "FAILED" | "EXPIRED"; handled_at: string | null; outcome: string | null;
};
export type FuturesPlan = {
  ok: boolean; refusals: string[]; notes: string[]; qty: string; ref_price: string; stop_price: string; take_profit: string | null;
  leverage: number; risk_usdt: string; risk_pct: string; risk_budget: string; notional: string; margin: string; liq_estimate: string | null;
};

// ---- backtest runs of saved draft revisions (docs/backtest-runs-plan.md) ----
export type RunStatus = "queued" | "running" | "succeeded" | "failed";
export type RunSummary = {
  final_equity: number; net_return: number; cagr: number | null; sharpe: number | null; sortino: number | null;
  max_drawdown: number; max_drawdown_hourly: number; longest_underwater_days: number;
  trades_closed: number; trades_open: number; win_rate: number | null; profit_factor: number | null; avg_trade_return: number | null;
  exposure: number | null; fees: number; halts: number; stops: number; days: number;
  buy_and_hold: { final_equity: number; net_return: number; max_drawdown: number; sharpe: number | null };
};
export type BacktestRunItem = {
  run_id: string; profile_id: string; revision: number; status: RunStatus; created_at: string; started_at: string | null; finished_at: string | null;
  attempts: number; error: string | null; summary: RunSummary | null; name: string; start_utc: string; end_utc: string; initial_cash: number; cost_model_id: string;
};
export type RiskPolicy = { id: string; halt_drawdown: number; resume: "never" | "fresh_signal"; cooldown_days: number };
export type RunEvent = { kind: "halt"; at: string; drawdown: number; equity: number; peak: number; sold_at?: string; sell_price?: number; drawdown_at_sell?: number; resumed_at?: string };
export type BacktestRunDetail = BacktestRunItem & {
  spec: { recipe: DraftRecipe; profile_hash: string; load_start_utc: string; risk_policy_id: string; dataset_id: string; engine_version: string };
  spec_hash: string; engine_version: string; git_commit: string | null; dataset_hash: string | null; result_checksum: string | null; created_by: string;
  events?: RunEvent[]; limits?: string[]; skipped_count?: number; trade_count?: number;
  data?: { dataset_id: string; dataset_hash: string; files: { month: string; sha256: string }[]; gaps: { from: string; hours: number }[] };
};
export type RunTrade = {
  n: number; entry_decided_at: string; entry_at: string; entry_price: number; qty: number; weight: number; size_limit: string;
  stop_initial: number; stop_last: number; risk_usdt: number; exit_decided_at: string | null; exit_at: string | null; exit_price: number | null;
  exit_reason: "exit_signal" | "stop" | "stop_gap" | "halt" | "open_at_end"; fees: number; pnl: number; ret: number; open: boolean;
};
export type RunTrades = { total: number; offset: number; items: RunTrade[]; skipped: { decided_at: string; reason: string }[] };
export type RunEquity = { points: { day: string; strategy: number; buy_and_hold: number; strategy_drawdown: number; buy_and_hold_drawdown: number }[] };
export type RunOptions = {
  dataset_id: string; data_from: string; latest_end: string; engine_version: string; can_run: boolean;
  cost_models: { id: string; fee_rate: number; slippage: number; stop_slippage: number }[];
  risk_policies: RiskPolicy[];
};

// ---- paper books opened from a backtest run (docs/paper-runs-plan.md) ----
export type PaperStatus = "running" | "stopped" | "diverged";
export type PaperState = { at: string; cash: number; qty: number; stop: number | null; close: number; equity: number; peak: number; halted: boolean; pending: string | null; fees: number };
export type PaperItem = {
  paper_id: string; name: string; source_run_id: string; profile_id: string; revision: number; status: PaperStatus; created_at: string; start_at: string;
  initial_cash: number; last_end: string | null; last_step_at: string | null; last_error: string | null; stopped_at: string | null; stop_reason: string | null;
  state: PaperState | null; summary: RunSummary | null; cost_model_id: string; recipe_name: string;
};
export type PaperDetail = PaperItem & {
  spec: { recipe: DraftRecipe; profile_hash: string; load_start_utc: string; risk_policy_id: string; dataset_id: string; engine_version: string };
  spec_hash: string; engine_version: string; can_run: boolean;
};
export type PaperDecision = { at: string; entry_w: number; exit_w: number; filter_ok: boolean; action: "buy" | "sell" | "skip" | "none"; reason: string };
export type PaperFill = { side: "buy" | "sell"; price: number; qty: number; fee: number; reason: string; decided_at: string | null; cash_after: number; stop?: number };
export type PaperEvent =
  | { key: string; kind: "decision"; at: string; recorded_at: string; payload: PaperDecision }
  | { key: string; kind: "buy" | "sell"; at: string; recorded_at: string; payload: PaperFill }
  | { key: string; kind: "skip"; at: string; recorded_at: string; payload: { decided_at: string; reason: string } }
  | { key: string; kind: "halt"; at: string; recorded_at: string; payload: RunEvent | { kind: "resume"; at: string; halted_at: string } };
export type PaperDaily = { points: { day: string; cash: number; qty: number; close: number | null; equity: number; buy_and_hold: number }[] };
export type PaperCompareDay = {
  day: string; cause: "identical" | "price_data" | "unexplained"; bars_differ_to_date: number;
  bars: { hours: number; missing_in_paper: number; missing_in_archive: number; differ: number; max_abs_diff: number | null };
  seen_lag_seconds: { max: number | null; mean: number | null; late: number };
  events: { paper: number; replay: number; differ: string[] };
  equity: { paper: number | null; replay: number | null; gap: number | null };
  cash_btc: { paper: [number, number] | null; replay: [number, number] | null };
  fees_to_date: { paper: number; replay: number };
};

export type PriceAlertStatus = "active" | "triggered" | "cancelled";
export type PriceAlert = {
  id: number; symbol: string; direction: "above" | "below"; target: string; note: string; created_by: string; created_at: string;
  status: PriceAlertStatus; triggered_at: string | null; trigger_price: string | null; notified_at: string | null;
  notify_error: string | null; cancelled_at: string | null;
};
export type PriceAlertWatcher = { host: string; started_at: string; seen_at: string; prices: Record<string, string>; price_at: string | null; last_error: string | null; stale: boolean };
export type PriceAlerts = { available: boolean; can_edit: boolean; max_active: number; watcher: PriceAlertWatcher | null; alerts: PriceAlert[] };
