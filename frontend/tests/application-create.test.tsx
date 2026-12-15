import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { NewApplicationForm } from "@/components/applications/new-application-form";
import { TrackApplicationButton, TrackPastedLink } from "@/components/applications/track-application-button";
import { ApiError } from "@/lib/api-client";
import { createApplication } from "@/lib/application-api";
import { searchJobs } from "@/lib/job-api";
import { listResumes } from "@/lib/resume-api";

import { applicationDetail } from "./application-fixtures";
import { jobList, resume } from "./ats-fixtures";

const navigation = vi.hoisted(() => ({ push: vi.fn(), search: "" }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: navigation.push, replace: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(navigation.search),
}));
vi.mock("@/lib/application-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/application-api")>();
  return { ...actual, createApplication: vi.fn() };
});
vi.mock("@/lib/job-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/job-api")>();
  return { ...actual, searchJobs: vi.fn() };
});
vi.mock("@/lib/resume-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/resume-api")>();
  return { ...actual, listResumes: vi.fn() };
});

const create = vi.mocked(createApplication);
const RESUME_ID = "0b6a3f0e-8d7c-4a51-9b2e-1f3c5d7e9a11";
const ATS_ID = "5e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b";
const DESCRIPTION = "We are hiring an ML engineer to take models from research to production with PyTorch. ".repeat(3);

beforeEach(() => {
  navigation.push.mockReset();
  navigation.search = "";
  create.mockReset();
  vi.mocked(searchJobs).mockReset().mockResolvedValue(jobList([{ title: "Backend Engineer" }, { title: "Data Engineer", company_name: "Beta" }]));
  vi.mocked(listResumes).mockReset().mockResolvedValue({ items: [resume({ id: RESUME_ID })], total: 1 });
});

describe("NewApplicationForm", () => {
  it("tracks a saved job with a status and resume", async () => {
    create.mockResolvedValue({ application: applicationDetail({ id: "app-9" }), created: true });
    render(<NewApplicationForm />);
    await userEvent.click(screen.getByRole("button", { name: /Track application/ }));
    expect(screen.getByText("Choose a job.")).toBeTruthy();
    expect(create).not.toHaveBeenCalled();

    await userEvent.click(await screen.findByRole("radio", { name: /Data Engineer/ }));
    await userEvent.selectOptions(screen.getByLabelText("Status"), "applied");
    await userEvent.selectOptions(await screen.findByLabelText("Resume used (optional)"), RESUME_ID);
    await userEvent.click(screen.getByRole("button", { name: /Track application/ }));
    expect(create).toHaveBeenCalledWith({ job_id: "job-2", status: "applied", resume_id: RESUME_ID });
    expect(navigation.push).toHaveBeenCalledWith("/applications/app-9");
  });

  it("opens the existing application when the job is already tracked", async () => {
    create.mockResolvedValue({ application: applicationDetail({ id: "app-3" }), created: false });
    render(<NewApplicationForm />);
    await userEvent.click(await screen.findByRole("radio", { name: /Backend Engineer/ }));
    await userEvent.click(screen.getByRole("button", { name: /Track application/ }));
    expect(navigation.push).toHaveBeenCalledWith("/applications/app-3?existing=1");
  });

  it("validates and tracks a pasted description", async () => {
    create.mockResolvedValue({ application: applicationDetail({ id: "app-4" }), created: true });
    render(<NewApplicationForm />);
    await userEvent.click(screen.getByRole("radio", { name: "Paste a description" }));
    await userEvent.type(screen.getByLabelText("Application link (optional)"), "ftp://nope");
    await userEvent.click(screen.getByRole("button", { name: /Track application/ }));
    expect(screen.getByText("Enter the job title.")).toBeTruthy();
    expect(screen.getByText(/at least 150 characters/)).toBeTruthy();
    expect(screen.getByText("Enter a full http(s) link.")).toBeTruthy();
    expect(create).not.toHaveBeenCalled();

    await userEvent.type(screen.getByLabelText("Job title"), "ML Engineer");
    await userEvent.type(screen.getByLabelText("Company (optional)"), "Northwind AI");
    await userEvent.clear(screen.getByLabelText("Application link (optional)"));
    await userEvent.click(screen.getByLabelText("Job description"));
    await userEvent.paste(DESCRIPTION);
    await userEvent.type(screen.getByLabelText("Private notes (optional)"), "Referred by Sam.");
    await userEvent.click(screen.getByRole("button", { name: /Track application/ }));
    expect(create).toHaveBeenCalledWith({
      job_description: DESCRIPTION.trim(),
      job_title: "ML Engineer",
      company_name: "Northwind AI",
      status: "saved",
      notes: "Referred by Sam.",
    });
  });

  it("links the resume and ATS check when coming from a pasted-description analysis", async () => {
    navigation.search = `resume=${RESUME_ID}&ats=${ATS_ID}`;
    create.mockResolvedValue({ application: applicationDetail({ id: "app-5" }), created: true });
    render(<NewApplicationForm />);
    expect(screen.getByText(/linked to your ATS check/)).toBeTruthy();
    expect((screen.getByRole("radio", { name: "Paste a description" }) as HTMLInputElement).checked).toBe(true);
    await userEvent.type(screen.getByLabelText("Job title"), "ML Engineer");
    await userEvent.click(screen.getByLabelText("Job description"));
    await userEvent.paste(DESCRIPTION);
    await userEvent.click(screen.getByRole("button", { name: /Track application/ }));
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ resume_id: RESUME_ID, ats_analysis_id: ATS_ID }));
  });

  it("ignores malformed link parameters", () => {
    navigation.search = "resume=../../etc&ats=<script>";
    render(<NewApplicationForm />);
    expect(screen.queryByText(/linked to your ATS check/)).toBeNull();
  });

  it("shows server errors and does not submit twice", async () => {
    let reject: (error: unknown) => void = () => undefined;
    create.mockImplementation(() => new Promise((_resolve, rej) => { reject = rej; }));
    render(<NewApplicationForm />);
    await userEvent.click(await screen.findByRole("radio", { name: /Backend Engineer/ }));
    const button = screen.getByRole("button", { name: /Track application/ });
    await userEvent.click(button);
    await userEvent.click(button);
    expect(create).toHaveBeenCalledTimes(1);
    reject(new ApiError(404, "Job not found"));
    expect((await screen.findByRole("alert")).textContent).toContain("Job not found");
  });
});

