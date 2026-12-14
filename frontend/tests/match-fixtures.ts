import type { JobSummary } from "@/types/job";
import type { MatchItem, MatchList, MatchRun, MatchSummary } from "@/types/match";

/** Small, explicit fixtures for the matching dashboard tests (shaped like the API's responses). */

export function job(overrides: Partial<JobSummary> = {}): JobSummary {
  return {
    id: "job-1",
    title: "Backend Engineer",
    company_name: "Acme",
    location: "Berlin",
    country: "DE",
    employment_type: "full_time",
    workplace_type: "remote",
    experience_min: 3,
    experience_max: null,
    salary_min: null,
    salary_max: null,
    salary_currency: null,
    salary_interval: null,
    salary_is_estimated: false,
    posted_at: null,
    first_seen_at: "2026-12-01T00:00:00Z",
    expires_at: null,
    is_active: true,
    source: "manual",
    source_label: "Added by you",
    attribution: null,
    application_url: null,
    application_url_kind: "none",
    description_excerpt: "Build APIs.",
    description_is_snippet: false,
    skills: ["Python"],
    is_manual: true,
    source_count: 1,
    ...overrides,
  };
}

export function match(overrides: Partial<MatchItem> = {}): MatchItem {
  return {
    id: "match-1",
    job: job(),
    overall_score: 85.8,
    label: "strong",
    components: {
      semantic: { score: 86.3, status: "known", weight: 0.6, contribution: 51.8 },
      skills: { score: 80, status: "known", weight: 0.3, contribution: 24 },
      experience: { score: null, status: "unknown", weight: 0.1, contribution: 5 },
    },
    matched_skills: ["Python", "FastAPI"],
    missing_skills: ["Kubernetes"],
    weak_skills: [],
    explanation: ["Your profile shows 4 of 5 required skills."],
    unknown_components: ["experience"],
    data_completeness: 0.9,
    is_stale: false,
    stale_reasons: [],
    computed_at: "2026-12-10T00:00:00Z",
    ...overrides,
  };
}

export function matchList(items: MatchItem[], overrides: Partial<MatchList> = {}): MatchList {
  return { items, page: 1, page_size: 10, total: items.length, total_pages: 1, sort: "score", ...overrides };
}

export function run(overrides: Partial<MatchRun> = {}): MatchRun {
  return {
    id: "run-1",
    status: "queued",
    trigger: "manual",
    attempts: 0,
    created_at: "2026-12-10T00:00:00Z",
    started_at: null,
    finished_at: null,
    jobs_considered: 0,
    jobs_embedded: 0,
    matches_saved: 0,
    matches_removed: 0,
    error_code: null,
    error_message: null,
    ...overrides,
  };
}

export function summary(overrides: Partial<MatchSummary> = {}): MatchSummary {
  return {
    has_profile: true,
    profile_ready: true,
    profile_gaps: [],
    total_matches: 1,
    by_label: { strong: 1, good: 0, fair: 0, low: 0 },
    stale_matches: 0,
    stale_reasons: [],
    last_run: run({ status: "succeeded", finished_at: "2026-12-10T00:01:00Z" }),
    active_run: null,
    last_success_at: "2026-12-10T00:01:00Z",
    top_matched_skills: [{ name: "Python", count: 1 }],
    top_missing_skills: [{ name: "Kubernetes", count: 1 }],
    active_jobs: 12,
    embedding: { provider: "sentence_transformers", model: "sentence-transformers/all-MiniLM-L6-v2", dimensions: 384 },
    formula: {
      weights: { semantic: 0.6, skills: 0.3, experience: 0.1 },
      unknown_component_score: 50,
      semantic_floor: 0.25,
      semantic_ceiling: 0.9,
      scoring_version: "1-test",
      description: "A job relevance estimate, not a hiring probability.",
    },
    ...overrides,
  };
}
