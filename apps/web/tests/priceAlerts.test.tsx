import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { PriceAlerts as Alerts } from "../src/api";
import { PriceAlerts, alreadyReached } from "../src/alerts/PriceAlerts";

let reply: Alerts;
const posts: { path: string; body: Record<string, unknown> }[] = [];
vi.mock("../src/api", () => ({
  supabase: null,
  apiGet: async () => reply,
  apiPost: async (path: string, body: Record<string, unknown>) => { posts.push({ path, body }); return { id: 7 }; },
}));
vi.mock("../src/liveTicker", () => ({ useLiveTicker: () => ({ status: "live", price: "97123.45000000", open24h: null, at: 1 }) }));
afterEach(() => { cleanup(); posts.length = 0; });

const BASE: Alerts = {
  available: true, can_edit: true, max_active: 50,
  watcher: { host: "vm", started_at: "2027-01-02T10:00:00+00:00", seen_at: "2027-01-02T11:00:00+00:00", prices: { BTCUSDT: "97100" }, price_at: null, last_error: null, stale: false },
  alerts: [
    { id: 2, symbol: "BTCUSDT", direction: "above", target: "100000", note: "แนวต้าน", created_by: "web:x", created_at: "2027-01-02T10:00:00+00:00",
      status: "active", triggered_at: null, trigger_price: null, notified_at: null, notify_error: null, cancelled_at: null },
    { id: 1, symbol: "BTCUSDT", direction: "below", target: "95000", note: "", created_by: "web:x", created_at: "2027-01-01T10:00:00+00:00",
      status: "triggered", triggered_at: "2027-01-01T12:00:00+00:00", trigger_price: "94990.1", notified_at: "2027-01-01T12:00:01+00:00", notify_error: null, cancelled_at: null },
  ],
};

const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><PriceAlerts /></QueryClientProvider>);

test("alreadyReached compares the live price with the target", () => {
  expect(alreadyReached("above", "97000", "97123")).toBe(true);
  expect(alreadyReached("above", "98000", "97123")).toBe(false);
  expect(alreadyReached("below", "98000", "97123")).toBe(true);
  expect(alreadyReached("below", "", "97123")).toBe(false);
});

test("lists active alerts, history and adds a new one", async () => {
  reply = BASE;
  show();
  expect(await screen.findByText(/ขึ้นแตะ ≥ 100,000/)).toBeTruthy();
  expect(screen.getByText(/ตัวเฝ้าราคาทำงานอยู่/)).toBeTruthy();
  expect(screen.getByText(/97,123.45/)).toBeTruthy();
  fireEvent.click(screen.getByText("ประวัติ (1)"));
  expect(screen.getByText(/ส่ง Telegram แล้ว/)).toBeTruthy();
  fireEvent.click(screen.getByText("ลงแตะ ≤"));
  fireEvent.change(screen.getByLabelText("ราคาเป้าหมาย"), { target: { value: "98,000" } });
  expect(screen.getByTestId("fire-now")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("ราคาเป้าหมาย"), { target: { value: "90000" } });
  expect(screen.queryByTestId("fire-now")).toBeNull();
  fireEvent.change(screen.getByLabelText("บันทึกช่วยจำ"), { target: { value: " แนวรับ " } });
  fireEvent.click(screen.getByText("+ เพิ่มแจ้งเตือน"));
  expect(await screen.findByText(/ตั้งแจ้งเตือน #7 แล้ว/)).toBeTruthy();
  expect(posts[0]).toEqual({ path: "/api/v1/price-alerts", body: { symbol: "BTCUSDT", direction: "below", target: "90000", note: "แนวรับ" } });
});

test("cancel posts to the alert and viewers cannot edit", async () => {
  reply = BASE;
  show();
  fireEvent.click(await screen.findByText("ลบ"));
  await vi.waitFor(() => expect(posts[0]?.path).toBe("/api/v1/price-alerts/2/cancel"));
  cleanup();
  reply = { ...BASE, can_edit: false, watcher: null };
  show();
  expect(await screen.findByText(/ยังไม่เริ่ม/)).toBeTruthy();
  expect(screen.queryByText("ลบ")).toBeNull();
  expect((screen.getByText("+ เพิ่มแจ้งเตือน") as HTMLButtonElement).disabled).toBe(true);
});
