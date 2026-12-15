import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AtsDetailView, POLL_INTERVAL_MS } from "@/components/ats/ats-detail";
import { ApiError } from "@/lib/api-client";
import { deleteAnalysis, getAnalysis, rerunAnalysis, retryAnalysis } from "@/lib/ats-api";

import { detail, summary } from "./ats-fixtures";

const navigation = vi.hoisted(() => ({ push: vi.fn(), id: "analysis-1" }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: navigation.push, replace: vi.fn(), prefetch: vi.fn() }),
  useParams: () => ({ analysisId: navigation.id }),
}));

vi.mock("@/lib/ats-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/ats-api")>();
  return { ...actual, getAnalysis: vi.fn(), retryAnalysis: vi.fn(), rerunAnalysis: vi.fn(), deleteAnalysis: vi.fn() };
});

const mocked = {
  getAnalysis: vi.mocked(getAnalysis),
  retryAnalysis: vi.mocked(retryAnalysis),
  rerunAnalysis: vi.mocked(rerunAnalysis),
  deleteAnalysis: vi.mocked(deleteAnalysis),
};

beforeEach(() => {
  navigation.push.mockReset();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("AtsDetailView", () => {
  it("shows a loading state, then the full report", async () => {
    mocked.getAnalysis.mockResolvedValue(detail());
    render(<AtsDetailView />);
    expect(screen.getByRole("status", { name: "Loading analysis" })).toBeTruthy();

    expect(await screen.findByRole("heading", { name: "Senior Backend Engineer" })).toBeTruthy();
    expect(screen.getByRole("img", { name: "ATS compatibility estimate 81.5 out of 100, strong coverage" })).toBeTruthy();
    expect(screen.getByText("80/100")).toBeTruthy();
    expect(screen.getByText("Not found: HIPAA.")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Download PDF/ }).getAttribute("href")).toBe("/api/v1/ats/analyses/analysis-1/report");

    // Required and preferred keywords are separated; synonym matches are labelled.
    expect(screen.getByRole("heading", { name: "Required: missing" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Preferred: missing" })).toBeTruthy();
    expect(screen.getByText(/different spelling/)).toBeTruthy();

    // Skills: evidence level; experience and education.
    expect(screen.getByText("Only listed")).toBeTruthy();
    expect(screen.getByText("8.6 years")).toBeTruthy();
    expect(screen.getByText("Meets the requirement")).toBeTruthy();

    // Not-applicable checks are hidden; problems come first.
    expect(screen.queryByText("No projects section.")).toBeNull();
    expect(screen.getByText("Only 1 of 6 bullets include a number.")).toBeTruthy();

    // Suggestions mark AI origin and verification needs.
    expect(screen.getByText("AI suggestion")).toBeTruthy();
    expect(screen.getByText("Only if true for you")).toBeTruthy();
    expect(screen.getByText(/1 discarded as unsupported/)).toBeTruthy();
    expect(screen.getByText("Visual layout is not assessed.")).toBeTruthy();
  });

  it("polls while the analysis runs and then shows the result", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mocked.getAnalysis
      .mockResolvedValueOnce(detail({ status: "running", overall_score: null, label: null }))
      .mockResolvedValueOnce(detail());
    render(<AtsDetailView />);
    expect(await screen.findByText("Analysing your resume…")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /Download PDF/ })).toBeNull();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS);
    });
    expect(await screen.findByRole("img", { name: /ATS compatibility estimate 81.5/ })).toBeTruthy();
    expect(mocked.getAnalysis).toHaveBeenCalledTimes(2);
  });

  it("explains a failure and retries it", async () => {
    mocked.getAnalysis
      .mockResolvedValueOnce(detail({ status: "failed", overall_score: null, label: null, error_code: "internal_error", can_retry: true }))
      .mockResolvedValueOnce(detail());
    mocked.retryAnalysis.mockResolvedValue({ analysis: summary({ status: "queued" }), created: false, mode: "inline" });
    render(<AtsDetailView />);
    expect(await screen.findByText("The analysis failed.")).toBeTruthy();
    expect(screen.getByText("Something went wrong on our side. Try again.")).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: /Try again/ }));
    expect(mocked.retryAnalysis).toHaveBeenCalledWith("analysis-1");
    expect(await screen.findByRole("img", { name: /ATS compatibility estimate/ })).toBeTruthy();
  });

  it("offers a new analysis instead of a retry for permanent failures", async () => {
    mocked.getAnalysis.mockResolvedValue(
      detail({ status: "failed", overall_score: null, label: null, error_code: "jd_no_requirements", can_retry: false }),
    );
    render(<AtsDetailView />);
    expect(await screen.findByText(/No skills, responsibilities, or requirements/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Try again/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Start a new analysis" }).getAttribute("href")).toBe("/ats");
  });

  it("marks outdated results and re-runs them as a new analysis", async () => {
    mocked.getAnalysis.mockResolvedValue(detail({ is_stale: true, stale_reasons: ["resume_changed", "job_changed"] }));
    mocked.rerunAnalysis.mockResolvedValue({ analysis: summary({ id: "analysis-2", status: "queued" }), created: true, mode: "inline" });
    render(<AtsDetailView />);
    expect(await screen.findByText(/outdated because the resume changed and the job description changed/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /Analyse again/ }));
    expect(navigation.push).toHaveBeenCalledWith("/ats/analysis-2");
  });

  it("shows a not-found message for missing or foreign analyses", async () => {
    mocked.getAnalysis.mockRejectedValue(new ApiError(404, "Analysis not found"));
    render(<AtsDetailView />);
    expect((await screen.findByRole("alert")).textContent).toContain("does not exist or has been deleted");
  });

  it("explains experience from roles unrelated to the job", async () => {
    mocked.getAnalysis.mockResolvedValue(
      detail({
        experience: {
          years: { status: "unknown", fit: "unrelated", score: null, required_min: 2, required_max: null, candidate_min_years: 6, candidate_max_years: 6, note: "None of your roles shares skills or title words with this job." },
          education: null,
          relevant_roles: [],
        },
      }),
    );
    render(<AtsDetailView />);
    expect(await screen.findByText("None of your roles relates to this job")).toBeTruthy();
    expect(screen.getByText("None of your roles shares skills or title words with this job.")).toBeTruthy();
  });

  it("deletes after confirmation", async () => {
    mocked.getAnalysis.mockResolvedValue(detail());
    mocked.deleteAnalysis.mockResolvedValue(undefined);
    render(<AtsDetailView />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await userEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    expect(mocked.deleteAnalysis).toHaveBeenCalledWith("analysis-1");
    expect(navigation.push).toHaveBeenCalledWith("/ats");
  });

  it("notes text-only analyses and components that could not be assessed", async () => {
    mocked.getAnalysis.mockResolvedValue(
      detail({
        text_only: true,
        unknown_components: ["experience"],
        unknown_component_value: 50,
        components: detail().components.map((c) => (c.name === "experience" ? { ...c, score: null, status: "unknown" } : c)),
      }),
    );
    render(<AtsDetailView />);
    expect(await screen.findByText(/only its text was analysed/)).toBeTruthy();
    expect(screen.getByText(/They count as 50\/100, never as a full match/)).toBeTruthy();
    const breakdown = screen.getByRole("heading", { name: "Score breakdown" }).parentElement as HTMLElement;
    expect(within(breakdown).getByText("Not assessed")).toBeTruthy();
  });
});

describe("AtsDetailView track application entry point", () => {
  it("tracks the analysed saved job, linking the resume and analysis", async () => {
    mocked.getAnalysis.mockResolvedValue(detail({ source_type: "job", job_id: "job-3" }));
    render(<AtsDetailView />);
    expect(await screen.findByRole("button", { name: /Track application/ })).toBeTruthy();
  });

  it("sends a pasted-description analysis to the new application form", async () => {
    mocked.getAnalysis.mockResolvedValue(detail());
    render(<AtsDetailView />);
    expect((await screen.findByRole("link", { name: /Track application/ })).getAttribute("href")).toBe(
      "/applications/new?resume=resume-1&ats=analysis-1",
    );
  });
});
