import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import Differential from "./Differential";

vi.mock("../hooks/useProfiling", () => ({ useProfiling: () => ({ session: null }) }));

const profile = (id: string, name: string) => ({ id, name, sequence: 1, mode: "async", total_samples: 10, synthetic: 0 });
const compare = () => screen.getByRole("button", { name: "Compare" }) as HTMLButtonElement;

beforeEach(() => {
  vi.spyOn(api, "get").mockResolvedValue({ profiles: [profile("p1", "before"), profile("p2", "after")] });
});
afterEach(() => vi.restoreAllMocks());

async function open(url = "/diff") {
  render(<MemoryRouter initialEntries={[url]}><Differential /></MemoryRouter>);
  await waitFor(() => expect(screen.getAllByRole("option").length).toBeGreaterThan(2));
}

describe("<Differential>", () => {
  it("needs two different profiles", async () => {
    await open();
    expect(compare().disabled).toBe(true);
    const [base, current] = screen.getAllByRole("combobox");
    fireEvent.change(base, { target: { value: "p1" } });
    fireEvent.change(current, { target: { value: "p1" } });
    expect(compare().disabled).toBe(true);
    expect(screen.getByText("Pick two different profiles.")).toBeTruthy();
    fireEvent.change(current, { target: { value: "p2" } });
    expect(compare().disabled).toBe(false);
  });

  it("takes the pair from the URL and shows the server error", async () => {
    const post = vi.spyOn(api, "post").mockRejectedValue(new ApiError("INCOMPATIBLE_PROFILES", "Modes differ", 409));
    await open("/diff?base=p1&current=p2");
    fireEvent.click(compare());
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Modes differ (INCOMPATIBLE_PROFILES)");
    expect(post).toHaveBeenCalledWith("/api/diff", { baseline_profile_id: "p1", current_profile_id: "p2" });
  });
});
