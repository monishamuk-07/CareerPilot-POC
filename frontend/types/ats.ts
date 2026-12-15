/**
 * ATS analyzer records returned by /api/v1/ats.
 *
 * The score is CareerPilot's own "ATS compatibility estimate" of how well a resume's text covers a job
 * description. It is not the score of any employer's applicant tracking system.
 */

import type { ExperienceFit, RelevantRole } from "@/types/match";

export type AtsStatus = "queued" | "running" | "succeeded" | "failed";
export type AtsSource = "job" | "custom";
export type AtsLabel = "strong" | "good" | "fair" | "low";
export type AtsStaleReason = "resume_changed" | "job_changed" | "job_removed" | "scoring_changed";
export type AtsComponentName = "keywords" | "skills" | "experience" | "relevance" | "structure";
export type AtsAIStatus = "disabled" | "succeeded" | "partial" | "failed";
export type Importance = "required" | "preferred" | "mentioned";
export type KeywordMatch = "exact" | "synonym" | "contextual" | "missing";
export type SkillEvidenceLevel = "demonstrated" | "listed" | "summary_only" | "missing";
/** Phase 5 fit values, plus the ATS-only "unrelated" (no role relates to the job) and "no_experience". */
export type AtsExperienceFit = ExperienceFit | "unrelated" | "no_experience";
export type CheckStatus = "pass" | "warning" | "fail" | "not_applicable";
export type RecommendationCategory =
  | "summary"
  | "skills"
  | "experience"
  | "projects"
  | "keywords"
  | "section_organization"
  | "formatting";

export interface AnalysisSummary {
  id: string;
  status: AtsStatus;
  source_type: AtsSource;
  resume_id: string;
  resume_filename: string;
  job_id: string | null;
  job_title: string | null;
  company_name: string | null;
  overall_score: number | null;
  label: AtsLabel | null;
  error_code: string | null;
  error_message: string | null;
  is_stale: boolean;
  stale_reasons: AtsStaleReason[];
  is_stalled: boolean;
  can_retry: boolean;
  ai_status: AtsAIStatus | null;
  attempts: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface AnalysisList {
  items: AnalysisSummary[];
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
}

export interface AnalyzeAccepted {
  analysis: AnalysisSummary;
  created: boolean;
  mode: "celery" | "inline";
}

/** Exactly one of job_id or job_description. Title and company only go with a pasted description. */
export type AnalyzeInput =
  | { resume_id: string; job_id: string }
  | { resume_id: string; job_description: string; job_title?: string; company_name?: string };

export interface AtsComponent {
  name: AtsComponentName;
  score: number | null;
  status: "known" | "unknown";
  weight: number;
  contribution: number;
  explanation: string[];
}

export interface KeywordResult {
  keyword: string;
  kind: "skill" | "domain_term";
  importance: Importance;
  match_type: KeywordMatch;
  credit: number;
  sections: string[];
}

export interface SkillRow {
  skill: string;
  importance: Importance;
  evidence: SkillEvidenceLevel;
  sections: string[];
}

export interface YearsResult {
  status: "known" | "unknown";
  fit?: AtsExperienceFit | null;
  score?: number | null;
  required_min?: number | null;
  required_max?: number | null;
  candidate_min_years?: number | null;
  candidate_max_years?: number | null;
  undated_entries?: number | null;
  note?: string | null;
}

export interface EducationResult {
  status: "meets" | "below" | "equivalent_possible" | "missing" | "unrecognised";
  score: number | null;
  required_level: string;
  allows_equivalent_experience: boolean;
}

export interface ResponsibilityResult {
  responsibility: string;
  status: "covered" | "partial" | "missing";
  overlap: number;
  evidence: "experience" | "projects" | null;
  matched_terms: string[];
}

export interface StructureCheck {
  id: string;
  label: string;
  status: CheckStatus;
  message: string;
  weight: number;
  details: Record<string, unknown>;
}

export interface Recommendation {
  category: RecommendationCategory;
  origin: "rule" | "ai";
  current_content: string | null;
  issue: string;
  suggestion: string;
  reason: string;
  related_requirement: string | null;
  requires_verification: boolean;
}

export interface AIStep {
  status: "succeeded" | "failed" | "skipped";
  code: string | null;
  accepted: number;
  rejected: number;
}

export interface JDRequirements {
  job_title: string | null;
  required_skills: string[];
  preferred_skills: string[];
  technical_keywords: string[];
  programming_languages: string[];
  tools_and_frameworks: string[];
  domain_terms: { term: string; importance: "required" | "preferred"; origin: "rule" | "ai" }[];
  experience: { min_years: number | null; max_years: number | null } | null;
  education: { level: string; text: string; importance: "required" | "preferred"; allows_equivalent_experience: boolean }[];
  responsibilities: string[];
  alternatives: string[][];
  description_is_snippet: boolean;
  ai_enriched: boolean;
  ai_additions: string[];
  warnings: string[];
}

export interface AnalysisDetail extends AnalysisSummary {
  summary: string[];
  components: AtsComponent[];
  keywords: KeywordResult[];
  matched_keywords: string[];
  partial_keywords: string[];
  missing_keywords: string[];
  keyword_basis: "required" | "preferred" | "mentioned" | "none";
  skills: { basis: "required" | "required_and_preferred" | "preferred" | "none"; rows: SkillRow[] };
  experience: { years: YearsResult | null; education: EducationResult | null; relevant_roles: RelevantRole[] };
  responsibilities: ResponsibilityResult[];
  structure_checks: StructureCheck[];
  recommendations: Recommendation[];
  requirements: JDRequirements | null;
  unknown_components: AtsComponentName[];
  unknown_component_value: number | null;
  data_completeness: number | null;
  text_only: boolean;
  ai: {
    status: AtsAIStatus;
    provider: string | null;
    model: string | null;
    jd_enrichment: AIStep | null;
    suggestions: AIStep | null;
  } | null;
  formula: {
    weights: Record<AtsComponentName, number>;
    unknown_component_score: number;
    scoring_version: string;
    description: string;
  };
  limitations: string[];
}
