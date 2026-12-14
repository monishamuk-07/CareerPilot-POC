import { apiRequest, apiUpload } from "@/lib/api-client";
import type { Resume, ResumeList, ResumeStatusInfo, UploadPolicy } from "@/types/resume";

/** Typed wrappers around /api/v1/resumes. */

export function getUploadPolicy(): Promise<UploadPolicy> {
  return apiRequest<UploadPolicy>("/resumes/upload-policy");
}

export function uploadResume(
  file: File,
  onProgress?: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<Resume> {
  const form = new FormData();
  form.append("file", file, file.name);
  return apiUpload<Resume>("/resumes/upload", form, { onProgress, signal });
}

export function listResumes(): Promise<ResumeList> {
  return apiRequest<ResumeList>("/resumes");
}

export function getResumeStatus(id: string): Promise<ResumeStatusInfo> {
  return apiRequest<ResumeStatusInfo>(`/resumes/${encodeURIComponent(id)}/status`);
}

export function retryResume(id: string): Promise<Resume> {
  return apiRequest<Resume>(`/resumes/${encodeURIComponent(id)}/retry`, { method: "POST" });
}

export function deleteResume(id: string): Promise<void> {
  return apiRequest<void>(`/resumes/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/** Same-origin download URL; the browser sends the session cookie and the server checks ownership. */
export function resumeDownloadUrl(id: string): string {
  return `/api/v1/resumes/${encodeURIComponent(id)}/download`;
}
