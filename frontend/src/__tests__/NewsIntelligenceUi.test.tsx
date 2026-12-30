import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithProviders } from "../test-utils";
import { FeedPage } from "../routes/index";
import { SummariesPage } from "../routes/summaries";
import { FeedTable } from "../features/feed/FeedTable";
import type { Article } from "../types/api";

const jsonResponse = (body: unknown, status = 200) => ({
  ok: status < 400,
  status,
  text: async () => JSON.stringify(body),
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("News Intelligence UI", () => {
  it("renders cluster badges and entities on FeedTable cards", () => {
    const articles: Article[] = [
      {
        id: "a-lead",
        title: "OpenAI announces new model",
        url: "https://example.com/1",
        source: "TechCrunch",
        category: "technology",
        fetched_at: "2026-12-30T08:00:00Z",
        published_at: "2026-12-30T07:00:00Z",
        summarized: 1,
        cluster_id: "cluster-a-lead",
        duplicate_of: null,
        entities: ["OpenAI", "GPT-5"],
      },
      {
        id: "a-dup",
        title: "OpenAI releases new model",
        url: "https://example.com/2",
        source: "VnExpress",
        category: "technology",
        fetched_at: "2026-12-30T08:05:00Z",
        published_at: "2026-12-30T07:05:00Z",
        summarized: 0,
        cluster_id: "cluster-a-lead",
        duplicate_of: "a-lead",
        entities: ["OpenAI"],
      },
    ];

    renderWithProviders(<FeedTable articles={articles} />);
    expect(screen.getByText("Lead story")).toBeInTheDocument();
    expect(screen.getByText("Similar story")).toBeInTheDocument();
    expect(screen.getAllByText("OpenAI")).toHaveLength(2);
    expect(screen.getByText("GPT-5")).toBeInTheDocument();
  });

  it("displays structured summary, entities, and submits thumbs/opt-out feedback", async () => {
    const article: Article = {
      id: "art-1",
      title: "Chipmakers expand capacity",
      url: "https://example.com/chips",
      source: "Reuters",
      category: "business",
      content: "TSMC and Nvidia announced new fabs.",
      fetched_at: "2026-12-30T08:00:00Z",
      published_at: "2026-12-30T07:00:00Z",
      summarized: 1,
      entities: ["TSMC", "Nvidia"],
      feedback: null,
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.startsWith("/api/articles/art-1/feedback") && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        return jsonResponse({
          feedback: {
            id: "fb-1",
            article_id: "art-1",
            rating: body.rating,
            opt_out: Boolean(body.opt_out),
          },
        });
      }
      if (url.startsWith("/api/articles")) {
        return jsonResponse({ count: 1, articles: [article] });
      }
      if (url.startsWith("/api/summaries")) {
        return jsonResponse({
          count: 1,
          summaries: [
            {
              id: "sum-1",
              article_id: "art-1",
              summary_text: "Fallback text",
              model_used: "gpt-4o",
              created_at: "2026-12-30T08:10:00Z",
              headline: "TSMC & Nvidia expand chip capacity",
              key_points: ["New fab planned for 2027", "Supply chain resilience improves"],
              impact: "Reduces AI GPU bottlenecks.",
              source: "Reuters",
              entities: ["TSMC", "Nvidia"],
            },
          ],
        });
      }
      if (url.startsWith("/api/config")) {
        return jsonResponse({ fetch_limit: 20, news_categories: "technology,business" });
      }
      if (url.startsWith("/api/digests")) return jsonResponse({ digests: [] });
      if (url.startsWith("/api/runs")) return jsonResponse({ runs: [] });
      if (url.startsWith("/api/sources")) return jsonResponse({ sources: [] });
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithProviders(<FeedPage />);
    const card = await screen.findByRole("button", { name: "Open article: Chipmakers expand capacity" });
    fireEvent.click(card);

    expect(await screen.findByText("TSMC & Nvidia expand chip capacity")).toBeInTheDocument();
    expect(screen.getByText("New fab planned for 2027")).toBeInTheDocument();
    expect(screen.getByText("Reduces AI GPU bottlenecks.")).toBeInTheDocument();
    expect(screen.getByText("Source: Reuters")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Thumbs up" }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/articles/art-1/feedback",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ rating: 1, opt_out: false }),
        }),
      );
    });

    fireEvent.click(screen.getByLabelText("Opt out of learning"));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/articles/art-1/feedback",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ rating: 1, opt_out: true }),
        }),
      );
    });
  });

  it("renders structured headlines and entities on SummariesPage", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({
          summaries: [
            {
              id: "s-1",
              article_id: "12345678-abcd",
              summary_text: "Raw text",
              model_used: "gpt-4o",
              created_at: "2026-12-30T08:00:00Z",
              headline: "Structured Summary Title",
              entities: ["Apple", "EU"],
            },
          ],
        }),
      ),
    );

    renderWithProviders(<SummariesPage />);
    expect(await screen.findByText("Structured Summary Title")).toBeInTheDocument();
    expect(screen.getByText("Apple")).toBeInTheDocument();
    expect(screen.getByText("EU")).toBeInTheDocument();
  });
});
