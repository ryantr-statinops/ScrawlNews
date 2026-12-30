import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithProviders } from "../test-utils";
import { SourcesPage } from "../routes/sources";
import { TelemetryPage } from "../routes/telemetry";
import { FailuresPage } from "../routes/failures";
import { DAGSTER_UI_URL, OrchestratorPage } from "../routes/orchestrator";

interface MockResponse {
  ok: boolean;
  status: number;
  text: () => Promise<string>;
}

const jsonResponse = (body: unknown, status = 200): MockResponse => ({
  ok: status < 400,
  status,
  text: async () => JSON.stringify(body),
});

const textResponse = (body: string, status = 200): MockResponse => ({
  ok: status < 400,
  status,
  text: async () => body,
});

const emptyPipeline = {
  period: {
    window: "7d",
    timezone: "Asia/Ho_Chi_Minh",
    current: { from: "2026-09-03T00:00:00Z", to: "2026-09-10T00:00:00Z" },
    previous: { from: "2026-08-27T00:00:00Z", to: "2026-09-03T00:00:00Z" },
  },
  kpis: {
    runs: { current: 4, previous: 2, delta: 2, delta_percent: 100 },
    success_rate: { current: 75, previous: 50, delta: 25, delta_percent: 50 },
    throughput: { current: 40, previous: 20, delta: 20, delta_percent: 100 },
    median_duration_seconds: { current: 12, previous: 15, delta: -3, delta_percent: -20 },
    p95_duration_seconds: { current: 24, previous: 30, delta: -6, delta_percent: -20 },
  },
  stages: [],
  errors: [],
  runs: [],
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Ops routes", () => {
  it("renders SourcesPage with header and source catalog", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input) === "/api/sources") {
          return jsonResponse({
            sources: [
              { id: "s1", name: "VnExpress", url: "https://vnexpress.net/rss", category: "news", enabled: 1 },
            ],
          });
        }
        throw new Error(`Unexpected request: ${input}`);
      }),
    );

    renderWithProviders(<SourcesPage />);
    expect(screen.getByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(await screen.findByText("VnExpress")).toBeInTheDocument();
  });

  it("renders TelemetryPage with pipeline analytics, window switching, and /metrics output", async () => {
    let metricsCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("/api/analytics/pipeline")) {
        return jsonResponse(emptyPipeline);
      }
      if (url === "/metrics") {
        metricsCalls += 1;
        if (metricsCalls === 1) {
          return textResponse("# HELP scrawlnews_runs_total Total runs\nscrawlnews_runs_total 4\n");
        }
        return textResponse("Metrics temporarily unavailable\n", 503);
      }
      throw new Error(`Unexpected request: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithProviders(<TelemetryPage />);
    expect(screen.getByRole("heading", { name: "Telemetry" })).toBeInTheDocument();
    expect(await screen.findByText(/scrawlnews_runs_total 4/)).toBeInTheDocument();
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/analytics/pipeline?window=7d", undefined),
    );

    fireEvent.click(screen.getByRole("radio", { name: "24h" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/analytics/pipeline?window=24h", undefined),
    );

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText("Metrics temporarily unavailable")).toBeInTheDocument();
  });

  it("renders FailuresPage with only failed runs and handles empty and error states", async () => {
    let call = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input) !== "/api/runs") throw new Error(`Unexpected request: ${input}`);
        call += 1;
        if (call === 1) {
          return jsonResponse({
            runs: [
              { id: "fail1234-aaaa", status: "failed", started_at: "2026-09-10T00:00:00Z", error: "Timeout" },
              { id: "ok123456-bbbb", status: "success", started_at: "2026-09-10T01:00:00Z", error: null },
            ],
          });
        }
        return jsonResponse({ runs: [] });
      }),
    );

    renderWithProviders(<FailuresPage />);
    expect(screen.getByRole("heading", { name: "Failures" })).toBeInTheDocument();
    expect(await screen.findByText("fail1234")).toBeInTheDocument();
    expect(screen.getByText("Timeout")).toBeInTheDocument();
    expect(screen.queryByText("ok123456")).not.toBeInTheDocument();
  });

  it("renders empty and error states on FailuresPage", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse({ runs: [] })),
    );
    const view = renderWithProviders(<FailuresPage />);
    expect(await screen.findByText("No failed runs")).toBeInTheDocument();
    view.unmount();

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse({ error: "Runs offline" }, 503)),
    );
    renderWithProviders(<FailuresPage />);
    expect(await screen.findByText("Runs offline")).toBeInTheDocument();
  });

  it("renders OrchestratorPage with external link to Dagster UI on port 6768", () => {
    renderWithProviders(<OrchestratorPage />);
    expect(screen.getByRole("heading", { name: "Orchestrator" })).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Open Dagster UI" });
    expect(link).toHaveAttribute("href", DAGSTER_UI_URL);
    expect(link).toHaveAttribute("target", "_blank");
  });
});
