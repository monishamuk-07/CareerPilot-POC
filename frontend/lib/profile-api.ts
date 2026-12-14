import { apiRequest } from "@/lib/api-client";
import type { CandidateProfile, ProfileUpdate } from "@/types/profile";

export function getCandidateProfile(): Promise<CandidateProfile> {
  return apiRequest<CandidateProfile>("/profiles/me");
}

export function updateCandidateProfile(changes: ProfileUpdate): Promise<CandidateProfile> {
  return apiRequest<CandidateProfile>("/profiles/me", { method: "PATCH", body: changes });
}
