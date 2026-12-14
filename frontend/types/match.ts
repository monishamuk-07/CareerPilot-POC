import type { EmploymentType, JobSummary, WorkplaceType } from "@/types/job";

/** Job match types (mirror backend/app/schemas/match.py). Scores are relevance estimates, 0-100. */

export type MatchLabel = "strong" | "good" | "fair" | "low";
export type MatchSort = "score" | "newest";
export type ComponentName = "semantic" | "skills" | "experience";
export type StaleReason = "profile_changed" | "job_changed" | "scoring_changed" | "model_changed";
export type ProfileGap = "skills" | "work_experience" | "work_dates";
export type SkillEvidence = "skills" | "experience" | "projects" | "certifications" | "summary";

export interface ScoreComponent {
  score: number | null;
  status: "known" | "unknown";
  weight: number;
  contribution: number;
}

export interface MatchItem {
  id: string;
  job: JobSummary;
  overall_score: number;
  label: MatchLabel;
  components: Record<ComponentName, ScoreComponent>;
  matched_skills: string[];
  missing_skills: string[];
  weak_skills: string[];
  explanation: string[];
  unknown_components: ComponentName[];
  data_completeness: number;
  is_stale: boolean;
  stale_reasons: StaleReason[];
  computed_at: string;
}

export interface SkillRow {
  skill: string;
  status: "matched" | "weak" | "missing";
  evidence: SkillEvidence[];
}

export interface RelevantRole {
  job_title: string | null;
  company: string | null;
  start_date: string | null;
  end_date: string | null;
  is_current: boolean;
  shared_skills: string[];
  shared_title_terms: string[];
}

export type ExperienceFit = "meets" | "above_range" | "below" | "ambiguous" | "job_unspecified" | "candidate_unknown";

export interface MatchDetail extends MatchItem {
  similarity: number;
  skills: {
    status: "known" | "unknown";
    basis: "required" | "required_and_preferred" | "preferred" | "mentioned" | "none";
    score: number | null;
    required: SkillRow[];
    preferred: SkillRow[];
    note: string | null;
  };
  experience: {
    status: "known" | "unknown";
    fit: ExperienceFit;
    score: number | null;
    required_min_years: number | null;
    required_max_years: number | null;
    candidate_min_years: number;
    candidate_max_years: number | null;
    candidate_exact: boolean;
    undated_entries: number;
    relevant_roles: RelevantRole[];
    note: string | null;
  };
  candidate_unrecognised_skills: string[];
  formula: MatchFormula;
}

export interface MatchFormula {
  weights: Record<ComponentName, number>;
  unknown_component_score: number;
  semantic_floor: number;
  semantic_ceiling: number;
  scoring_version: string;
  description: string;
}

export interface MatchList {
  items: MatchItem[];
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  sort: MatchSort;
}

export interface MatchRun {
  id: string;
  status: "queued" | "running" | "succeeded" | "failed";
  trigger: "manual" | "scheduled" | "cli";
  attempts: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  jobs_considered: number;
  jobs_embedded: number;
  matches_saved: number;
  matches_removed: number;
  error_code: string | null;
  error_message: string | null;
}

export interface RefreshAccepted {
  run: MatchRun;
  created: boolean;
  mode: "celery" | "inline";
}

export interface MatchSummary {
  has_profile: boolean;
  profile_ready: boolean;
  profile_gaps: ProfileGap[];
  total_matches: number;
  by_label: Record<MatchLabel, number>;
  stale_matches: number;
  stale_reasons: StaleReason[];
  last_run: MatchRun | null;
  active_run: MatchRun | null;
  last_success_at: string | null;
  top_matched_skills: { name: string; count: number }[];
  top_missing_skills: { name: string; count: number }[];
  active_jobs: number;
  embedding: { provider: string; model: string; dimensions: number };
  formula: MatchFormula;
}

/** The dashboard's filter and paging state (kept in the URL). */
export interface MatchQuery {
  sort: MatchSort;
  label: MatchLabel[];
  workplace_type: WorkplaceType[];
  employment_type: EmploymentType[];
  page: number;
}
