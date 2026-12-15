import type {
  ApplicationDetail,
  ApplicationList,
  ApplicationSummary,
  DocumentDetail,
  DocumentSummary,
} from "@/types/application";

export function application(overrides: Partial<ApplicationSummary> = {}): ApplicationSummary {
  return {
    id: "app-1",
    status: "applied",
    source_type: "custom",
    job_id: null,
    job_available: false,
    job_title: "Machine Learning Engineer",
    company_name: "Northwind AI",
    location: "London",
    application_url: "https://northwind.example/jobs/1",
    resume: { id: "resume-1", original_filename: "ada-resume.pdf", processing_status: "completed" },
    ats_analysis_id: "analysis-1",
    ats_score: 78.4,
    ats_label: "good",
    status_changed_at: "2026-12-10T09:00:00Z",
    applied_at: "2026-12-10T09:00:00Z",
    next_step: "Recruiter screen",
    next_step_at: "2026-12-18T14:00:00Z",
    created_at: "2026-12-01T09:00:00Z",
    updated_at: "2026-12-10T09:00:00Z",
    ...overrides,
  };
}

export function applicationDetail(overrides: Partial<ApplicationDetail> = {}): ApplicationDetail {
  return {
    ...application(),
    job_description: "We are hiring an ML engineer. ".repeat(10),
    notes: "Referred by a friend.",
    events: [
      { id: "e2", from_status: "saved", to_status: "applied", note: "Applied on the careers site.", occurred_at: "2026-12-10T09:00:00Z", created_at: "2026-12-10T09:00:00Z" },
      { id: "e1", from_status: null, to_status: "saved", note: null, occurred_at: "2026-12-01T09:00:00Z", created_at: "2026-12-01T09:00:00Z" },
    ],
    ats_analyses: [
      { id: "analysis-1", status: "succeeded", resume_id: "resume-1", overall_score: 78.4, label: "good", created_at: "2026-12-02T09:00:00Z", linked: true },
    ],
    ...overrides,
  };
}

export function applicationList(items: ApplicationSummary[], overrides: Partial<ApplicationList> = {}): ApplicationList {
  return {
    items,
    page: 1,
    page_size: 20,
    total: items.length,
    total_pages: 1,
    counts: { saved: 2, applied: 1, interview: 1 },
    ...overrides,
  };
}

export function documentSummary(overrides: Partial<DocumentSummary> = {}): DocumentSummary {
  return {
    id: "doc-1",
    application_id: "app-1",
    kind: "cover_letter",
    version: 1,
    status: "succeeded",
    method: "ai",
    is_edited: false,
    is_stale: false,
    stale_reasons: [],
    is_stalled: false,
    can_retry: false,
    error_code: null,
    error_message: null,
    attempts: 1,
    created_at: "2026-12-12T10:00:00Z",
    started_at: "2026-12-12T10:00:00Z",
    finished_at: "2026-12-12T10:00:05Z",
    ...overrides,
  };
}

export const LETTER_TEXT =
  "Dear Jordan Avery,\n\nI am applying for the Machine Learning Engineer role at Northwind AI.\n\nAt Visionary AI Ltd I trained and deployed PyTorch models serving 3 million predictions per day. I built MLflow experiment tracking for 12 data scientists.\n\nSincerely,\nPriya Raman";

export function documentDetail(overrides: Partial<DocumentDetail> = {}): DocumentDetail {
  return {
    ...documentSummary(),
    options: { tone: "professional", length: "medium", focus_skills: [], recipient_role: null, recipient_name: "Jordan Avery" },
    content: {
      paragraphs: [
        [{ text: "I am applying for the Machine Learning Engineer role at Northwind AI.", fact_ids: [], flags: [] }],
        [
          { text: "At Visionary AI Ltd I trained and deployed PyTorch models serving 3 million predictions per day.", fact_ids: ["role-1", "role-1-b1"], flags: [] },
          { text: "I built MLflow experiment tracking for 12 data scientists.", fact_ids: ["role-1-b2"], flags: [] },
        ],
      ],
    },
    facts: {
      "role-1": "Machine Learning Engineer at Visionary AI Ltd (2021-03 to present)",
      "role-1-b1": "Trained and deployed PyTorch computer vision models serving 3 million predictions per day",
      "role-1-b2": "Built MLflow experiment tracking and a model registry for 12 data scientists",
    },
    generated_text: LETTER_TEXT,
    edited_text: null,
    text: LETTER_TEXT,
    validation: { accepted: 3, rejected: 0, reasons: {}, needs_input: false },
    needs_input: false,
    source_resume: "ada-resume.pdf",
    review_required: false,
    llm_model: "fake-model",
    edited_at: null,
    ...overrides,
  };
}
