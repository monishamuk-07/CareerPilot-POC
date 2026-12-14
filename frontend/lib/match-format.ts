import type { EmploymentType, WorkplaceType } from "@/types/job";
import type {
  ComponentName,
  ExperienceFit,
  MatchLabel,
  MatchQuery,
  MatchSort,
  ProfileGap,
  SkillEvidence,
  StaleReason,
} from "@/types/match";

/** Display text for match data, and the dashboard's URL state. */

export const LABEL_TEXT: Record<MatchLabel, string> = {
  strong: "Strong match",
  good: "Good match",
  fair: "Fair match",
  low: "Low match",
};

/** Text and ring colours per label (each pairs with the label text, so colour is never the only cue). */
export const LABEL_STYLES: Record<MatchLabel, { badge: string; stroke: string; bar: string }> = {
  strong: { badge: "bg-emerald-50 text-emerald-800 ring-emerald-200", stroke: "stroke-emerald-600", bar: "bg-emerald-500" },
  good: { badge: "bg-blue-50 text-blue-800 ring-blue-200", stroke: "stroke-blue-600", bar: "bg-blue-500" },
  fair: { badge: "bg-amber-50 text-amber-900 ring-amber-200", stroke: "stroke-amber-500", bar: "bg-amber-400" },
  low: { badge: "bg-slate-100 text-slate-700 ring-slate-200", stroke: "stroke-slate-400", bar: "bg-slate-300" },
};

export const LABEL_ORDER: readonly MatchLabel[] = ["strong", "good", "fair", "low"];

export const COMPONENT_TEXT: Record<ComponentName, { name: string; help: string }> = {
  semantic: {
    name: "Profile similarity",
    help: "How closely your profile's wording matches the job description, measured with a local language model.",
  },
  skills: { name: "Skill overlap", help: "Share of the job's skills that your profile shows." },
  experience: { name: "Experience", help: "Your dated work experience compared with the years the job asks for." },
};

export const STALE_REASON_TEXT: Record<StaleReason, string> = {
  profile_changed: "your profile changed",
  job_changed: "job details changed",
  scoring_changed: "the scoring settings changed",
  model_changed: "the matching model changed",
};

export const EVIDENCE_TEXT: Record<SkillEvidence, string> = {
  skills: "skills list",
  experience: "work experience",
  projects: "projects",
  certifications: "certifications",
  summary: "summary only",
};

export const PROFILE_GAP_TEXT: Record<ProfileGap, string> = {
  skills: "Your profile lists no skills, so skill overlap will be low.",
  work_experience: "Your profile has no work experience, so experience can't be compared.",
  work_dates: "Some work dates are missing a month, so experience is shown as a range.",
};

export const EXPERIENCE_FIT_TEXT: Record<ExperienceFit, string> = {
  meets: "Meets the requirement",
  above_range: "Above the stated range",
  below: "Below the requirement",
  ambiguous: "Can't tell from your dates",
  job_unspecified: "Not stated by the job",
  candidate_unknown: "No work experience in your profile",
};

export function formatScore(score: number): string {
  return Number.isInteger(score) ? String(score) : score.toFixed(1);
}

export function years(value: number): string {
  const text = Number.isInteger(value) ? String(value) : value.toFixed(1);
  return `${text} ${value === 1 ? "year" : "years"}`;
}

export function joinReasons(reasons: StaleReason[]): string {
  const parts = reasons.map((reason) => STALE_REASON_TEXT[reason]);
  if (parts.length <= 1) return parts.join("");
  return `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
}

// ------------------------------------------------------------------ URL state
const SORTS: readonly MatchSort[] = ["score", "newest"];
const WORKPLACE: readonly WorkplaceType[] = ["remote", "hybrid", "onsite", "unknown"];
const EMPLOYMENT: readonly EmploymentType[] = ["full_time", "part_time", "contract", "temporary", "internship", "unknown"];

export const EMPTY_MATCH_QUERY: MatchQuery = { sort: "score", label: [], workplace_type: [], employment_type: [], page: 1 };

function pick<T extends string>(values: string[], allowed: readonly T[]): T[] {
  return Array.from(new Set(values.filter((value): value is T => (allowed as readonly string[]).includes(value))));
}

/** Read the dashboard state from the URL. Unknown or invalid values are dropped, never sent to the API. */
export function parseMatchQuery(params: URLSearchParams): MatchQuery {
  const sort = params.get("sort");
  const page = Number(params.get("page") ?? "1");
  return {
    sort: (SORTS as readonly string[]).includes(sort ?? "") ? (sort as MatchSort) : "score",
    label: pick(params.getAll("label"), LABEL_ORDER),
    workplace_type: pick(params.getAll("workplace_type"), WORKPLACE),
    employment_type: pick(params.getAll("employment_type"), EMPLOYMENT),
    page: Number.isInteger(page) && page >= 1 && page <= 1000 ? page : 1,
  };
}

export function hasMatchFilters(query: MatchQuery): boolean {
  return query.label.length + query.workplace_type.length + query.employment_type.length > 0;
}
