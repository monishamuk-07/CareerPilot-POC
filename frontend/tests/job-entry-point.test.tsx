import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { JobDetailView } from "@/components/jobs/job-detail";
import { createApplication } from "@/lib/application-api";
import { getJob } from "@/lib/job-api";
import type { JobDetail } from "@/types/job";

import { applicationDetail } from "./application-fixtures";
import { job } from "./match-fixtures";

const navigation = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: navigation.push, replace: vi.fn(), prefetch: vi.fn() }),
  useParams: () => ({ jobId: "job-1" }),
}));
vi.mock("@/lib/job-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/job-api")>();
  return { ...actual, getJob: vi.fn() };
});
vi.mock("@/lib/application-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/application-api")>();
  return { ...actual, createApplication: vi.fn() };
});

function jobDetail(): JobDetail {
  return {
    ...job({ id: "job-1", title: "Backend Engineer" }),
    description: "Build APIs.",
    responsibilities: [],
    required_skills: [],
    preferred_skills: [],
    company_website: null,
    source_url: null,
    last_seen_at: null,
    deactivated_at: null,
    field_sources: {},
    sources: [],
  };
}

beforeEach(() => {
  navigation.push.mockReset();
  vi.mocked(getJob).mockReset().mockResolvedValue(jobDetail());
  vi.mocked(createApplication).mockReset();
});

describe("Job page entry point", () => {
  it("tracks the job from its page", async () => {
    vi.mocked(createApplication).mockResolvedValue({ application: applicationDetail({ id: "app-8" }), created: true });
    render(<JobDetailView />);
    await userEvent.click(await screen.findByRole("button", { name: /Track application/ }));
    expect(createApplication).toHaveBeenCalledWith({ job_id: "job-1" });
    expect(navigation.push).toHaveBeenCalledWith("/applications/app-8");
  });
});
