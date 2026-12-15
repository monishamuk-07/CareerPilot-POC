import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AtsWorkspace } from "@/components/ats/ats-workspace";
import { ApiError } from "@/lib/api-client";
import { analyzeResume, deleteAnalysis, listAnalyses } from "@/lib/ats-api";
import { searchJobs } from "@/lib/job-api";
import { listResumes } from "@/lib/resume-api";

import { analysisList, jobList, resume, summary } from "./ats-fixtures";

const navigation = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: navigation.push, replace: vi.fn(), prefetch: vi.fn() }),
}));
vi.mock("@/lib/ats-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/ats-api")>();
  return { ...actual, analyzeResume: vi.fn(), listAnalyses: vi.fn(), deleteAnalysis: vi.fn() };
});
vi.mock("@/lib/job-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/job-api")>();
  return { ...actual, searchJobs: vi.fn() };
});
vi.mock("@/lib/resume-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/resume-api")>();
  return { ...actual, listResumes: vi.fn() };
});

const mocked = {
  analyzeResume: vi.mocked(analyzeResume),
  listAnalyses: vi.mocked(listAnalyses),
  deleteAnalysis: vi.mocked(deleteAnalysis),
  searchJobs: vi.mocked(searchJobs),
  listResumes: vi.mocked(listResumes),
};

const DESCRIPTION = "We are hiring a backend engineer. Requirements: 5+ years of Python, PostgreSQL and Docker. ".repeat(3);

beforeEach(() => {
  navigation.push.mockReset();
  for (const fn of Object.values(mocked)) fn.mockReset();
  mocked.listAnalyses.mockResolvedValue(analysisList([]));
  mocked.searchJobs.mockResolvedValue(jobList([{ title: "Backend Engineer" }, { title: "Data Engineer", company_name: "Beta" }]));
});

