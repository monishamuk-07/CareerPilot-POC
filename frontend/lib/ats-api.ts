import { apiRequest } from "@/lib/api-client";
import type { AnalysisDetail, AnalysisList, AnalyzeAccepted, AnalyzeInput, AtsStatus } from "@/types/ats";

/** Typed wrappers around /api/v1/ats. */

export const ATS_PAGE_SIZE = 10;

export function analyzeResume(input: AnalyzeInput): Promise<AnalyzeAccepted> {
  return apiRequest<AnalyzeAccepted>("/ats/analyze", { method: "POST", body: input });
}

export function listAnalyses(
  options: { page?: number; resumeId?: string; status?: AtsStatus[] } = {},
): Promise<AnalysisList> {
  const params = new URLSearchParams({ page_size: String(ATS_PAGE_SIZE) });
  if (options.page && options.page > 1) params.set("page", String(options.page));
  if (options.resumeId) params.set("resume_id", options.resumeId);
  for (const status of options.status ?? []) params.append("status", status);
  return apiRequest<AnalysisList>(`/ats/analyses?${params.toString()}`);
}

export function getAnalysis(id: string): Promise<AnalysisDetail> {
  return apiRequest<AnalysisDetail>(`/ats/analyses/${encodeURIComponent(id)}`);
}

/** Runs a failed analysis again in place. */
export function retryAnalysis(id: string): Promise<AnalyzeAccepted> {
  return apiRequest<AnalyzeAccepted>(`/ats/analyses/${encodeURIComponent(id)}/retry`, { method: "POST" });
}

/** Analyses the same resume and job again as a new history entry (for outdated results). */
export function rerunAnalysis(id: string): Promise<AnalyzeAccepted> {
  return apiRequest<AnalyzeAccepted>(`/ats/analyses/${encodeURIComponent(id)}/rerun`, { method: "POST" });
}

export function deleteAnalysis(id: string): Promise<void> {
  return apiRequest<void>(`/ats/analyses/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/** Same-origin PDF download; the browser sends the session cookie and the server checks ownership. */
export function analysisReportUrl(id: string): string {
  return `/api/v1/ats/analyses/${encodeURIComponent(id)}/report`;
}
