import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { BacktestRuns } from "../src/BacktestRuns";

const recipe = { schema_version: "bot-recipe-draft-v1", status: "draft", name: "SMA daily", instrument: "BTCUSDT_SPOT", timeframe: "1d", setup_mode: "custom",
  preset_profile: null, preset_strategy_versions: {}, entry: { number: 7, version: "1.0", timeframe: "1d", params: { sma: 100 } }, trend_filter: null,
  stop_loss: { kind: "fixed_percent", percent: 10, atr_period: null, atr_multiple: null }, exit_kind: "entry_signal", exit_rule: null,
  risk_per_trade_percent: 2, max_exposure_percent: 100, notes: "" };
const draft = (revision: number) => ({ profile_id: "d1", revision, profile: recipe, saved_at: "2026-12-19T00:00:00Z", saved_by: "u", hash: `${revision}`.repeat(64), execution_supported: false });
const summary = { final_equity: 12516.75, net_return: 0.251675, cagr: 0.0577, sharpe: 0.668, sortino: 0.531, max_drawdown: 0.1167, max_drawdown_hourly: 0.12,
  longest_underwater_days: 324, trades_closed: 29, trades_open: 0, win_rate: 0.2069, profit_factor: 2.33, avg_trade_return: 0.044, exposure: 0.53, fees: 131.5,
  halts: 0, stops: 3, days: 1461, buy_and_hold: { final_equity: 18941.79, net_return: 0.894, max_drawdown: 0.669, sharpe: 0.567 } };
const item = { run_id: "r1", profile_id: "d1", revision: 2, status: "succeeded", created_at: "2026-12-19T10:00:00Z", started_at: "2026-12-19T10:00:01Z",
  finished_at: "2026-12-19T10:00:40Z", attempts: 1, error: null, summary, name: "SMA daily", start_utc: "2022-01-01T00:00:00+00:00", end_utc: "2026-01-01T00:00:00+00:00",
  initial_cash: 10000, cost_model_id: "spot-base-v1" };
const mock = vi.hoisted(() => ({ post: vi.fn(), canRun: true, runs: [] as unknown[] }));
vi.mock("../src/api", () => ({
  apiPost: (...args: unknown[]) => mock.post(...args),
  apiGet: async (path: string) => {
    if (path === "/api/v1/backtest-runs/options") return { dataset_id: "binance-spot-btcusdt-1h-v1", data_from: "2017-08-17", latest_end: "2026-01-01", engine_version: "spot-bt-v1",
      can_run: mock.canRun, cost_models: [{ id: "spot-base-v1", fee_rate: 0.001, slippage: 0.0002, stop_slippage: 0.0005 }], risk_policies: [
      { id: "halt25-v1", halt_drawdown: 0.25, resume: "never", cooldown_days: 0 }, { id: "halt25-resume7-v1", halt_drawdown: 0.25, resume: "fresh_signal", cooldown_days: 7 }] };
    if (path === "/api/v1/backtest-runs") return { items: mock.runs, can_run: mock.canRun };
    if (path === "/api/v1/paper-runs?source_run_id=r1") return { items: [], can_run: mock.canRun };
    if (path === "/api/v1/bot-profile-drafts") return { items: [draft(2)], can_edit: true };
    if (path === "/api/v1/bot-profile-drafts/d1/revisions") return { items: [draft(2), draft(1)] };
    if (path === "/api/v1/backtest-runs/r1") return { ...item, spec: { recipe, profile_hash: "2".repeat(64), load_start_utc: "2021-08-15T00:00:00+00:00", risk_policy_id: "halt25-v1",
      dataset_id: "binance-spot-btcusdt-1h-v1", engine_version: "spot-bt-v1" }, spec_hash: "a".repeat(64), engine_version: "spot-bt-v1", git_commit: "abc1234", dataset_hash: "b".repeat(64),
      result_checksum: "c".repeat(64), created_by: "u", events: [], limits: ["ข้อจำกัด 1"], skipped_count: 1, trade_count: 1,
      data: { dataset_id: "x", dataset_hash: "b".repeat(64), files: [{ month: "2021-08", sha256: "d" }], gaps: [{ from: "2023-03-24T13:00:00+00:00", hours: 1 }] } };
    if (path === "/api/v1/backtest-runs/r1/equity") return { points: [
      { day: "2022-01-01", strategy: 10000, buy_and_hold: 10000, strategy_drawdown: 0, buy_and_hold_drawdown: 0 },
      { day: "2022-01-02", strategy: 10100, buy_and_hold: 9900, strategy_drawdown: 0, buy_and_hold_drawdown: 0.01 }] };
    if (path.startsWith("/api/v1/backtest-runs/r1/trades")) return { total: 1, offset: 0, skipped: [{ decided_at: "2022-02-01T00:00:00Z", reason: "trend filter is off" }], items: [
      { n: 1, entry_decided_at: "2022-03-23T00:00:00Z", entry_at: "2022-03-23T00:00:00Z", entry_price: 42372.6, qty: 0.04611, weight: 1, size_limit: "risk", stop_initial: 38135.34,
        stop_last: 38135.34, risk_usdt: 199.97, exit_decided_at: null, exit_at: "2022-04-12T03:00:00Z", exit_price: 38116.27, exit_reason: "stop", fees: 3.78, pnl: -199.5, ret: -0.1 }] };
    throw new Error(path);
  },
}));
beforeEach(() => { mock.canRun = true; mock.runs = [item]; mock.post.mockReset().mockResolvedValue({ run_id: "r9", status: "queued", created: true }); window.location.hash = "#backtest"; });
afterEach(cleanup);
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><BacktestRuns /></QueryClientProvider>);

