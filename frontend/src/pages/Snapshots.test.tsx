import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api/client";
import Snapshots from "./Snapshots";

vi.mock("../hooks/useProfiling", () => ({
  useProfiling: () => ({ session: null, openProfile: vi.fn() }),
  isRunning: (s: { status: string } | null) => s?.status === "running",
}));

const session = (id: string, status: string) => ({ id, status, mode: "async", synthetic: true, sequence: 2,
                                                   created_at: "2026-12-01T00:00:00Z", started_at: null });

beforeEach(() => {
  vi.spyOn(api, "get").mockImplementation(async (path: string) =>
    (path.startsWith("/api/sessions?") ? { sessions: [session("sess_done", "completed"), session("sess_live", "running")] }
      : { profiles: [] }) as never);
});
afterEach(() => vi.restoreAllMocks());

it("deletes a finished session after confirmation and cannot delete a running one", async () => {
  const del = vi.spyOn(api, "del").mockResolvedValue(undefined);
  const confirm = vi.spyOn(window, "confirm");
  render(<MemoryRouter><Snapshots /></MemoryRouter>);
  const done = await screen.findByRole("button", { name: "Delete session sess_done" });
  expect((screen.getByRole("button", { name: "Delete session sess_live" }) as HTMLButtonElement).disabled).toBe(true);

  confirm.mockReturnValueOnce(false);
  fireEvent.click(done);
  expect(del).not.toHaveBeenCalled();

  confirm.mockReturnValueOnce(true);
  fireEvent.click(done);
  await waitFor(() => expect(del).toHaveBeenCalledWith("/api/sessions/sess_done"));
});
