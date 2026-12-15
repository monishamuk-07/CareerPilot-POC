import { EXPERIENCE_FIT_TEXT as MATCH_FIT_TEXT } from "@/lib/match-format";
import type {
  AtsComponentName,
  AtsExperienceFit,
  AtsLabel,
  AtsStaleReason,
  AtsStatus,
  CheckStatus,
  EducationResult,
  KeywordMatch,
  RecommendationCategory,
  SkillEvidenceLevel,
} from "@/types/ats";
import type { Resume } from "@/types/resume";

/** Display text for ATS analyses, and the rules for which resumes can be analysed. */

/** Same limits as the server's ATS_JD_MIN_CHARS / ATS_JD_MAX_CHARS defaults (the server re-checks). */
export const JD_MIN_CHARS = 150;
export const JD_MAX_CHARS = 30_000;

/** Failed resumes whose text was extracted but the AI step did not run: analysed from text alone. */
const TEXT_ONLY_CODES = new Set(["llm_not_configured", "llm_timeout", "llm_unavailable", "llm_invalid_output"]);

export type ResumeEligibility = "ready" | "text_only" | "processing" | "unusable";

export function resumeEligibility(resume: Pick<Resume, "processing_status" | "error_code">): ResumeEligibility {
  switch (resume.processing_status) {
    case "completed":
    case "needs_review":
      return "ready";
    case "uploaded":
    case "processing":
      return "processing";
    case "failed":
      return resume.error_code && TEXT_ONLY_CODES.has(resume.error_code) ? "text_only" : "unusable";
  }
}

export const LABEL_TEXT: Record<AtsLabel, string> = {
  strong: "Strong coverage",
  good: "Good coverage",
  fair: "Partial coverage",
  low: "Low coverage",
};

export const LABEL_STYLES: Record<AtsLabel, { badge: string; stroke: string }> = {
  strong: { badge: "bg-emerald-50 text-emerald-800 ring-emerald-200", stroke: "stroke-emerald-600" },
  good: { badge: "bg-blue-50 text-blue-800 ring-blue-200", stroke: "stroke-blue-600" },
  fair: { badge: "bg-amber-50 text-amber-900 ring-amber-200", stroke: "stroke-amber-500" },
  low: { badge: "bg-slate-100 text-slate-700 ring-slate-200", stroke: "stroke-slate-400" },
};

export const STATUS_TEXT: Record<AtsStatus, string> = {
  queued: "Queued",
  running: "Analysing",
  succeeded: "Complete",
  failed: "Failed",
};

export const COMPONENT_TEXT: Record<AtsComponentName, { name: string; help: string }> = {
  keywords: { name: "Keyword coverage", help: "Share of the job's required keywords found in your resume." },
  skills: { name: "Technical skills", help: "Whether the job's skills are shown in your experience or projects, or only listed." },
  experience: { name: "Experience and education", help: "Your dated experience and education compared with what the job states." },
  relevance: { name: "Responsibility relevance", help: "How much of each responsibility your experience and projects already describe." },
  structure: { name: "Resume structure", help: "Text-level checks: sections, dates, contact details, and how cleanly the text was read." },
};

export const COMPONENT_ORDER: readonly AtsComponentName[] = ["keywords", "skills", "experience", "relevance", "structure"];

export const STALE_REASON_TEXT: Record<AtsStaleReason, string> = {
  resume_changed: "the resume changed",
  job_changed: "the job description changed",
  job_removed: "the job was removed",
  scoring_changed: "the scoring method changed",
};

export const MATCH_TYPE_TEXT: Record<KeywordMatch, string> = {
  exact: "Exact match",
  synonym: "Different spelling",
  contextual: "Related term only",
  missing: "Not found",
};

export const EVIDENCE_TEXT: Record<SkillEvidenceLevel, string> = {
  demonstrated: "Shown in experience or projects",
  listed: "Only listed",
  summary_only: "Only in summary",
  missing: "Not found",
};

export const CHECK_TEXT: Record<CheckStatus, string> = {
  pass: "Passed",
  warning: "Review",
  fail: "Problem",
  not_applicable: "Not applicable",
};

export const CATEGORY_TEXT: Record<RecommendationCategory, string> = {
  summary: "Summary",
  skills: "Skills",
  experience: "Experience",
  projects: "Projects",
  keywords: "Keywords",
  section_organization: "Sections",
  formatting: "Formatting",
};

export const EXPERIENCE_FIT_TEXT: Record<AtsExperienceFit, string> = {
  ...MATCH_FIT_TEXT,
  candidate_unknown: "No work experience in your resume",
  no_experience: "No work experience in your resume",
  unrelated: "None of your roles relates to this job",
};

export const EDUCATION_TEXT: Record<EducationResult["status"], string> = {
  meets: "Meets the stated level",
  below: "Below the stated level",
  equivalent_possible: "Below the stated level, but the job accepts equivalent experience",
  missing: "No education found in your resume",
  unrecognised: "Education found, level not recognised",
};

export const ERROR_HINTS: Record<string, string> = {
  queue_unavailable: "The background worker could not be reached. Try again in a moment.",
  database_unavailable: "The database was briefly unavailable. Try again.",
  internal_error: "Something went wrong on our side. Try again.",
  abandoned: "The analysis stopped responding. Try again.",
  jd_no_requirements: "No skills, responsibilities, or requirements could be found in this job description.",
  job_unavailable: "The job is no longer available.",
  resume_unavailable: "The resume was deleted or can no longer be read.",
  resume_scanned: "The resume is scanned or image-only, so it has no text to analyse.",
  resume_unreadable: "No text could be read from the resume.",
  resume_processing: "The resume is being processed again. Try once it has finished.",
};

export function formatScore(score: number): string {
  return Number.isInteger(score) ? String(score) : score.toFixed(1);
}

export function joinReasons(reasons: AtsStaleReason[]): string {
  const parts = reasons.map((reason) => STALE_REASON_TEXT[reason]);
  if (parts.length <= 1) return parts.join("");
  return `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
}

export function analysisTitle(item: { job_title: string | null; source_type: "job" | "custom" }): string {
  return item.job_title ?? (item.source_type === "custom" ? "Pasted job description" : "Job");
}

export function isActive(status: AtsStatus): boolean {
  return status === "queued" || status === "running";
}
