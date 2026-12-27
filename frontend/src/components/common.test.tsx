import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fmtBytes, fmtTime, HotspotTable, unitText } from "./common";

describe("shared formatting", () => {
  it.each([[null, "n/a"], [undefined, "n/a"], [2 * 1024 * 1024, "2.0 MB"], [3 * 1024 ** 3, "3.00 GB"]])(
    "formats %s bytes", (input, expected) => expect(fmtBytes(input)).toBe(expected));

  it("does not invent a time", () => expect(fmtTime(null)).toBe("n/a"));

  it("names the measurement in units", () => {
    expect(unitText("cpu", "cpu")).toContain("CPU");
    expect(unitText("async", "wall")).toContain("wall-clock");
  });
});

describe("<HotspotTable>", () => {
  it("has an empty state", () => {
    render(<HotspotTable rows={[]} />);
    expect(screen.getByText("No hotspots yet.")).toBeTruthy();
  });

  it("lists functions with their share", () => {
    render(<HotspotTable rows={[{ label: "f", name: "f", location: "a.py:1", self: 1200, inclusive: 1500,
                                  self_pct: 80, inclusive_pct: 100 }]} />);
    expect(screen.getByText("a.py:1")).toBeTruthy();
    expect(screen.getByText("80%")).toBeTruthy();
  });
});
