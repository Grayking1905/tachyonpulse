import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { FoldedParseError, frameName, parseFolded } from "../components/folded";
import FoldedProfile from "./FoldedProfile";

const calls: { data?: unknown; search: string[]; cleared: number } = { search: [], cleared: 0 };
vi.mock("d3-flame-graph", () => {
  const chart = Object.assign((selection: { datum: () => unknown }) => { calls.data = selection.datum(); }, {
    search: (t: string) => calls.search.push(t), clear: () => { calls.cleared++; }, resetZoom: () => {}, destroy: () => {},
  });
  for (const m of ["width", "cellHeight", "minFrameSize", "transitionDuration", "sort", "selfValue", "title", "setSearchMatch", "tooltip"]) {
    (chart as unknown as Record<string, unknown>)[m] = () => chart;
  }
  const tip = { text: () => tip };
  return { default: () => chart, tooltip: { defaultFlamegraphTooltip: () => tip } };
});
vi.mock("../hooks/useProfiling", () => ({ useProfiling: () => ({ session: null }) }));

const TACHYON = "tid:1;<task>:Task-7:0;app.py:handler:10;app.py:work:20 30\ntid:1;app.py:main:1 10\n";

describe("parseFolded", () => {
  it("builds an inclusive tree from Tachyon output and drops thread markers", () => {
    const p = parseFolded(TACHYON);
    expect(p.total).toBe(40);
    expect(p.stacks).toBe(2);
    const task = p.root.children.find((c) => c.name === "<task>")!;
    expect(task.value).toBe(30);
    expect(task.children[0].name).toBe("handler (app.py:10)");
  });

  it("accepts plain folded text and merges shared prefixes", () => {
    const p = parseFolded("a;b 2\na;c 3\na;b 1\n");
    expect(p.root.children).toHaveLength(1);
    expect(p.root.children[0].children.map((c) => [c.name, c.value])).toEqual([["b", 3], ["c", 3]]);
  });

  it.each([["a;b", "Line 1"], ["a;b x", "Line 1"], ["ok 1\n;; 2", "Line 2"], ["", "empty"]])("rejects %j", (text, msg) => {
    expect(() => parseFolded(text)).toThrow(FoldedParseError);
    expect(() => parseFolded(text)).toThrow(msg);
  });

  it("caps the tree size", () => {
    expect(() => parseFolded("a;b;c;d 1", 3)).toThrow("more than 3");
  });

  it("keeps names that only look like file:func:line", () => {
    expect(frameName("tid:4")).toBeNull();
    expect(frameName("C:func:1")).toBe("C:func:1");
    expect(frameName("views.py:index:7")).toBe("index (views.py:7)");
  });
});

describe("<FoldedProfile>", () => {
  beforeEach(() => {
    calls.data = undefined; calls.search = []; calls.cleared = 0;
    vi.spyOn(api, "get").mockResolvedValue({ profiles: [{ id: "prof_1", name: "Commit A", sequence: 1, mode: "cpu" }] });
  });
  afterEach(() => vi.restoreAllMocks());

  it("draws a stored profile with d3-flame-graph and searches it", async () => {
    const text = vi.spyOn(api, "text").mockResolvedValue(TACHYON);
    render(<MemoryRouter><FoldedProfile /></MemoryRouter>);
    await screen.findByText(/Commit A/);
    fireEvent.change(screen.getByRole("combobox", { name: /Stored profile/ }), { target: { value: "prof_1" } });
    await waitFor(() => expect(calls.data).toBeTruthy());
    expect(text).toHaveBeenCalledWith("/api/profiles/prof_1/folded");
    expect((calls.data as { value: number }).value).toBe(40);
    fireEvent.change(screen.getByRole("searchbox", { name: "Search frames" }), { target: { value: "work" } });
    await waitFor(() => expect(calls.search).toContain("work"));
  });

  it("saves pasted text for comparison", async () => {
    const post = vi.spyOn(api, "post").mockResolvedValue({ profile_id: "prof_2" });
    render(<MemoryRouter><FoldedProfile /></MemoryRouter>);
    fireEvent.change(screen.getByRole("textbox", { name: "Folded text" }), { target: { value: "main;slow 9\n" } });
    fireEvent.click(screen.getByRole("button", { name: "Draw" }));
    fireEvent.change(await screen.findByRole("textbox", { name: "Name" }), { target: { value: "Commit B" } });
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/profiles/import",
      { name: "Commit B", mode: "cpu", rate_hz: 1000, duration_seconds: 10, folded: "main;slow 9\n" }));
    expect((await screen.findByRole("link", { name: /Compare it/ })).getAttribute("href")).toBe("/diff?current=prof_2");
  });

  it("shows a parse error", async () => {
    render(<MemoryRouter><FoldedProfile /></MemoryRouter>);
    fireEvent.change(screen.getByRole("textbox", { name: "Folded text" }), { target: { value: "garbage" } });
    fireEvent.click(screen.getByRole("button", { name: "Draw" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Line 1");
  });
});
