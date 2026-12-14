import { apiRequest } from "@/lib/api-client";
import type {
  IngestAccepted,
  JobDetail,
  JobFilterOptions,
  JobList,
  JobQuery,
  JobSources,
  ManualJobInput,
} from "@/types/job";

/** Typed wrappers around /api/v1/jobs. */

export const PAGE_SIZE = 20;

/** Build the API query string from the page's search state (empty values are left out). */
export function toSearchParams(query: JobQuery): URLSearchParams {
  const params = new URLSearchParams();
  const single: [string, string][] = [
    ["q", query.q.trim()],
    ["location", query.location.trim()],
    ["country", query.country],
    ["experience_min", query.experience_min],
    ["experience_max", query.experience_max],
    ["salary_min", query.salary_min],
    ["salary_currency", query.salary_currency],
    ["posted_within_days", query.posted_within_days],
  ];
  for (const [key, value] of single) if (value) params.set(key, value);
  for (const value of query.employment_type) params.append("employment_type", value);
  for (const value of query.workplace_type) params.append("workplace_type", value);
  for (const value of query.source) params.append("source", value);
  if (query.scope !== "all") params.set("scope", query.scope);
  if (query.sort !== "newest") params.set("sort", query.sort);
  if (query.page > 1) params.set("page", String(query.page));
  return params;
}

export function searchJobs(query: JobQuery): Promise<JobList> {
  const params = toSearchParams(query);
  params.set("page_size", String(PAGE_SIZE));
  return apiRequest<JobList>(`/jobs?${params.toString()}`);
}

export function getJobFilters(): Promise<JobFilterOptions> {
  return apiRequest<JobFilterOptions>("/jobs/filters");
}

export function getJob(id: string): Promise<JobDetail> {
  return apiRequest<JobDetail>(`/jobs/${encodeURIComponent(id)}`);
}

export function createManualJob(input: ManualJobInput): Promise<JobDetail> {
  return apiRequest<JobDetail>("/jobs/manual", { method: "POST", body: input });
}

export function deleteJob(id: string): Promise<void> {
  return apiRequest<void>(`/jobs/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function getJobSources(): Promise<JobSources> {
  return apiRequest<JobSources>("/jobs/sources");
}

export function startIngestion(sources: string[] = []): Promise<IngestAccepted> {
  return apiRequest<IngestAccepted>("/jobs/ingest", { method: "POST", body: { sources } });
}
