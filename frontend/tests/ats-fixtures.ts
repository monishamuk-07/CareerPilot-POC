import type { AnalysisDetail, AnalysisList, AnalysisSummary } from "@/types/ats";
import type { JobList, JobSummary } from "@/types/job";
import type { Resume } from "@/types/resume";

/** Shapes copied from a real API response (values shortened). */

export function summary(overrides: Partial<AnalysisSummary> = {}): AnalysisSummary {
  return {
    id: "analysis-1",
    status: "succeeded",
    source_type: "custom",
    resume_id: "resume-1",
    resume_filename: "ada-resume.pdf",
    job_id: null,
    job_title: "Senior Backend Engineer",
    company_name: "Acme Health",
    overall_score: 81.5,
    label: "strong",
    error_code: null,
    error_message: null,
    is_stale: false,
    stale_reasons: [],
    is_stalled: false,
    can_retry: false,
    ai_status: "disabled",
    attempts: 1,
    created_at: "2026-12-14T16:29:34Z",
    started_at: "2026-12-14T16:29:34Z",
    finished_at: "2026-12-14T16:29:35Z",
    ...overrides,
  };
}

export function detail(overrides: Partial<AnalysisDetail> = {}): AnalysisDetail {
  return {
    ...summary(),
    summary: ["Estimated ATS compatibility: 81.5/100 (strong)."],
    components: [
      { name: "keywords", score: 80, status: "known", weight: 0.3, contribution: 24, explanation: ["4 of 5 required keywords appear in your resume.", "Not found: HIPAA."] },
      { name: "skills", score: 85, status: "known", weight: 0.25, contribution: 21.3, explanation: ["Docker and Kubernetes are only listed."] },
      { name: "experience", score: 100, status: "known", weight: 0.2, contribution: 20, explanation: ["You have about 8.6 years; the job asks for 5+."] },
      { name: "relevance", score: 50, status: "known", weight: 0.15, contribution: 7.5, explanation: ["1 of 3 responsibilities covered."] },
      { name: "structure", score: 90, status: "known", weight: 0.1, contribution: 9, explanation: ["13 of 14 checks passed."] },
    ],
    keywords: [
      { keyword: "Python", kind: "skill", importance: "required", match_type: "exact", credit: 1, sections: ["experience", "skills"] },
      { keyword: "Postgres", kind: "skill", importance: "required", match_type: "synonym", credit: 1, sections: ["skills"] },
      { keyword: "HIPAA", kind: "domain_term", importance: "required", match_type: "missing", credit: 0, sections: [] },
      { keyword: "Apache Kafka", kind: "skill", importance: "preferred", match_type: "missing", credit: 0, sections: [] },
    ],
    matched_keywords: ["Python", "Postgres"],
    partial_keywords: [],
    missing_keywords: ["HIPAA", "Apache Kafka"],
    keyword_basis: "required",
    skills: {
      basis: "required_and_preferred",
      rows: [
        { skill: "Python", importance: "required", evidence: "demonstrated", sections: ["experience", "skills"] },
        { skill: "Docker", importance: "required", evidence: "listed", sections: ["skills"] },
        { skill: "Apache Kafka", importance: "preferred", evidence: "missing", sections: [] },
      ],
    },
    experience: {
      years: { status: "known", fit: "meets", score: 100, required_min: 5, required_max: null, candidate_min_years: 8.6, candidate_max_years: 8.6, undated_entries: 0, note: null },
      education: { status: "meets", score: 100, required_level: "bachelor", allows_equivalent_experience: true },
      relevant_roles: [
        { job_title: "Software Engineer", company: "Difference Corp", start_date: "2018-06", end_date: "2020-12", is_current: false, shared_skills: ["Python"], shared_title_terms: [] },
      ],
    },
    responsibilities: [
      { responsibility: "Mentor engineers and review code", status: "covered", overlap: 0.5, evidence: "experience", matched_terms: ["mentor", "engineers"] },
      { responsibility: "Design REST APIs for patient scheduling", status: "missing", overlap: 0, evidence: null, matched_terms: [] },
    ],
    structure_checks: [
      { id: "contact_info", label: "Contact details", status: "pass", message: "An email address and a phone number were found in the text.", weight: 2, details: {} },
      { id: "measurable_impact", label: "Measurable results", status: "warning", message: "Only 1 of 6 bullets include a number.", weight: 1, details: {} },
      { id: "projects", label: "Projects", status: "not_applicable", message: "No projects section.", weight: 0.5, details: {} },
    ],
    recommendations: [
      {
        category: "keywords",
        origin: "rule",
        current_content: null,
        issue: '"HIPAA" is a required keyword of this job and does not appear in your resume.',
        suggestion: "If you have genuinely used HIPAA, add it to your skills section. If you have not, do not add it.",
        reason: "Applicant tracking systems and recruiters often search for the job's keywords literally.",
        related_requirement: "HIPAA",
        requires_verification: true,
      },
      {
        category: "experience",
        origin: "ai",
        current_content: "Mentored 4 junior engineers.",
        issue: "The bullet does not show an outcome.",
        suggestion: "Describe what the engineers you mentored went on to achieve.",
        reason: "Shows leadership impact.",
        related_requirement: "Mentor engineers and review code",
        requires_verification: false,
      },
    ],
    requirements: null,
    unknown_components: [],
    unknown_component_value: 50,
    data_completeness: 1,
    text_only: false,
    ai: {
      status: "succeeded",
      provider: "fake",
      model: "fake-model",
      jd_enrichment: { status: "succeeded", code: null, accepted: 0, rejected: 0 },
      suggestions: { status: "succeeded", code: null, accepted: 1, rejected: 1 },
    },
    formula: {
      weights: { keywords: 0.3, skills: 0.25, experience: 0.2, relevance: 0.15, structure: 0.1 },
      unknown_component_score: 50,
      scoring_version: "1-abc",
      description: "An independent estimate of how well your resume's text covers this job description. It is not the score of any employer's applicant tracking system.",
    },
    limitations: ["Visual layout is not assessed.", "Scanned or image-only resumes cannot be analysed."],
    ...overrides,
  };
}

