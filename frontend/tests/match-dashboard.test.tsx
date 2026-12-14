import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MatchDashboard, POLL_INTERVAL_MS } from "@/components/matches/match-dashboard";
import { ApiError } from "@/lib/api-client";
import { getMatchRun, getMatchSummary, getMatches, refreshMatches } from "@/lib/match-api";

import { match, matchList, run, summary } from "./match-fixtures";

const navigation = vi.hoisted(() => ({ replace: vi.fn(), search: "" }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: navigation.replace, push: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/matches",
  useSearchParams: () => new URLSearchParams(navigation.search),
}));

vi.mock("@/lib/match-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/match-api")>();
  return { ...actual, getMatches: vi.fn(), getMatchSummary: vi.fn(), getMatchRun: vi.fn(), refreshMatches: vi.fn() };
});

const mocked = {
  getMatches: vi.mocked(getMatches),
  getMatchSummary: vi.mocked(getMatchSummary),
  getMatchRun: vi.mocked(getMatchRun),
  refreshMatches: vi.mocked(refreshMatches),
};

beforeEach(() => {
  navigation.search = "";
  navigation.replace.mockReset();
  for (const fn of Object.values(mocked)) fn.mockReset();
  window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
});

afterEach(() => {
  vi.useRealTimers();
});