describe("AtsWorkspace", () => {
  it("asks for a resume when there is none", async () => {
    mocked.listResumes.mockResolvedValue({ items: [], total: 0 });
    render(<AtsWorkspace />);
    expect(await screen.findByText(/Upload a resume first/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Go to resumes" }).getAttribute("href")).toBe("/resumes");
    expect(await screen.findByText(/No analyses yet/)).toBeTruthy();
  });

  it("shows an error when resumes cannot be loaded", async () => {
    mocked.listResumes.mockRejectedValue(new ApiError(503, "The CareerPilot server is unavailable right now."));
    render(<AtsWorkspace />);
    expect((await screen.findByRole("alert")).textContent).toContain("unavailable");
  });

  it("disables resumes that cannot be analysed and notes text-only ones", async () => {
    mocked.listResumes.mockResolvedValue({
      items: [
        resume({ id: "r-scan", original_filename: "scan.pdf", processing_status: "failed", error_code: "scanned_document" }),
        resume({ id: "r-text", original_filename: "text.pdf", processing_status: "failed", error_code: "llm_not_configured" }),
        resume({ id: "r-busy", original_filename: "busy.pdf", processing_status: "processing" }),
      ],
      total: 3,
    });
    render(<AtsWorkspace />);
    const select = (await screen.findByLabelText("Resume")) as HTMLSelectElement;
    expect(select.value).toBe("r-text");
    expect((screen.getByRole("option", { name: "scan.pdf (cannot be analysed)" }) as HTMLOptionElement).disabled).toBe(true);
    expect((screen.getByRole("option", { name: "busy.pdf (still processing)" }) as HTMLOptionElement).disabled).toBe(true);
    expect(screen.getByText(/only its text is analysed/)).toBeTruthy();
  });

  it("analyses a saved job", async () => {
    mocked.listResumes.mockResolvedValue({ items: [resume()], total: 1 });
    mocked.analyzeResume.mockResolvedValue({ analysis: summary({ id: "new-1", status: "queued" }), created: true, mode: "celery" });
    render(<AtsWorkspace />);
    await userEvent.click(await screen.findByRole("button", { name: /Analyse resume/ }));
    expect(screen.getByText("Choose a job.")).toBeTruthy();
    expect(mocked.analyzeResume).not.toHaveBeenCalled();

    await userEvent.click(await screen.findByRole("radio", { name: /Data Engineer/ }));
    await userEvent.click(screen.getByRole("button", { name: /Analyse resume/ }));
    expect(mocked.analyzeResume).toHaveBeenCalledWith({ resume_id: "resume-1", job_id: "job-2" });
    expect(navigation.push).toHaveBeenCalledWith("/ats/new-1");
  });

  it("validates and analyses a pasted job description", async () => {
    mocked.listResumes.mockResolvedValue({ items: [resume()], total: 1 });
    mocked.analyzeResume.mockResolvedValue({ analysis: summary({ id: "new-2", status: "queued" }), created: true, mode: "inline" });
    render(<AtsWorkspace />);
    await userEvent.click(await screen.findByRole("radio", { name: "Paste a description" }));

    const textarea = screen.getByLabelText("Job description text");
    await userEvent.type(textarea, "Too short");
    await userEvent.click(screen.getByRole("button", { name: /Analyse resume/ }));
    expect(screen.getByText(/at least 150 characters/)).toBeTruthy();
    expect(mocked.analyzeResume).not.toHaveBeenCalled();

    await userEvent.clear(textarea);
    await userEvent.click(textarea);
    await userEvent.paste(DESCRIPTION);
    await userEvent.type(screen.getByLabelText("Company (optional)"), "Acme");
    await userEvent.click(screen.getByRole("button", { name: /Analyse resume/ }));
    expect(mocked.analyzeResume).toHaveBeenCalledWith({ resume_id: "resume-1", job_description: DESCRIPTION, company_name: "Acme" });
    expect(navigation.push).toHaveBeenCalledWith("/ats/new-2");
  });

  it("shows the server's reason when an analysis cannot start", async () => {
    mocked.listResumes.mockResolvedValue({ items: [resume()], total: 1 });
    mocked.analyzeResume.mockRejectedValue(new ApiError(429, "You already have several analyses in progress. Wait for one to finish."));
    render(<AtsWorkspace />);
    await userEvent.click(await screen.findByRole("radio", { name: /Backend Engineer/ }));
    await userEvent.click(screen.getByRole("button", { name: /Analyse resume/ }));
    expect((await screen.findByRole("alert")).textContent).toContain("several analyses in progress");
    expect(navigation.push).not.toHaveBeenCalled();
  });

  it("lists history with scores and outdated badges, and deletes entries", async () => {
    mocked.listResumes.mockResolvedValue({ items: [resume()], total: 1 });
    mocked.listAnalyses
      .mockResolvedValueOnce(
        analysisList([
          summary({ is_stale: true, stale_reasons: ["job_changed"] }),
          summary({ id: "analysis-2", status: "failed", overall_score: null, label: null, job_title: null }),
        ]),
      )
      .mockResolvedValueOnce(analysisList([summary({ id: "analysis-2", status: "failed", overall_score: null, label: null, job_title: null })]));
    mocked.deleteAnalysis.mockResolvedValue(undefined);
    render(<AtsWorkspace />);

    const history = await screen.findByRole("list", { name: "Past analyses" });
    expect(within(history).getByRole("link", { name: /Senior Backend Engineer/ }).getAttribute("href")).toBe("/ats/analysis-1");
    expect(within(history).getByText("Outdated")).toBeTruthy();
    expect(within(history).getByText("Failed")).toBeTruthy();
    expect(within(history).getByLabelText("Estimate 81.5 out of 100")).toBeTruthy();

    await userEvent.click(within(history).getByRole("button", { name: "Delete analysis for Senior Backend Engineer" }));
    await userEvent.click(within(history).getByRole("button", { name: "Confirm delete" }));
    expect(mocked.deleteAnalysis).toHaveBeenCalledWith("analysis-1");
    expect(await screen.findByText("Pasted job description")).toBeTruthy();
    expect(screen.queryByText("Outdated")).toBeNull();
  });
});
