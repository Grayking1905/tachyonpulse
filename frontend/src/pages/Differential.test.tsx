import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import Differential from "./Differential";

vi.mock("../hooks/useProfiling", () => ({ useProfiling: () => ({ session: null }) }));

const profile = (id: string, name: string) => ({ id, name, sequence: 1, mode: "async", total_samples: 10, synthetic: 0 });
const pastSession = { id: "sess_old", label: "last week", pid: 42, provider: "tachyon", mode: "async",
  created_at: "2026-12-20T10:00:00+00:00", status: "completed" };
const compare = () => screen.getByRole("button", { name: "Compare" }) as HTMLButtonElement;
const select = (name: string) => screen.getByRole("combobox", { name }) as HTMLSelectElement;

let get: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  get = vi.spyOn(api, "get").mockImplementation(async (path: string) => {
    if (path.startsWith("/api/sessions?")) return { sessions: [pastSession] };
    if (path.startsWith("/api/sessions/sess_old/profiles")) return { profiles: [profile("p9", "old window")] };
    return { profiles: [profile("p1", "before"), profile("p2", "after")] };
  });
});
afterEach(() => vi.restoreAllMocks());

async function open(url = "/diff") {
  render(<MemoryRouter initialEntries={[url]}><Differential /></MemoryRouter>);
  await waitFor(() => expect(select("Baseline profile").options.length).toBeGreaterThan(2));
}

describe("<Differential>", () => {
  it("needs two different profiles", async () => {
    await open();
    expect(compare().disabled).toBe(true);
    fireEvent.change(select("Baseline profile"), { target: { value: "p1" } });
    fireEvent.change(select("Current profile"), { target: { value: "p1" } });
    expect(compare().disabled).toBe(true);
    expect(screen.getByText("Pick two different profiles.")).toBeTruthy();
    fireEvent.change(select("Current profile"), { target: { value: "p2" } });
    expect(compare().disabled).toBe(false);
  });

  it("takes the pair from the URL and shows the server error", async () => {
    const post = vi.spyOn(api, "post").mockRejectedValue(new ApiError("INCOMPATIBLE_PROFILES", "Modes differ", 409));
    await open("/diff?base=p1&current=p2");
    fireEvent.click(compare());
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Modes differ (INCOMPATIBLE_PROFILES)");
    expect(post).toHaveBeenCalledWith("/api/diff", { baseline_profile_id: "p1", current_profile_id: "p2" });
  });

  it("compares against a window of any past session", async () => {
    const post = vi.spyOn(api, "post").mockRejectedValue(new ApiError("X", "stop", 409));
    await open();
    fireEvent.change(select("Baseline source"), { target: { value: "sess_old" } });
    await waitFor(() => expect(select("Baseline profile").options.length).toBe(2));
    expect(get).toHaveBeenCalledWith("/api/sessions/sess_old/profiles?limit=500");
    fireEvent.change(select("Baseline profile"), { target: { value: "p9" } });
    fireEvent.change(select("Current profile"), { target: { value: "p2" } });
    fireEvent.click(compare());
    await screen.findByRole("alert");
    expect(post).toHaveBeenCalledWith("/api/diff", { baseline_profile_id: "p9", current_profile_id: "p2" });
  });
});
