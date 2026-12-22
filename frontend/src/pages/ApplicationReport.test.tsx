import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api/client";
import ApplicationReport from "./ApplicationReport";
import { MemoryRouter } from "react-router-dom";

const endpoint = {count:1, errors:0, client_errors:0, p50:10,p95:10,p99:10,maximum:10,
  anomaly:null,samples:0,sampled_ms:0,stack:[],leaf:null,sampled_at:"2026-12-21T12:00:00Z",
  advice:"Review the call",observations:[{ms:10,status:200,captured_at:"2026-12-21T12:00:00Z",stack:[],samples:0}]};
const report = {id:"app_123456789012", created_at:"2026-12-21T12:00:00Z",application:"Test service",
  requests:2,errors:0,p95:1200,uncovered:[],discarded:0,
  endpoints:[{...endpoint,level:"Critical",endpoint:"GET /hang",p95:1200},
    {...endpoint,level:"Normal",endpoint:"GET /fast"}]};

afterEach(()=>vi.restoreAllMocks());

it("loads persisted reports and filters priorities, paths and requests", async()=>{
  vi.spyOn(api,"get").mockResolvedValueOnce({reports:[report]}).mockResolvedValueOnce(report);
  render(<MemoryRouter><ApplicationReport/></MemoryRouter>);
  await screen.findByText("Review the call");
  fireEvent.change(screen.getByLabelText("Filter priority"),{target:{value:"Normal"}});
  expect(screen.getByText("GET /fast")).toBeTruthy();
  fireEvent.click(screen.getByText("Requests (1)"));
  expect(screen.getByText("200")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Filter endpoints"),{target:{value:"nothing"}});
  expect(screen.getByText("No endpoints match the filter")).toBeTruthy();
});

it("downloads the chosen report as HTML", async()=>{
  vi.spyOn(api,"get").mockResolvedValueOnce({reports:[report]}).mockResolvedValueOnce(report);
  const download = vi.spyOn(api,"download").mockResolvedValue(undefined);
  render(<MemoryRouter><ApplicationReport/></MemoryRouter>);
  await screen.findByText("Review the call");
  fireEvent.click(screen.getByText("HTML"));
  expect(download).toHaveBeenCalledWith("/api/reports/app_123456789012?export=html","app_123456789012.html");
});
