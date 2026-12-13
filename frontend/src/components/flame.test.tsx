import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FlameGraph } from "./FlameGraph";
import { diffClass, findByPath, layout, matches, type LNode } from "./flameLayout";

const n = (name: string, value: number, children: LNode[] = [], extra: Partial<LNode> = {}): LNode =>
  ({ label: name, name, location: null, value, children, ...extra });

const tree = n("all", 10, [n("a", 7, [n("b", 4), n("c", 3)]), n("d", 3)]);

describe("flame layout", () => {
  it("allocates width proportional to value and children never overflow", () => {
    const rects = layout(tree, 1000);
    const by = Object.fromEntries(rects.map((r) => [r.node.name, r]));
    expect(by.all.w).toBe(1000);
    expect(by.a.w).toBeCloseTo(700);
    expect(by.d.x).toBeCloseTo(700);
    expect(by.b.x + by.b.w).toBeLessThanOrEqual(by.a.x + by.a.w + 1e-6);
  });

  it("rescales diff children whose widths exceed the parent", () => {
    const wide = n("all", 50, [n("x", 40), n("y", 40)]); // child sum 80 > parent 50
    const rects = layout(wide, 800);
    const total = rects.filter((r) => r.depth === 1).reduce((s, r) => s + r.w, 0);
    expect(total).toBeLessThanOrEqual(800 + 1e-6);
  });

  it("skips sub-pixel frames and respects the rect cap", () => {
    const many = n("all", 1000, Array.from({ length: 500 }, (_, i) => n(`f${i}`, 2)));
    expect(layout(many, 300, [], 1.2).length).toBeLessThan(500);
    expect(layout(many, 100000, [], 0, 50).length).toBe(50);
  });

  it("zooms into a path and finds nodes", () => {
    expect(findByPath(tree, ["a", "b"])?.value).toBe(4);
    expect(findByPath(tree, ["zzz"])).toBeNull();
    const zoomed = layout(findByPath(tree, ["a"])!, 600, ["a"]);
    expect(zoomed[0].w).toBe(600);
  });

  it("matches names and locations case-insensitively", () => {
    expect(matches(n("ParseJSON", 1, [], { location: "app.py:3" }), "json")).toBe(true);
    expect(matches(n("x", 1, [], { location: "App.py:3" }), "app.py")).toBe(true);
    expect(matches(n("x", 1), "")).toBe(false);
  });

  it("buckets signed diff changes with a neutral band", () => {
    expect(diffClass(0.2)).toBe("fg-flat");
    expect(diffClass(12)).toBe("fg-up-3");
    expect(diffClass(-4)).toBe("fg-down-2");
  });
});

describe("<FlameGraph>", () => {
  it("renders an accessible chart with one group per visible frame", () => {
    const { container, getByRole } = render(<FlameGraph root={tree} />);
    expect(getByRole("img", { name: /flame graph/i })).toBeTruthy();
    expect(container.querySelectorAll("g.node").length).toBe(5);
  });

  it("shows an explicit empty state instead of a blank chart", () => {
    const { getByText } = render(<FlameGraph root={null} />);
    expect(getByText(/no samples to display/i)).toBeTruthy();
  });

  it("highlights search matches and dims the rest", () => {
    const { container } = render(<FlameGraph root={tree} search="b" />);
    expect(container.querySelectorAll("rect.fg-match").length).toBe(1);
    expect(container.querySelectorAll("rect.fg-dim").length).toBe(4);
  });

  it("colours diff nodes by signed change", () => {
    const d = n("all", 10, [n("up", 6, [], { delta_pp: 12 }), n("down", 4, [], { delta_pp: -12 })], { delta_pp: 0 });
    const { container } = render(<FlameGraph root={d} variant="diff" />);
    expect(container.querySelector("rect.fg-up-3")).toBeTruthy();
    expect(container.querySelector("rect.fg-down-3")).toBeTruthy();
  });
});
