import { describe, expect, it } from "vitest";

import { toMatchParams } from "@/lib/match-api";
import { EMPTY_MATCH_QUERY, formatScore, hasMatchFilters, joinReasons, parseMatchQuery, years } from "@/lib/match-format";

describe("parseMatchQuery", () => {
  it("defaults to score order, no filters, first page", () => {
    expect(parseMatchQuery(new URLSearchParams())).toEqual(EMPTY_MATCH_QUERY);
  });

  it("keeps valid values and drops unknown or duplicate ones", () => {
    const query = parseMatchQuery(
      new URLSearchParams("sort=newest&label=strong&label=bogus&label=strong&workplace_type=remote&employment_type=x&page=3"),
    );
    expect(query).toEqual({ sort: "newest", label: ["strong"], workplace_type: ["remote"], employment_type: [], page: 3 });
  });

  it.each(["0", "-1", "1.5", "abc", "1001"])("rejects page=%s", (page) => {
    expect(parseMatchQuery(new URLSearchParams({ page })).page).toBe(1);
  });

  it("ignores an invalid sort", () => {
    expect(parseMatchQuery(new URLSearchParams("sort=salary")).sort).toBe("score");
  });

  it("round-trips through toMatchParams", () => {
    const query = { sort: "newest" as const, label: ["good" as const], workplace_type: ["hybrid" as const], employment_type: ["contract" as const], page: 2 };
    expect(parseMatchQuery(toMatchParams(query))).toEqual(query);
    expect(toMatchParams(EMPTY_MATCH_QUERY).toString()).toBe("");
  });
});

describe("formatting", () => {
  it("formats scores and years", () => {
    expect(formatScore(85)).toBe("85");
    expect(formatScore(85.84)).toBe("85.8");
    expect(years(1)).toBe("1 year");
    expect(years(2.5)).toBe("2.5 years");
  });

  it("joins stale reasons into a sentence", () => {
    expect(joinReasons([])).toBe("");
    expect(joinReasons(["profile_changed"])).toBe("your profile changed");
    expect(joinReasons(["profile_changed", "job_changed", "model_changed"])).toBe(
      "your profile changed, job details changed and the matching model changed",
    );
  });

  it("detects active filters", () => {
    expect(hasMatchFilters(EMPTY_MATCH_QUERY)).toBe(false);
    expect(hasMatchFilters({ ...EMPTY_MATCH_QUERY, workplace_type: ["remote"] })).toBe(true);
  });
});
