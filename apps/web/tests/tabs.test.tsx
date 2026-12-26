import { StrictMode } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { sectionOf, TabBar, useHashTab } from "../src/tabs";

afterEach(() => { cleanup(); window.history.replaceState(null, "", "/"); });

function Navigation() {
  const [view, select] = useHashTab();
  const section = sectionOf(view);
  return <><TabBar tab={section} onSelect={select} /><div role="tabpanel" aria-labelledby={`tab-${section}`} data-view={view}>{section}</div></>;
}

function expectSection(name: string, section: string) {
  expect(screen.getByRole("tab", { name }).getAttribute("aria-selected")).toBe("true");
  expect(screen.getAllByRole("tab").filter((tab) => tab.getAttribute("aria-selected") === "true")).toHaveLength(1);
  expect(screen.getByRole("tabpanel").textContent).toBe(section);
}

test("each main tab changes its panel and highlight on the first click, including repeated fast switches", async () => {
  window.history.replaceState(null, "", "#research");
  render(<StrictMode><Navigation /></StrictMode>);
  for (const [name, section] of [["บอท", "bots"], ["เทรดและตลาด", "trade"], ["กลยุทธ์และผลทดสอบ", "research"], ["ภาพรวม", "overview"], ["บอท", "bots"], ["เทรดและตลาด", "trade"], ["บอท", "bots"]]) {
    fireEvent.click(screen.getByRole("tab", { name }));
    expect(window.location.hash).toBe(`#${section}`);
    expectSection(name, section);
  }
  // An older queued browser event must not restore a previous selection.
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange", { oldURL: "http://localhost/#research", newURL: "http://localhost/#trade" })));
  await waitFor(() => expectSection("บอท", "bots"));
});

test("back and forward keep the panel and selected tab in sync", async () => {
  window.history.replaceState(null, "", "#overview");
  render(<Navigation />);
  fireEvent.click(screen.getByRole("tab", { name: "บอท" }));
  fireEvent.click(screen.getByRole("tab", { name: "เทรดและตลาด" }));
  act(() => window.history.back());
  await waitFor(() => expectSection("บอท", "bots"));
  act(() => window.history.forward());
  await waitFor(() => expectSection("เทรดและตลาด", "trade"));
});

test("every older link opens under its new menu, and keyboard navigation still works", async () => {
  window.history.replaceState(null, "", "#asset");
  render(<Navigation />);
  expectSection("เทรดและตลาด", "trade");
  for (const [hash, name, section] of [["worker", "บอท", "bots"], ["system", "บอท", "bots"], ["bot-config", "บอท", "bots"], ["settings", "กลยุทธ์และผลทดสอบ", "research"], ["strategies", "กลยุทธ์และผลทดสอบ", "research"], ["backtest/run/abc", "กลยุทธ์และผลทดสอบ", "research"], ["compare", "กลยุทธ์และผลทดสอบ", "research"], ["spot", "กลยุทธ์และผลทดสอบ", "research"], ["ai", "กลยุทธ์และผลทดสอบ", "research"]]) {
    act(() => { window.location.hash = hash; });
    await waitFor(() => expectSection(name, section));
  }
  fireEvent.keyDown(screen.getByRole("tab", { name: "กลยุทธ์และผลทดสอบ" }), { key: "Home" });
  expectSection("ภาพรวม", "overview");
  expect(document.activeElement).toBe(screen.getByRole("tab", { name: "ภาพรวม" }));
  fireEvent.keyDown(screen.getByRole("tab", { name: "ภาพรวม" }), { key: "ArrowLeft" });
  expectSection("กลยุทธ์และผลทดสอบ", "research");
});
