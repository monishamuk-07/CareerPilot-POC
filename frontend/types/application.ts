/**
 * Application tracker and copilot drafts returned by /api/v1/applications (Phase 7).
 *
 * Drafts are suggestions for the user to review, edit and send themselves.
 * CareerPilot never sends messages or submits applications.
 */

import type { AtsLabel, AtsStatus } from "@/types/ats";

export type ApplicationStatus = "saved" | "applied" | "assessment" | "interview" | "offered" | "rejected" | "withdrawn";
export type ApplicationSource = "job" | "custom";
export type ApplicationSort = "updated" | "created" | "status_changed" | "next_step";

export interface StatusEvent {
  id: string;
  from_status: ApplicationStatus | null;
  to_status: ApplicationStatus;
  note: string | null;
  occurred_at: string;
  created_at: string;
}

export interface LinkedResume {
  id: string;
  original_filename: string;
  processing_status: string;
}

export interface LinkedAts {
  id: string;
  status: AtsStatus;
  resume_id: string;
  overall_score: number | null;
  label: AtsLabel | null;
  created_at: string;
  linked: boolean;
}

export interface ApplicationSummary {
  id: string;
  status: ApplicationStatus;
  source_type: ApplicationSource;
  job_id: string | null;
  job_available: boolean;
  job_title: string;
  company_name: string | null;
  location: string | null;
  application_url: string | null;
  resume: LinkedResume | null;
  ats_analysis_id: string | null;
  ats_score: number | null;
  ats_label: AtsLabel | null;
  status_changed_at: string;
  applied_at: string | null;
  next_step: string | null;
  next_step_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApplicationList {
  items: ApplicationSummary[];
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  counts: Partial<Record<ApplicationStatus, number>>;
}

export interface ApplicationDetail extends ApplicationSummary {
  job_description: string | null;
  notes: string | null;
  events: StatusEvent[];
  ats_analyses: LinkedAts[];
}

export interface ApplicationCreated {
  application: ApplicationDetail;
  /** False when the job was already tracked: the existing application is returned. */
  created: boolean;
}

interface CreateLinks {
  status?: ApplicationStatus;
  resume_id?: string;
  ats_analysis_id?: string;
  notes?: string;
}

/** Exactly one of job_id or job_description. Job details only go with a pasted description. */
export type ApplicationInput =
  | (CreateLinks & { job_id: string })
  | (CreateLinks & {
      job_description: string;
      job_title: string;
      company_name?: string;
      location?: string;
      application_url?: string;
    });

/** Fields to change; null clears an optional field. */
export interface ApplicationUpdate {
  resume_id?: string | null;
  ats_analysis_id?: string | null;
  notes?: string | null;
  next_step?: string | null;
  next_step_at?: string | null;
  applied_at?: string | null;
  job_title?: string;
  company_name?: string | null;
  location?: string | null;
  application_url?: string | null;
  job_description?: string;
}

export interface StatusChange {
  status: ApplicationStatus;
  note?: string;
  occurred_at?: string;
}

export interface ApplicationQuery {
  status: ApplicationStatus[];
  q: string;
  sort: ApplicationSort;
  page: number;
}

// --------------------------------------------------------------------------- drafts
export type DocumentKind = "cover_letter" | "outreach_linkedin" | "outreach_email" | "interview_prep";
export type DocumentStatus = "queued" | "running" | "succeeded" | "failed";
export type DocumentStaleReason = "profile_changed" | "job_changed" | "job_removed";
export type Tone = "professional" | "warm" | "concise" | "enthusiastic";
export type DraftLength = "short" | "medium" | "long";
export type RecipientRole = "recruiter" | "hiring_manager" | "engineer" | "other";
export type ExportFormat = "txt" | "docx" | "pdf";

export interface GenerationOptions {
  tone: Tone;
  length: DraftLength;
  focus_skills: string[];
  recipient_role: RecipientRole | null;
  /** Shown in the draft; never sent to the AI. */
  recipient_name: string | null;
}

/** A checked statement and the profile facts it rests on. */
export interface DraftSentence {
  text: string;
  fact_ids: string[];
  flags: string[];
}

export interface InterviewQuestion {
  question: string;
  category: "technical" | "behavioral" | "role";
  requirement: string | null;
  answer_points: DraftSentence[];
}

export interface InterviewGap {
  requirement: string;
  question: string;
  advice: string;
}

export interface DraftContent {
  paragraphs?: DraftSentence[][];
  subject?: string | null;
  sentences?: DraftSentence[];
  questions?: InterviewQuestion[];
  gaps?: InterviewGap[];
}

export interface DraftValidation {
  accepted?: number;
  rejected?: number;
  reasons?: Record<string, number>;
  needs_input?: boolean;
  ai_unavailable?: string;
}

export interface DocumentSummary {
  id: string;
  application_id: string;
  kind: DocumentKind;
  version: number;
  status: DocumentStatus;
  method: "ai" | "rules" | null;
  is_edited: boolean;
  is_stale: boolean;
  stale_reasons: DocumentStaleReason[];
  is_stalled: boolean;
  can_retry: boolean;
  error_code: string | null;
  error_message: string | null;
  attempts: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface DocumentDetail extends DocumentSummary {
  options: GenerationOptions;
  content: DraftContent | null;
  /** The profile facts the draft cites, by id. */
  facts: Record<string, string>;
  generated_text: string | null;
  edited_text: string | null;
  /** What to use: the edited text if any, otherwise the generated text. */
  text: string | null;
  validation: DraftValidation | null;
  needs_input: boolean;
  source_resume: string | null;
  review_required: boolean;
  llm_model: string | null;
  edited_at: string | null;
}

export interface DocumentList {
  items: DocumentSummary[];
}

export interface DocumentAccepted {
  document: DocumentDetail;
  /** False when a draft of this kind was already being written. */
  created: boolean;
  mode: "celery" | "inline";
}

export interface DocumentRequestInput {
  kind: DocumentKind;
  options: Partial<GenerationOptions>;
}
