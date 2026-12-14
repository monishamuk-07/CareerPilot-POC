/** Candidate profile with per-field provenance (see backend app/schemas/profile.py). */

export type FieldSource = "ai" | "user" | "missing";

export interface ProfileField<T> {
  value: T;
  source: FieldSource;
  /** What the AI extracted from the source resume, even when the user has overridden it. */
  ai_value: T;
}

export interface WorkExperience {
  company: string | null;
  job_title: string | null;
  employment_type: string | null;
  location: string | null;
  start_date: string | null;
  end_date: string | null;
  is_current: boolean;
  responsibilities: string[];
  achievements: string[];
  technologies: string[];
}

export interface Education {
  institution: string | null;
  degree: string | null;
  specialization: string | null;
  start_year: number | null;
  graduation_year: number | null;
  grade: string | null;
}

export interface Project {
  name: string | null;
  description: string | null;
  technologies: string[];
  contributions: string[];
  results: string[];
}

export interface Certification {
  name: string | null;
  issuer: string | null;
  date: string | null;
}

export const PERSONAL_FIELDS = [
  "full_name",
  "email",
  "phone",
  "location",
  "linkedin_url",
  "github_url",
  "portfolio_url",
] as const;
export type PersonalField = (typeof PERSONAL_FIELDS)[number];

export const SUMMARY_FIELDS = ["headline", "summary"] as const;
export type SummaryField = (typeof SUMMARY_FIELDS)[number];

export const SKILL_CATEGORIES = [
  "programming_languages",
  "frameworks",
  "ai_ml",
  "databases",
  "cloud_devops",
  "tools_platforms",
  "other",
] as const;
export type SkillCategory = (typeof SKILL_CATEGORIES)[number];

export type ListSection = "work_experience" | "education" | "projects" | "certifications" | "achievements";

export type FieldPath =
  | `personal.${PersonalField}`
  | `summary.${SummaryField}`
  | `skills.${SkillCategory}`
  | ListSection;

export interface CandidateProfile {
  schema_version: string;
  has_profile: boolean;
  source_resume: {
    id: string;
    original_filename: string;
    processing_status: string;
    processed_at: string | null;
  } | null;
  review_required: boolean;
  warnings: string[];
  personal: Record<PersonalField, ProfileField<string | null>>;
  summary: Record<SummaryField, ProfileField<string | null>>;
  total_experience: { years: number; months: number; basis: string } | null;
  skills: Record<SkillCategory, ProfileField<string[]>>;
  work_experience: ProfileField<WorkExperience[]>;
  education: ProfileField<Education[]>;
  projects: ProfileField<Project[]>;
  certifications: ProfileField<Certification[]>;
  achievements: ProfileField<string[]>;
  updated_at: string | null;
}

export interface ProfileUpdate {
  personal?: Partial<Record<PersonalField, string | null>>;
  summary?: Partial<Record<SummaryField, string | null>>;
  skills?: Partial<Record<SkillCategory, string[]>>;
  work_experience?: WorkExperience[];
  education?: Education[];
  projects?: Project[];
  certifications?: Certification[];
  achievements?: string[];
  reset?: FieldPath[];
}
