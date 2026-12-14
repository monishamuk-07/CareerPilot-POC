import { apiRequest } from "@/lib/api-client";
import type { MatchDetail, MatchList, MatchQuery, MatchRun, MatchSummary, RefreshAccepted } from "@/types/match";

/** Typed wrappers around /api/v1/matches. */

export const MATCH_PAGE_SIZE = 10;

export function toMatchParams(query: MatchQuery): URLSearchParams {
  const params = new URLSearchParams();
  if (query.sort !== "score") params.set("sort", query.sort);
  for (const value of query.label) params.append("label", value);
  for (const value of query.workplace_type) params.append("workplace_type", value);
  for (const value of query.employment_type) params.append("employment_type", value);
  if (query.page > 1) params.set("page", String(query.page));
  return params;
}

export function getMatches(query: MatchQuery): Promise<MatchList> {
  const params = toMatchParams(query);
  params.set("page_size", String(MATCH_PAGE_SIZE));
  return apiRequest<MatchList>(`/matches?${params.toString()}`);
}

export function getMatch(id: string): Promise<MatchDetail> {
  return apiRequest<MatchDetail>(`/matches/${encodeURIComponent(id)}`);
}

export function getMatchSummary(): Promise<MatchSummary> {
  return apiRequest<MatchSummary>("/matches/summary");
}

export function getMatchRun(id: string): Promise<MatchRun> {
  return apiRequest<MatchRun>(`/matches/runs/${encodeURIComponent(id)}`);
}

export function refreshMatches(): Promise<RefreshAccepted> {
  return apiRequest<RefreshAccepted>("/matches/refresh", { method: "POST" });
}
