import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApplicationWorkspace } from "@/components/applications/application-workspace";
import { ApiError } from "@/lib/api-client";
import {
  changeStatus,
  deleteApplication,
  getApplication,
  listDocuments,
  updateApplication,
} from "@/lib/application-api";
import { REVIEW_NOTICE } from "@/lib/application-format";
import { listResumes } from "@/lib/resume-api";

import { applicationDetail } from "./application-fixtures";
import { resume } from "./ats-fixtures";

const navigation = vi.hoisted(() => ({ push: vi.fn(), search: "" }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: navigation.push, replace: vi.fn(), prefetch: vi.fn() }),
  useParams: () => ({ applicationId: "app-1" }),
  useSearchParams: () => new URLSearchParams(navigation.search),
}));
vi.mock("@/lib/application-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/application-api")>();
  return {
    ...actual,
    getApplication: vi.fn(),
    changeStatus: vi.fn(),
    updateApplication: vi.fn(),
    deleteApplication: vi.fn(),
    listDocuments: vi.fn(),
  };
});
vi.mock("@/lib/resume-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/resume-api")>();
  return { ...actual, listResumes: vi.fn() };
});

const mocked = {
  getApplication: vi.mocked(getApplication),
  changeStatus: vi.mocked(changeStatus),
  updateApplication: vi.mocked(updateApplication),
  deleteApplication: vi.mocked(deleteApplication),
  listDocuments: vi.mocked(listDocuments),
  listResumes: vi.mocked(listResumes),
};

beforeEach(() => {
  navigation.push.mockReset();
  navigation.search = "";
  for (const fn of Object.values(mocked)) fn.mockReset();
  mocked.listDocuments.mockResolvedValue({ items: [] });
  mocked.listResumes.mockResolvedValue({ items: [resume(), resume({ id: "resume-2", original_filename: "short-cv.pdf" })], total: 2 });
});

