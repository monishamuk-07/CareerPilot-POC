/** Resume records returned by /api/v1/resumes. Storage paths are never exposed. */

export type ResumeStatus = "uploaded" | "processing" | "completed" | "failed" | "needs_review";

export const TERMINAL_STATUSES: ReadonlySet<ResumeStatus> = new Set([
  "completed",
  "failed",
  "needs_review",
]);

export interface Resume {
  id: string;
  original_filename: string;
  file_type: "pdf" | "docx";
  file_size: number;
  page_count: number | null;
  processing_status: ResumeStatus;
  error_code: string | null;
  extraction_error: string | null;
  can_retry: boolean;
  has_extraction: boolean;
  is_profile_source: boolean;
  created_at: string;
  updated_at: string;
  processed_at: string | null;
}

export interface ResumeList {
  items: Resume[];
  total: number;
}

export interface ResumeStatusInfo {
  id: string;
  processing_status: ResumeStatus;
  error_code: string | null;
  extraction_error: string | null;
  can_retry: boolean;
  has_extraction: boolean;
  is_stalled: boolean;
  updated_at: string;
  processed_at: string | null;
}

export interface UploadPolicy {
  max_upload_bytes: number;
  max_pages: number;
  accepted_extensions: string[];
  accepted_mime_types: string[];
  ai_extraction_enabled: boolean;
}
