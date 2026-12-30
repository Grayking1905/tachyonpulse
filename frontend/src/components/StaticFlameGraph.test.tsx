import { render, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { parseFolded } from "./folded";
import { StaticFlameGraph } from "./StaticFlameGraph";

// Uses the real d3-flame-graph package (no mock).
it("renders a folded profile with d3-flame-graph", async () => {
  const { root } = parseFolded("main;handler;work 30\nmain;idle 10\n");
  const { container, getByRole } = render(<StaticFlameGraph root={root} search="work" />);
  expect(getByRole("img", { name: "Flame graph" })).toBeTruthy();
  await waitFor(() => expect(container.querySelectorAll("svg g rect").length).toBeGreaterThanOrEqual(5));
  // one frame per node: all, main, handler, work, idle
  await waitFor(() => expect(container.querySelector("svg")?.textContent ?? "").toMatch(/handler/), { timeout: 3000 });
});

it("shows an empty state without a profile", () => {
  const { getByText } = render(<StaticFlameGraph root={null} />);
  expect(getByText("No profile loaded")).toBeTruthy();
});