test("picks a draft revision, confirms the frozen values, queues the run and opens it", async () => {
  window.location.hash = "#backtest/draft/d1";
  show();
  const rev = await screen.findByLabelText("เวอร์ชัน (revision)");
  await waitFor(() => expect(screen.getByRole("option", { name: /เวอร์ชัน 1/ })).toBeTruthy());
  fireEvent.change(rev, { target: { value: "1" } });
  fireEvent.change(screen.getByLabelText("วันเริ่ม (UTC)"), { target: { value: "2023-01-01" } });
  expect(screen.getByText(/hash 111111111111/)).toBeTruthy();
  expect(screen.getByText(/แล้วหยุดจนจบ \(halt25-v1\) · BTCUSDT/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText("เมื่อเกิด HALT"), { target: { value: "halt25-resume7-v1" } });
  expect(screen.getByText(/แล้วพัก 7 วัน กลับมาซื้อเมื่อมีสัญญาณเข้าใหม่ \(halt25-resume7-v1\) · BTCUSDT/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "ตรวจค่าแล้วรัน Backtest" }));
  fireEvent.click(await screen.findByRole("button", { name: "รัน Backtest" }));
  await waitFor(() => expect(mock.post).toHaveBeenCalled());
  const [path, body] = mock.post.mock.calls[0];
  expect(path).toBe("/api/v1/backtest-runs");
  expect(body).toMatchObject({ profile_id: "d1", revision: 1, profile_hash: "1".repeat(64), start_utc: "2023-01-01T00:00:00Z", end_utc: "2026-01-01T00:00:00Z", initial_cash: 10000,
    risk_policy_id: "halt25-resume7-v1" });
  expect(body.request_id).toBeTruthy();
  await waitFor(() => expect(window.location.hash).toBe("#backtest/run/r9"));
});

test("an end date past the C2 guard cannot be submitted, and viewers cannot run", async () => {
  show();
  const end = await screen.findByLabelText(/^วันสิ้นสุด/);
  await screen.findByText(/hash 222222222222/);
  fireEvent.change(end, { target: { value: "2026-03-01" } });
  expect(screen.getByRole("alert").textContent).toContain("2026-01-01");
  expect((screen.getByRole("button", { name: "ตรวจค่าแล้วรัน Backtest" }) as HTMLButtonElement).disabled).toBe(true);
  cleanup(); mock.canRun = false; show();
  expect(await screen.findByText(/ต้องใช้สิทธิ์ Operator/)).toBeTruthy();
});

test("history links to a stored result that shows metrics, trades with reasons and the frozen inputs", async () => {
  show();
  expect((await screen.findAllByTestId("run-row")).length).toBe(1);
  window.location.hash = "#backtest/run/r1";
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  expect(await screen.findByText("B&H 89.4%")).toBeTruthy();
  expect(screen.getByText("25.2%")).toBeTruthy();
  const row = await screen.findByTestId("trade-row");
  expect(row.textContent).toContain("ชน stop");
  expect(row.textContent).toContain("งบเสี่ยง");
  expect(screen.getByText(/ตัวกรองเทรนด์ไม่ผ่าน/)).toBeTruthy();
  expect(screen.getByText(/abc1234/)).toBeTruthy();
  expect(screen.getByText(/2023-03-24T13:00 \(1 ชม.\)/)).toBeTruthy();
});

test("a finished run opens a paper book with the chosen cash and goes to it", async () => {
  mock.post.mockResolvedValue({ paper_id: "p9", status: "running", created: true });
  window.location.hash = "#backtest/run/r1";
  show();
  const cash = await screen.findByLabelText("ทุนตั้งต้น (USDT)");
  fireEvent.change(cash, { target: { value: "5000" } });
  fireEvent.click(screen.getByRole("button", { name: "เปิดพอร์ต Paper" }));
  fireEvent.click(await screen.findByRole("button", { name: "เปิดพอร์ต" }));
  await waitFor(() => expect(mock.post).toHaveBeenCalled());
  const [path, body] = mock.post.mock.calls[0];
  expect(path).toBe("/api/v1/paper-runs");
  expect(body).toMatchObject({ source_run_id: "r1", initial_cash: 5000 });
  expect(body.recipe).toBeUndefined();
  await waitFor(() => expect(window.location.hash).toBe("#backtest/paper/p9"));
});

