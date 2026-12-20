import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { PaperList, PaperView } from "../src/PaperRuns";

const recipe = { schema_version: "bot-recipe-draft-v1", status: "draft", name: "SMA daily", instrument: "BTCUSDT_SPOT", timeframe: "1d", setup_mode: "custom",
  preset_profile: null, preset_strategy_versions: {}, entry: { number: 7, version: "1.0", timeframe: "1d", params: { sma: 100 } }, trend_filter: null,
  stop_loss: { kind: "fixed_percent", percent: 10, atr_period: null, atr_multiple: null }, exit_kind: "entry_signal", exit_rule: null,
  risk_per_trade_percent: 2, max_exposure_percent: 100, notes: "" };
const summary = { final_equity: 10120, net_return: 0.012, cagr: null, sharpe: null, sortino: null, max_drawdown: 0.02, max_drawdown_hourly: 0.02,
  longest_underwater_days: 1, trades_closed: 0, trades_open: 1, win_rate: null, profit_factor: null, avg_trade_return: null, exposure: 0.5, fees: 10,
  halts: 0, stops: 0, days: 3, buy_and_hold: { final_equity: 10300, net_return: 0.03, max_drawdown: 0.04, sharpe: null } };
const book = { paper_id: "p1", name: "SMA daily r2", source_run_id: "r1", profile_id: "d1", revision: 2, status: "running", created_at: "2026-12-19T18:00:00Z",
  start_at: "2026-12-20T00:00:00+00:00", initial_cash: 10000, last_end: "2026-12-23T05:00:00+00:00", last_step_at: "2026-12-23T05:01:10+00:00", last_error: null,
  stopped_at: null, stop_reason: null, state: { at: "2026-12-23T05:00:00Z", cash: 5000, qty: 0.05, stop: 90000, close: 102400, equity: 10120, peak: 10200, halted: false, pending: null, fees: 10 },
  summary, cost_model_id: "spot-base-v1", recipe_name: "SMA daily" };
const mock = vi.hoisted(() => ({ post: vi.fn(), book: {} as Record<string, unknown> }));
vi.mock("../src/api", () => ({
  apiPost: (...args: unknown[]) => mock.post(...args),
  apiGet: async (path: string) => {
    if (path === "/api/v1/paper-runs") return { items: [mock.book], can_run: true };
    if (path === "/api/v1/paper-runs/p1") return { ...mock.book, spec: { recipe, profile_hash: "2".repeat(64), load_start_utc: "2026-08-20T00:00:00+00:00", risk_policy_id: "halt25-v1",
      dataset_id: "binance-spot-btcusdt-1h-live-v1", engine_version: "spot-bt-v1" }, spec_hash: "a".repeat(64), engine_version: "spot-bt-v1", can_run: true };
    if (path === "/api/v1/paper-runs/p1/daily") return { points: [
      { day: "2026-12-20", cash: 10000, qty: 0, close: 100000, equity: 10000, buy_and_hold: 9990 },
      { day: "2026-12-21", cash: 5000, qty: 0.05, close: 101000, equity: 10050, buy_and_hold: 10090 }] };
    if (path.startsWith("/api/v1/paper-runs/p1/events")) return { items: [
      { key: "buy:2026-12-21T00:00:00Z", kind: "buy", at: "2026-12-21T00:00:00+00:00", recorded_at: "2026-12-21T01:00:40+00:00",
        payload: { side: "buy", price: 100020, qty: 0.05, fee: 5, reason: "entry_signal", decided_at: "2026-12-21T00:00:00Z", cash_after: 4994, stop: 90018 } },
      { key: "decision:2026-12-21T00:00:00Z", kind: "decision", at: "2026-12-21T00:00:00+00:00", recorded_at: "2026-12-21T01:00:40+00:00",
        payload: { at: "2026-12-21T00:00:00Z", entry_w: 1, exit_w: 1, filter_ok: true, action: "buy", reason: "" } },
      { key: "decision:2026-12-20T00:00:00Z", kind: "decision", at: "2026-12-20T00:00:00+00:00", recorded_at: "2026-12-20T01:00:40+00:00",
        payload: { at: "2026-12-20T00:00:00Z", entry_w: 0, exit_w: 0, filter_ok: true, action: "none", reason: "no position; entry weight did not rise" } }] };
    if (path === "/api/v1/paper-runs/p1/compare") return { days: [
      { day: "2026-12-20", cause: "identical", bars_differ_to_date: 0, bars: { hours: 24, missing_in_paper: 0, missing_in_archive: 0, differ: 0, max_abs_diff: 0 },
        seen_lag_seconds: { max: 41, mean: 38, late: 0 }, events: { paper: 1, replay: 1, differ: [] }, equity: { paper: 10000, replay: 10000, gap: 0 },
        cash_btc: { paper: [10000, 0], replay: [10000, 0] }, fees_to_date: { paper: 0, replay: 0 } },
      { day: "2026-12-21", cause: "price_data", bars_differ_to_date: 1, bars: { hours: 24, missing_in_paper: 0, missing_in_archive: 0, differ: 1, max_abs_diff: 0.01 },
        seen_lag_seconds: { max: 400, mean: 60, late: 1 }, events: { paper: 2, replay: 2, differ: ["buy:2026-12-21T00:00:00Z"] }, equity: { paper: 10050, replay: 10049.5, gap: 0.5 },
        cash_btc: { paper: [5000, 0.05], replay: [5000.5, 0.05] }, fees_to_date: { paper: 5, replay: 5 } }] };
    throw new Error(path);
  },
}));
beforeEach(() => { mock.book = { ...book }; mock.post.mockReset().mockResolvedValue({ paper_id: "p1", status: "stopped", changed: true }); });
afterEach(cleanup);
const wrap = (node: React.ReactNode) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>);