describe("ApplicationWorkspace", () => {
  it("shows the overview, links, history, ATS checks and the review notice", async () => {
    mocked.getApplication.mockResolvedValue(applicationDetail());
    render(<ApplicationWorkspace />);
    expect(screen.getByRole("status", { name: "Loading application" })).toBeTruthy();

    expect(await screen.findByRole("heading", { level: 1, name: "Machine Learning Engineer" })).toBeTruthy();
    expect(screen.getByText("Northwind AI · London")).toBeTruthy();
    const overview = screen.getByRole("region", { name: "Overview" });
    expect(within(overview).getByText("Pasted description")).toBeTruthy();
    const link = within(overview).getByRole("link", { name: /Open the employer's page/ });
    expect(link.getAttribute("href")).toBe("https://northwind.example/jobs/1");
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(within(overview).getByText("ada-resume.pdf")).toBeTruthy();
    expect(within(overview).getByText(/Recruiter screen/)).toBeTruthy();
    expect(within(overview).getByText("Referred by a friend.")).toBeTruthy();

    const history = screen.getByRole("list", { name: "Status history" });
    const entries = within(history).getAllByRole("listitem");
    expect(entries).toHaveLength(2);
    expect(within(entries[0]).getByText("Applied on the careers site.")).toBeTruthy();
    expect(within(entries[1]).getByText("Tracked as")).toBeTruthy();

    const ats = screen.getByRole("region", { name: "ATS checks" });
    expect(within(ats).getByText("Linked")).toBeTruthy();
    expect(within(ats).getByText("78/100 · Good coverage")).toBeTruthy();
    expect(screen.getAllByRole("note")[0].textContent).toContain(REVIEW_NOTICE);
    expect(screen.getByRole("tablist", { name: "Draft type" })).toBeTruthy();
  });

  it("does not link a removed saved job and never renders unsafe links", async () => {
    mocked.getApplication.mockResolvedValue(applicationDetail({ source_type: "job", job_id: null, job_available: false, application_url: "javascript:alert(1)" }));
    render(<ApplicationWorkspace />);
    expect(await screen.findByText("The saved job is no longer listed")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /employer/ })).toBeNull();
  });

  it("explains when the job was already tracked", async () => {
    navigation.search = "existing=1";
    mocked.getApplication.mockResolvedValue(applicationDetail());
    render(<ApplicationWorkspace />);
    expect(await screen.findByText(/You already track this job/)).toBeTruthy();
  });

  it("changes the status with a note and records it in the timeline", async () => {
    mocked.getApplication.mockResolvedValue(applicationDetail());
    const next = applicationDetail({
      status: "interview",
      events: [
        { id: "e3", from_status: "applied", to_status: "interview", note: "Phone screen booked", occurred_at: "2026-12-12T09:00:00Z", created_at: "2026-12-12T09:00:00Z" },
        ...applicationDetail().events,
      ],
    });
    mocked.changeStatus.mockResolvedValue(next);
    render(<ApplicationWorkspace />);
    const form = await screen.findByRole("form", { name: "Change status" });
    const select = within(form).getByLabelText("New status") as HTMLSelectElement;
    expect([...select.options].map((option) => option.value)).not.toContain("applied"); // the current status
    expect(select.options).toHaveLength(6);

    await userEvent.selectOptions(select, "interview");
    await userEvent.type(within(form).getByLabelText("Note (optional)"), "Phone screen booked");
    await userEvent.click(within(form).getByRole("button", { name: "Update status" }));
    expect(mocked.changeStatus).toHaveBeenCalledWith("app-1", { status: "interview", note: "Phone screen booked" });
    expect(await within(form).findByText("Status changed to Interview.")).toBeTruthy();
    expect(within(screen.getByRole("list", { name: "Status history" })).getAllByRole("listitem")).toHaveLength(3);
  });

  it("sends a back-dated status change with a time zone, and shows server errors", async () => {
    mocked.getApplication.mockResolvedValue(applicationDetail());
    mocked.changeStatus.mockRejectedValue(new ApiError(422, "The date is before the application was tracked."));
    render(<ApplicationWorkspace />);
    const form = await screen.findByRole("form", { name: "Change status" });
    await userEvent.type(within(form).getByLabelText("When (optional)"), "2026-12-05T10:30");
    await userEvent.click(within(form).getByRole("button", { name: "Update status" }));
    const sent = mocked.changeStatus.mock.calls[0][1];
    expect(sent.status).toBe("saved");
    expect(sent.occurred_at).toBe(new Date("2026-12-05T10:30").toISOString());
    expect((await within(form).findByRole("alert")).textContent).toContain("before the application was tracked");
  });

  it("edits details, sending only the fields that changed", async () => {
    mocked.getApplication.mockResolvedValue(applicationDetail());
    mocked.updateApplication.mockResolvedValue(applicationDetail({ next_step: "Technical interview", notes: null, resume: { id: "resume-2", original_filename: "short-cv.pdf", processing_status: "completed" } }));
    render(<ApplicationWorkspace />);
    await userEvent.click(await screen.findByRole("button", { name: /Edit details/ }));
    const form = screen.getByRole("form", { name: "Edit application details" });
    const nextStep = within(form).getByLabelText("Next step");
    await userEvent.clear(nextStep);
    await userEvent.type(nextStep, "Technical interview");
    await userEvent.clear(within(form).getByLabelText("Private notes"));
    await userEvent.selectOptions(await within(form).findByLabelText("Resume used"), "resume-2");
    await userEvent.click(within(form).getByRole("button", { name: "Save details" }));

    expect(mocked.updateApplication).toHaveBeenCalledWith("app-1", { next_step: "Technical interview", notes: null, resume_id: "resume-2" });
    expect(await screen.findByText("Details saved.")).toBeTruthy();
    expect(screen.getByText("short-cv.pdf")).toBeTruthy();
  });

  it("validates a pasted description before saving", async () => {
    mocked.getApplication.mockResolvedValue(applicationDetail());
    render(<ApplicationWorkspace />);
    await userEvent.click(await screen.findByRole("button", { name: /Edit details/ }));
    const form = screen.getByRole("form", { name: "Edit application details" });
    await userEvent.clear(within(form).getByLabelText("Job title"));
    await userEvent.clear(within(form).getByLabelText("Job description"));
    await userEvent.type(within(form).getByLabelText("Application link"), "x");
    await userEvent.click(within(form).getByRole("button", { name: "Save details" }));
    expect(within(form).getByText("Enter the job title.")).toBeTruthy();
    expect(within(form).getByText(/The description must be/)).toBeTruthy();
    expect(mocked.updateApplication).not.toHaveBeenCalled();
  });

  it("only offers job detail fields for pasted descriptions", async () => {
    mocked.getApplication.mockResolvedValue(applicationDetail({ source_type: "job", job_id: "job-1", job_available: true, job_description: null }));
    render(<ApplicationWorkspace />);
    expect((await screen.findByRole("link", { name: "View saved job" })).getAttribute("href")).toBe("/jobs/job-1");
    await userEvent.click(screen.getByRole("button", { name: /Edit details/ }));
    expect(screen.queryByLabelText("Job title")).toBeNull();
    expect(screen.getByLabelText("Next step")).toBeTruthy();
  });

  it("deletes after confirmation", async () => {
    mocked.getApplication.mockResolvedValue(applicationDetail());
    mocked.deleteApplication.mockResolvedValue(undefined);
    render(<ApplicationWorkspace />);
    await userEvent.click(await screen.findByRole("button", { name: /Delete application/ }));
    expect(screen.getByText(/deletes the application, its history and all its drafts/)).toBeTruthy();
    expect(mocked.deleteApplication).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    expect(mocked.deleteApplication).toHaveBeenCalledWith("app-1");
    expect(navigation.push).toHaveBeenCalledWith("/applications");
  });

  it("reports a missing application", async () => {
    mocked.getApplication.mockRejectedValue(new ApiError(404, "Application not found"));
    render(<ApplicationWorkspace />);
    expect((await screen.findByRole("alert")).textContent).toContain("does not exist or has been deleted");
  });
});
