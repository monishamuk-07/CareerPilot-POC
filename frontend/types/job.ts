/** Job discovery types, mirroring backend/app/schemas/job.py. */

export type EmploymentType = "full_time" | "part_time" | "contract" | "temporary" | "internship" | "unknown";
export type WorkplaceType = "remote" | "hybrid" | "onsite" | "unknown";
export type ApplicationUrlKind = "employer" | "aggregator" | "unverified" | "none";
export type SalaryInterval = "year" | "month" | "week" | "day" | "hour";
export type JobSort = "newest" | "relevance";
export type JobScope = "all" | "shared" | "mine";
export type FieldOrigin = "source" | "extracted" | "config" | "user";

export interface JobSummary {
  id: string;
  title: string;
  company_name: string | null;
  location: string | null;
  country: string | null;
  employment_type: EmploymentType;
  workplace_type: WorkplaceType;
  experience_min: number | null;
  experience_max: number | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  salary_interval: SalaryInterval | null;
  salary_is_estimated: boolean;
  posted_at: string | null;
  first_seen_at: string;
  expires_at: string | null;
  is_active: boolean;
  source: string;
  source_label: string;
  attribution: string | null;
  application_url: string | null;
  application_url_kind: ApplicationUrlKind;
  description_excerpt: string;
  description_is_snippet: boolean;
  skills: string[];
  is_manual: boolean;
  source_count: number;
}

export interface JobSourceListing {
  source: string;
  source_label: string;
  source_job_id: string;
  source_url: string | null;
  application_url: string | null;
  match_method: "new" | "url" | "content";
  is_active: boolean;
  first_seen_at: string;
  last_seen_at: string;
  removed_at: string | null;
  attribution: string | null;
}

export interface FieldSource {
  origin: FieldOrigin;
  source: string;
}

export interface JobDetail extends JobSummary {
  description: string;
  responsibilities: string[];
  required_skills: string[];
  preferred_skills: string[];
  company_website: string | null;
  source_url: string | null;
  last_seen_at: string | null;
  deactivated_at: string | null;
  field_sources: Record<string, FieldSource>;
  sources: JobSourceListing[];
}

export interface JobList {
  items: JobSummary[];
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  sort: JobSort;
}

export interface FilterOption {
  value: string;
  label: string;
  count: number;
}

export interface JobFilterOptions {
  countries: FilterOption[];
  employment_types: FilterOption[];
  workplace_types: FilterOption[];
  sources: FilterOption[];
  salary_currencies: FilterOption[];
  total_active: number;
}

/** Search state, as kept in the page URL. */
export interface JobQuery {
  q: string;
  location: string;
  country: string;
  employment_type: EmploymentType[];
  workplace_type: WorkplaceType[];
  experience_min: string;
  experience_max: string;
  salary_min: string;
  salary_currency: string;
  posted_within_days: string;
  source: string[];
  scope: JobScope;
  sort: JobSort;
  page: number;
}

export interface ManualJobInput {
  title: string;
  company_name: string;
  description: string;
  location?: string | null;
  country?: string | null;
  employment_type?: EmploymentType | null;
  workplace_type?: WorkplaceType | null;
  application_url?: string | null;
  salary_min?: number | null;
  salary_max?: number | null;
  salary_currency?: string | null;
  salary_interval?: SalaryInterval | null;
}

export interface IngestionRun {
  id: string;
  source: string;
  trigger: string;
  status: "running" | "succeeded" | "partial" | "failed";
  started_at: string;
  finished_at: string | null;
  stats: Record<string, number>;
  error_code: string | null;
  error_message: string | null;
  feed_errors: { feed: string; code: string; retryable: boolean; warning?: boolean }[];
}

export interface JobSourceStatus {
  name: string;
  label: string;
  kind: "ats" | "aggregator";
  requires_credentials: boolean;
  configured: boolean;
  feeds: string[];
  attribution: string | null;
  active_jobs: number;
  last_run: IngestionRun | null;
  last_success_at: string | null;
  running: boolean;
}

export interface JobSources {
  sources: JobSourceStatus[];
  schedule_minutes: number;
  ingestion_mode: "celery" | "inline";
  can_trigger: boolean;
}

export interface IngestAccepted {
  queued: string[];
  skipped: Record<string, string>;
  mode: "celery" | "inline";
}