describe("MatchDashboard", () => {
  it("shows a loading state, then the ranked list", async () => {
    mocked.getMatchSummary.mockResolvedValue(summary());
    mocked.getMatches.mockResolvedValue(
      matchList([match(), match({ id: "match-2", overall_score: 61, label: "good", job: { ...match().job, id: "job-2", title: "Data Engineer" } })], { total: 2 }),
    );
    render(<MatchDashboard />);
    expect(screen.getByRole("status").textContent).toContain("Loading your matches");

    expect(await screen.findByRole("article", { name: "Backend Engineer" })).toBeTruthy();
    expect(screen.getByRole("article", { name: "Data Engineer" })).toBeTruthy();
    expect(screen.getByText("Rank 1")).toBeTruthy();
    expect(screen.getByText("Rank 2")).toBeTruthy();
    expect(screen.getByText("2 matches")).toBeTruthy();
    expect(mocked.getMatches).toHaveBeenCalledWith({ sort: "score", label: [], workplace_type: [], employment_type: [], page: 1 });
  });

  it("asks for a profile when matching cannot run yet", async () => {
    mocked.getMatchSummary.mockResolvedValue(summary({ has_profile: false, profile_ready: false, total_matches: 0, last_run: null }));
    mocked.getMatches.mockResolvedValue(matchList([]));
    render(<MatchDashboard />);
    expect(await screen.findByRole("heading", { name: "Add your profile to see matches" })).toBeTruthy();
    expect(screen.getByRole("link", { name: /Upload a resume/ }).getAttribute("href")).toBe("/resumes");
  });

  it("offers a first run when there are no matches yet", async () => {
    mocked.getMatchSummary.mockResolvedValue(summary({ total_matches: 0, last_run: null, by_label: { strong: 0, good: 0, fair: 0, low: 0 } }));
    mocked.getMatches.mockResolvedValue(matchList([]));
    render(<MatchDashboard />);
    expect(await screen.findByRole("heading", { name: "Find jobs that fit your profile" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /Find my matches/ }).length).toBeGreaterThan(0);
  });

  it("shows an error with a working retry", async () => {
    mocked.getMatchSummary.mockRejectedValueOnce(new ApiError(500, "Server unavailable.")).mockResolvedValue(summary());
    mocked.getMatches.mockResolvedValue(matchList([match()]));
    render(<MatchDashboard />);
    expect(await screen.findByText("Server unavailable.")).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("article", { name: "Backend Engineer" })).toBeTruthy();
    expect(mocked.getMatchSummary).toHaveBeenCalledTimes(2);
  });

  it("shows a list error without hiding the summary", async () => {
    mocked.getMatchSummary.mockResolvedValue(summary());
    mocked.getMatches.mockRejectedValue(new Error("network"));
    render(<MatchDashboard />);
    expect(await screen.findByText("Matches could not be loaded.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "1 matched job", level: 2 })).toBeTruthy();
  });

  it("warns about stale matches, failed runs and profile gaps", async () => {
    mocked.getMatchSummary.mockResolvedValue(
      summary({
        stale_matches: 1,
        stale_reasons: ["profile_changed"],
        profile_gaps: ["work_dates"],
        last_run: run({ status: "failed", error_code: "embedding_model_unavailable", error_message: "The matching model is not available." }),
      }),
    );
    mocked.getMatches.mockResolvedValue(matchList([match({ is_stale: true, stale_reasons: ["profile_changed"] })]));
    render(<MatchDashboard />);
    expect(await screen.findByText(/Your matches are out of date because your profile changed/)).toBeTruthy();
    expect(screen.getByText("The last refresh failed.")).toBeTruthy();
    expect(screen.getByText(/The matching model is not available\./)).toBeTruthy();
    expect(screen.getByText(/Some work dates are missing a month/)).toBeTruthy();
  });

  it("starts a refresh, polls its status and reloads when it finishes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mocked.getMatchSummary.mockResolvedValue(summary());
    mocked.getMatches.mockResolvedValue(matchList([match()]));
    mocked.refreshMatches.mockResolvedValue({ run: run(), created: true, mode: "celery" });
    mocked.getMatchRun.mockResolvedValueOnce(run({ status: "running" })).mockResolvedValue(run({ status: "succeeded" }));
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    render(<MatchDashboard />);
    await user.click(await screen.findByRole("button", { name: /Refresh matches/ }));
    expect(await screen.findByText(/Waiting for the matching worker/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Refreshing/ }).hasAttribute("disabled")).toBe(true);

    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS));
    expect(await screen.findByText(/Calculating your matches/)).toBeTruthy();

    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS));
    await waitFor(() => expect(mocked.getMatchSummary).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText(/Calculating your matches/)).toBeNull());
    expect(mocked.getMatchRun).toHaveBeenCalledWith("run-1");
    expect(mocked.getMatches).toHaveBeenCalledTimes(2);
  });

  it("reports a refresh that could not be started", async () => {
    mocked.getMatchSummary.mockResolvedValue(summary());
    mocked.getMatches.mockResolvedValue(matchList([match()]));
    mocked.refreshMatches.mockRejectedValue(new ApiError(503, "Background processing is unavailable."));
    render(<MatchDashboard />);
    await userEvent.click(await screen.findByRole("button", { name: /Refresh matches/ }));
    expect(await screen.findByText("Background processing is unavailable.")).toBeTruthy();
    expect(mocked.getMatchRun).not.toHaveBeenCalled();
  });

  it("writes filters and sorting to the URL and resets the page", async () => {
    navigation.search = "page=2";
    mocked.getMatchSummary.mockResolvedValue(summary());
    mocked.getMatches.mockResolvedValue(matchList([match()], { page: 2, total: 11, total_pages: 2 }));
    render(<MatchDashboard />);
    await screen.findByRole("article", { name: "Backend Engineer" });
    expect(screen.getByText("Rank 11")).toBeTruthy();

    const strong = screen.getByRole("button", { name: "Strong match" });
    expect(strong.getAttribute("aria-pressed")).toBe("false");
    await userEvent.click(strong);
    expect(navigation.replace).toHaveBeenLastCalledWith("/matches?label=strong", { scroll: false });

    await userEvent.selectOptions(screen.getByLabelText("Sort"), "newest");
    expect(navigation.replace).toHaveBeenLastCalledWith("/matches?sort=newest", { scroll: false });

    await userEvent.click(screen.getByRole("button", { name: /Previous/ }));
    expect(navigation.replace).toHaveBeenLastCalledWith("/matches", { scroll: false });
  });

  it("explains an empty filtered result and can clear filters", async () => {
    navigation.search = "label=strong&workplace_type=remote";
    mocked.getMatchSummary.mockResolvedValue(summary());
    mocked.getMatches.mockResolvedValue(matchList([]));
    render(<MatchDashboard />);
    expect(await screen.findByRole("heading", { name: "No matches with these filters" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Strong match" }).getAttribute("aria-pressed")).toBe("true");
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(navigation.replace).toHaveBeenLastCalledWith("/matches", { scroll: false });
  });
});