test("the list shows each book's status, value and return", async () => {
  wrap(<PaperList />);
  const row = await screen.findByTestId("paper-row");
  expect(row.textContent).toContain("SMA daily r2");
  expect(row.textContent).toContain("กำลังรัน");
  expect(row.textContent).toContain("10,120.00");
  expect(row.textContent).toContain("1.2%");
});

test("a book shows its state, decisions with reasons, simulated fills and the replay comparison", async () => {
  wrap(<PaperView paperId="p1" />);
  expect(await screen.findByText("5,000.00 USDT")).toBeTruthy();
  expect(screen.getByText("0.05000")).toBeTruthy();
  const events = await screen.findAllByTestId("paper-event");
  expect(events.map((e) => e.textContent).join(" ")).toContain("ไม่มีสถานะ สัญญาณเข้ายังไม่เพิ่ม");
  expect(events[0].textContent).toContain("ซื้อ (จำลอง)");
  expect(events[0].textContent).toContain("สัญญาณเข้า");
  const rows = await screen.findAllByTestId("compare-row");
  expect(rows[0].textContent).toContain("ตรงกัน");
  expect(rows[1].textContent).toContain("ต่างเพราะข้อมูลราคา");
  expect(rows[1].textContent).toContain("ช้า 1 แท่ง");
});

test("stopping asks first and then posts the stop", async () => {
  wrap(<PaperView paperId="p1" />);
  fireEvent.click(await screen.findByRole("button", { name: "หยุดพอร์ตนี้" }));
  fireEvent.click(await screen.findByRole("button", { name: "หยุดพอร์ต" }));
  await waitFor(() => expect(mock.post).toHaveBeenCalledWith("/api/v1/paper-runs/p1/stop", { reason: "หยุดจากหน้าเว็บ" }));
});

test("a diverged book says why it stopped and offers no stop button", async () => {
  mock.book = { ...book, status: "diverged", stopped_at: "2026-12-22T01:00:00Z", stop_reason: "ยอดไม่ตรง" };
  wrap(<PaperView paperId="p1" />);
  expect(await screen.findByText(/ผลคำนวณซ้ำไม่ตรง/)).toBeTruthy();
  expect(screen.getByText("ยอดไม่ตรง")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "หยุดพอร์ตนี้" })).toBeNull();
});
