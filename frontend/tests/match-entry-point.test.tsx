import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MatchDetailView } from "@/components/matches/match-detail";
import { ApiError } from "@/lib/api-client";
import { createApplication } from "@/lib/application-api";
import { getMatch } from "@/lib/match-api";
import type { MatchDetail } from "@/types/match";

import { applicationDetail } from "./application-fixtures";
import { job, match } from "./match-fixtures";

const navigation = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: navigation.push, replace: vi.fn(), prefetch: vi.fn() }),
  useParams: () => ({ matchId: "match-1" }),
}));
vi.mock("@/lib/match-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/match-api")>();
  return { ...actual, getMatch: vi.fn() };
});
vi.mock("@/lib/application-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/application-api")>();
  return { ...actual, createApplication: vi.fn() };
});

function matchDetail(): MatchDetail {
  return {
    ...match({ job: job({ id: "job-42", title: "Platform Engineer" }) }),
    similarity: 0.81,
    skills: { status: "known", basis: "required", score: 80, required: [], preferred: [], note: null },
    experience: {
      status: "unknown", fit: "candidate_unknown", score: null, required_min_years: null, required_max_years: null,
      candidate_min_years: 0, candidate_max_years: null, candidate_exact: false, undated_entries: 0,
      relevant_roles: [], note: null,
    },
    candidate_unrecognised_skills: [],
    formula: {
      weights: { semantic: 0.6, skills: 0.3, experience: 0.1 },
      unknown_component_score: 50, semantic_floor: 0.25, semantic_ceiling: 0.9, scoring_version: "v1",
      description: "Weighted average of three components.",
    },
  };
}

const create = vi.mocked(createApplication);

beforeEach(() => {
  navigation.push.mockReset();
  create.mockReset();
  vi.mocked(getMatch).mockReset().mockResolvedValue(matchDetail());
});

describe("Match page entry point", () => {
  it("tracks the matched job and opens the new application", async () => {
    create.mockResolvedValue({ application: applicationDetail({ id: "app-11" }), created: true });
    render(<MatchDetailView />);
    expect(await screen.findByRole("heading", { name: "Platform Engineer" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /Track application/ }));
    expect(create).toHaveBeenCalledTimes(1);
    expect(create).toHaveBeenCalledWith({ job_id: "job-42" });
    expect(navigation.push).toHaveBeenCalledWith("/applications/app-11");
  });

  it("opens the existing application when the job is already tracked", async () => {
    create.mockResolvedValue({ application: applicationDetail({ id: "app-3" }), created: false });
    render(<MatchDetailView />);
    await userEvent.click(await screen.findByRole("button", { name: /Track application/ }));
    expect(navigation.push).toHaveBeenCalledWith("/applications/app-3?existing=1");
  });

  it("shows the reason when tracking fails", async () => {
    create.mockRejectedValue(new ApiError(404, "Job not found"));
    render(<MatchDetailView />);
    await userEvent.click(await screen.findByRole("button", { name: /Track application/ }));
    expect((await screen.findByRole("alert")).textContent).toContain("Job not found");
    expect(navigation.push).not.toHaveBeenCalled();
  });
});
