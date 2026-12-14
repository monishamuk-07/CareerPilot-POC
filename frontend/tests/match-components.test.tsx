import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { MatchCard } from "@/components/matches/match-card";
import { ComponentBars, ScoreRing } from "@/components/matches/score-visuals";

import { match } from "./match-fixtures";

describe("ScoreRing", () => {
  it("describes the score and label for screen readers", () => {
    render(<ScoreRing score={72.5} label="good" />);
    expect(screen.getByRole("img", { name: "Relevance 72.5 out of 100, good match" })).toBeTruthy();
  });
});

describe("ComponentBars", () => {
  it("shows known scores and marks unknown components as not assessed", () => {
    render(<ComponentBars components={match().components} />);
    expect(screen.getByText("86.3/100")).toBeTruthy();
    expect(screen.getByText("80/100")).toBeTruthy();
    expect(screen.getByText("Not assessed")).toBeTruthy();
  });
});

describe("MatchCard", () => {
  it("shows the job, rank, skills, explanation and links", () => {
    render(<MatchCard match={match()} rank={3} />);
    const card = screen.getByRole("article", { name: "Backend Engineer" });
    expect(within(card).getByText("Rank 3")).toBeTruthy();
    expect(within(card).getByText("Acme")).toBeTruthy();
    expect(within(card).getByText("FastAPI")).toBeTruthy();
    expect(within(card).getByText("Kubernetes")).toBeTruthy();
    expect(within(card).getByText("Your profile shows 4 of 5 required skills.")).toBeTruthy();
    expect(within(card).getByRole("link", { name: "View job" }).getAttribute("href")).toBe("/jobs/job-1");
    expect(within(card).getByRole("link", { name: /Why this match/ }).getAttribute("href")).toBe("/matches/match-1");
  });

  it("flags a stale match with its reasons", () => {
    render(<MatchCard match={match({ is_stale: true, stale_reasons: ["job_changed"] })} />);
    expect(screen.getByText(/Out of date: job details changed/)).toBeTruthy();
    expect(screen.queryByText(/Rank/)).toBeNull();
  });

  it("handles missing company and location", () => {
    const base = match();
    render(<MatchCard match={{ ...base, job: { ...base.job, company_name: null, location: null, country: null } }} />);
    expect(screen.getByText("Company not stated")).toBeTruthy();
    expect(screen.getByText("Location not stated")).toBeTruthy();
  });
});
