import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApplicationDashboard } from "@/components/applications/application-dashboard";
import { ApiError } from "@/lib/api-client";
import { listApplications } from "@/lib/application-api";
import { REVIEW_NOTICE } from "@/lib/application-format";

import { application, applicationList } from "./application-fixtures";

vi.mock("@/lib/application-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/application-api")>();
  return { ...actual, listApplications: vi.fn() };
});

const list = vi.mocked(listApplications);

beforeEach(() => {
  list.mockReset();
});

describe("ApplicationDashboard", () => {
  it("lists applications with all seven status filters and their counts", async () => {
    list.mockResolvedValue(applicationList([application(), application({ id: "app-2", job_title: "Data Engineer", status: "interview", next_step: null })]));
    render(<ApplicationDashboard />);
    expect(screen.getByRole("status", { name: "Loading your applications" })).toBeTruthy();

    const row = (await screen.findByRole("link", { name: "Machine Learning Engineer" })).closest("li") as HTMLElement;
    expect(row.querySelector("a")?.getAttribute("href")).toBe("/applications/app-1");
    expect(within(row).getByText("Applied")).toBeTruthy();
    expect(within(row).getByText(/Next: Recruiter screen/)).toBeTruthy();
    expect(within(row).getByText("ATS estimate 78/100")).toBeTruthy();

    for (const label of ["Saved (2)", "Applied (1)", "Assessment (0)", "Interview (1)", "Offered (0)", "Rejected (0)", "Withdrawn (0)"]) {
      expect(screen.getByRole("button", { name: label })).toBeTruthy();
    }
    expect(screen.getByRole("button", { name: "All (4)" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText("2 applications")).toBeTruthy();
    expect(screen.getByRole("note").textContent).toContain(REVIEW_NOTICE);
  });

  it("filters, searches, sorts and pages", async () => {
    list.mockResolvedValue(applicationList([application()], { total: 45, total_pages: 3 }));
    render(<ApplicationDashboard />);
    await screen.findByRole("link", { name: "Machine Learning Engineer" });
    expect(list).toHaveBeenLastCalledWith({ status: [], q: "", sort: "updated", page: 1 });

    await userEvent.click(screen.getByRole("button", { name: /^Interview/ }));
    expect(list).toHaveBeenLastCalledWith({ status: ["interview"], q: "", sort: "updated", page: 1 });
    expect(screen.getByRole("button", { name: /^Interview/ }).getAttribute("aria-pressed")).toBe("true");
    await userEvent.click(screen.getByRole("button", { name: /^Offered/ }));
    expect(list).toHaveBeenLastCalledWith({ status: ["interview", "offered"], q: "", sort: "updated", page: 1 });

    await userEvent.type(screen.getByRole("searchbox", { name: "Search applications" }), "Northwind{Enter}");
    expect(list).toHaveBeenLastCalledWith({ status: ["interview", "offered"], q: "Northwind", sort: "updated", page: 1 });

    await userEvent.selectOptions(screen.getByLabelText("Sort applications"), "next_step");
    expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ sort: "next_step", page: 1 }));

    const pagination = await screen.findByRole("navigation", { name: "Pagination" });
    expect((within(pagination).getByRole("button", { name: /Previous/ }) as HTMLButtonElement).disabled).toBe(true);
    await userEvent.click(within(pagination).getByRole("button", { name: /Next/ }));
    expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 }));

    await userEvent.click(screen.getByRole("button", { name: /^All/ }));
    expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ status: [], page: 1 }));
  });

  it("shows a first-run empty state", async () => {
    list.mockResolvedValue(applicationList([], { counts: {} }));
    render(<ApplicationDashboard />);
    expect(await screen.findByText("No applications yet")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Add your first application/ }).getAttribute("href")).toBe("/applications/new");
  });

  it("distinguishes no results for the filters", async () => {
    list.mockResolvedValueOnce(applicationList([application()])).mockResolvedValueOnce(applicationList([]));
    render(<ApplicationDashboard />);
    await userEvent.click(await screen.findByRole("button", { name: /^Rejected/ }));
    expect(await screen.findByText("No applications match these filters.")).toBeTruthy();
  });

  it("shows errors and retries", async () => {
    list.mockRejectedValueOnce(new ApiError(503, "The CareerPilot server is unavailable right now.")).mockResolvedValueOnce(applicationList([application()]));
    render(<ApplicationDashboard />);
    expect((await screen.findByRole("alert")).textContent).toContain("unavailable");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Machine Learning Engineer" })).toBeTruthy();
  });
});