describe("Track application entry points", () => {
  it("creates the application once and opens it", async () => {
    let resolve: (value: Awaited<ReturnType<typeof createApplication>>) => void = () => undefined;
    create.mockImplementation(() => new Promise((res) => { resolve = res; }));
    render(<TrackApplicationButton jobId="job-7" resumeId={RESUME_ID} atsAnalysisId={ATS_ID} />);
    const button = screen.getByRole("button", { name: /Track application/ });
    await userEvent.click(button);
    expect((button as HTMLButtonElement).disabled).toBe(true);
    await userEvent.click(button);
    expect(create).toHaveBeenCalledTimes(1);
    expect(create).toHaveBeenCalledWith({ job_id: "job-7", resume_id: RESUME_ID, ats_analysis_id: ATS_ID });
    resolve({ application: applicationDetail({ id: "app-7" }), created: true });
    await vi.waitFor(() => expect(navigation.push).toHaveBeenCalledWith("/applications/app-7"));
  });

  it("opens the existing application for a tracked job", async () => {
    create.mockResolvedValue({ application: applicationDetail({ id: "app-2" }), created: false });
    render(<TrackApplicationButton jobId="job-1" />);
    await userEvent.click(screen.getByRole("button", { name: /Track application/ }));
    expect(create).toHaveBeenCalledWith({ job_id: "job-1" });
    expect(navigation.push).toHaveBeenCalledWith("/applications/app-2?existing=1");
  });

  it("shows why tracking failed and allows another try", async () => {
    create.mockRejectedValueOnce(new ApiError(429, "Too many requests. Please wait a moment."));
    render(<TrackApplicationButton jobId="job-1" />);
    await userEvent.click(screen.getByRole("button", { name: /Track application/ }));
    expect((await screen.findByRole("alert")).textContent).toContain("Too many requests");
    expect((screen.getByRole("button", { name: /Track application/ }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("sends pasted-description analyses to the form with their links", () => {
    render(<TrackPastedLink resumeId={RESUME_ID} atsAnalysisId={ATS_ID} />);
    expect(screen.getByRole("link", { name: /Track application/ }).getAttribute("href")).toBe(
      `/applications/new?resume=${RESUME_ID}&ats=${ATS_ID}`,
    );
  });
});
