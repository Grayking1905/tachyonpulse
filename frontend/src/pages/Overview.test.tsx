import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { useProfiling } from "../hooks/useProfiling";
import Overview from "./Overview";

vi.mock("../hooks/useProfiling", () => ({ useProfiling: vi.fn(), isRunning: () => false }));

afterEach(() => { vi.restoreAllMocks(); });

const row = {
  pid: 123, mode: "async", captured_at: "2026-12-21T10:00:00Z", total_samples: 75,
  requests: 120, latency_p99_ms: 52.14, throughput_rps: 20, alert_count: 0, synthetic: 0
};

it("pairs the same process and opens the requested stored profile", async () => {
  const openProfile = vi.fn();
  const shown = {
    ...row, profile_id:"p2", session_id:"s2", requested_sampling_rate_hz:1000,
    alerts:[], blocker_detection:{available:true}, metrics:{cpu_percent:20, rss_bytes:2097152},
    hotspots:[{name:"work",self:25},{name:"work",self:50}]
  };
  vi.mocked(useProfiling).mockReturnValue({ shown, viewing:shown, openProfile } as unknown as ReturnType<typeof useProfiling>);
  vi.spyOn(api, "get").mockResolvedValue({sessions:[
    {...row,id:"other",profile_id:"p3",pid:42,label:"Non-blocking service"},
    {...row,id:"s2",profile_id:"p2",label:"Blocking service"},
    {...row,id:"s1",profile_id:"p1",label:"Non-blocking service"},
  ]});
  render(<MemoryRouter><Overview/></MemoryRouter>);
  expect((await screen.findByText("Compare example")).getAttribute("href")).toBe("/diff?base=p1&current=p2");
  expect(screen.getByText("100.0%")).toBeTruthy();
  expect(screen.getByText("2.0 MB")).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"Blocking service"}));
  expect(openProfile).toHaveBeenCalledWith("p2");
});

it("offers a first capture with an empty history", async () => {
  vi.mocked(useProfiling).mockReturnValue({shown:null} as ReturnType<typeof useProfiling>);
  vi.spyOn(api, "get").mockResolvedValue({sessions:[]});
  render(<MemoryRouter><Overview/></MemoryRouter>);
  expect(await screen.findByText("Start your first capture")).toBeTruthy();
  expect(screen.queryByText("Compare example")).toBeNull();
});
