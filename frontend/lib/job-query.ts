import type { EmploymentType, JobQuery, JobScope, JobSort, WorkplaceType } from "@/types/job";

/** Reads and validates the jobs page's search state from the URL. Invalid values are dropped. */

const EMPLOYMENT: readonly EmploymentType[] = ["full_time", "part_time", "contract", "temporary", "internship", "unknown"];
const WORKPLACE: readonly WorkplaceType[] = ["remote", "hybrid", "onsite", "unknown"];

export const EMPTY_QUERY: JobQuery = {
  q: "",
  location: "",
  country: "",
  employment_type: [],
  workplace_type: [],
  experience_min: "",
  experience_max: "",
  salary_min: "",
  salary_currency: "",
  posted_within_days: "",
  source: [],
  scope: "all",
  sort: "newest",
  page: 1,
};

function intString(value: string | null, max: number): string {
  if (!value || !/^\d{1,9}$/.test(value)) return "";
  return Number(value) <= max ? String(Number(value)) : "";
}

export function parseJobQuery(params: URLSearchParams): JobQuery {
  const scope = params.get("scope");
  const sort = params.get("sort");
  const page = Number(params.get("page") ?? "1");
  return {
    q: (params.get("q") ?? "").slice(0, 200),
    location: (params.get("location") ?? "").slice(0, 100),
    country: /^[A-Za-z]{2}$/.test(params.get("country") ?? "") ? (params.get("country") as string).toUpperCase() : "",
    employment_type: params.getAll("employment_type").filter((value): value is EmploymentType =>
      (EMPLOYMENT as readonly string[]).includes(value),
    ),
    workplace_type: params.getAll("workplace_type").filter((value): value is WorkplaceType =>
      (WORKPLACE as readonly string[]).includes(value),
    ),
    experience_min: intString(params.get("experience_min"), 40),
    experience_max: intString(params.get("experience_max"), 40),
    salary_min: intString(params.get("salary_min"), 10_000_000),
    salary_currency: /^[A-Za-z]{3}$/.test(params.get("salary_currency") ?? "")
      ? (params.get("salary_currency") as string).toUpperCase()
      : "",
    posted_within_days: intString(params.get("posted_within_days"), 365),
    source: params.getAll("source").filter((value) => /^[a-z0-9]{1,30}$/.test(value)).slice(0, 10),
    scope: (["all", "shared", "mine"] as const).includes(scope as JobScope) ? (scope as JobScope) : "all",
    sort: (["newest", "relevance"] as const).includes(sort as JobSort) ? (sort as JobSort) : "newest",
    page: Number.isInteger(page) && page >= 1 && page <= 1000 ? page : 1,
  };
}

export function activeFilterCount(query: JobQuery): number {
  return [
    query.location,
    query.country,
    query.experience_min || query.experience_max,
    query.salary_min,
    query.salary_currency,
    query.posted_within_days,
    query.scope !== "all" ? "scope" : "",
  ].filter(Boolean).length + query.employment_type.length + query.workplace_type.length + query.source.length;
}