export function analysisList(items: AnalysisSummary[], overrides: Partial<AnalysisList> = {}): AnalysisList {
  return { items, page: 1, page_size: 10, total: items.length, total_pages: items.length ? 1 : 0, ...overrides };
}

export function resume(overrides: Partial<Resume> = {}): Resume {
  return {
    id: "resume-1",
    original_filename: "ada-resume.pdf",
    file_type: "pdf",
    file_size: 120_000,
    page_count: 2,
    processing_status: "completed",
    error_code: null,
    extraction_error: null,
    can_retry: false,
    has_extraction: true,
    is_profile_source: true,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    processed_at: "2026-12-01T10:00:10Z",
    ...overrides,
  };
}

export function jobList(items: Partial<JobSummary>[]): JobList {
  const full = items.map(
    (item, index): JobSummary => ({
      id: `job-${index + 1}`,
      title: "Backend Engineer",
      company_name: "Acme",
      location: "Remote",
      country: null,
      employment_type: "full_time",
      workplace_type: "remote",
      experience_min: null,
      experience_max: null,
      salary_min: null,
      salary_max: null,
      salary_currency: null,
      salary_interval: null,
      salary_is_estimated: false,
      posted_at: null,
      first_seen_at: "2026-12-01T10:00:00Z",
      expires_at: null,
      is_active: true,
      source: "manual",
      source_label: "Manual",
      attribution: null,
      application_url: null,
      application_url_kind: "none",
      description_excerpt: "",
      description_is_snippet: false,
      skills: [],
      is_manual: true,
      source_count: 1,
      ...item,
    }),
  );
  return { items: full, page: 1, page_size: 20, total: full.length, total_pages: 1, sort: "newest" };
}
