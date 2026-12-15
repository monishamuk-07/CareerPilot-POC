import type {
  ApplicationSort,
  ApplicationStatus,
  DocumentKind,
  DocumentStaleReason,
  DocumentStatus,
  DraftLength,
  RecipientRole,
  Tone,
} from "@/types/application";

/** Display text and small rules for the application tracker and its drafts. */

export const REVIEW_NOTICE = "Review before sending. CareerPilot never sends messages or submits applications.";

/** Pipeline order: used for the filters, the status picker and the counts. */
export const STATUSES: readonly ApplicationStatus[] = [
  "saved",
  "applied",
  "assessment",
  "interview",
  "offered",
  "rejected",
  "withdrawn",
];

export const STATUS_TEXT: Record<ApplicationStatus, string> = {
  saved: "Saved",
  applied: "Applied",
  assessment: "Assessment",
  interview: "Interview",
  offered: "Offered",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
};

export const STATUS_STYLES: Record<ApplicationStatus, string> = {
  saved: "bg-slate-100 text-slate-700 ring-slate-200",
  applied: "bg-blue-50 text-blue-800 ring-blue-200",
  assessment: "bg-violet-50 text-violet-800 ring-violet-200",
  interview: "bg-amber-50 text-amber-900 ring-amber-200",
  offered: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  rejected: "bg-red-50 text-red-800 ring-red-200",
  withdrawn: "bg-slate-50 text-slate-500 ring-slate-200",
};

export const SORT_TEXT: Record<ApplicationSort, string> = {
  updated: "Recently updated",
  created: "Recently added",
  status_changed: "Status changed",
  next_step: "Next step date",
};

export const KINDS: readonly DocumentKind[] = ["cover_letter", "outreach_linkedin", "outreach_email", "interview_prep"];

export const KIND_TEXT: Record<DocumentKind, { tab: string; title: string; description: string }> = {
  cover_letter: {
    tab: "Cover letter",
    title: "Cover letter",
    description: "A letter written only from the facts in your career profile.",
  },
  outreach_linkedin: {
    tab: "LinkedIn",
    title: "LinkedIn message",
    description: "A short connection note (300 characters at most) for you to send yourself.",
  },
  outreach_email: {
    tab: "Email",
    title: "Outreach email",
    description: "An email with a subject line for you to copy into your own mail app.",
  },
  interview_prep: {
    tab: "Interview prep",
    title: "Interview preparation",
    description: "Technical, role and behavioural questions, with answer points from your own experience.",
  },
};

export const DOCUMENT_STATUS_TEXT: Record<DocumentStatus, string> = {
  queued: "Waiting to start",
  running: "Writing",
  succeeded: "Ready to review",
  failed: "Failed",
};

export const TONE_TEXT: Record<Tone, string> = {
  professional: "Professional",
  warm: "Warm",
  concise: "Concise",
  enthusiastic: "Enthusiastic",
};

export const LENGTH_TEXT: Record<DraftLength, string> = { short: "Short", medium: "Medium", long: "Long" };

export const RECIPIENT_TEXT: Record<RecipientRole, string> = {
  recruiter: "Recruiter",
  hiring_manager: "Hiring manager",
  engineer: "Engineer on the team",
  other: "Someone else",
};

export const STALE_TEXT: Record<DocumentStaleReason, string> = {
  profile_changed: "your career profile changed",
  job_changed: "the job description changed",
  job_removed: "the saved job was removed",
};

/** What the user can do about a failed draft. The server's own message is shown alongside. */
export const DOCUMENT_ERROR_HINTS: Record<string, string> = {
  llm_not_configured:
    "AI drafting is not set up on this server. Interview preparation still works with rule-based questions.",
  llm_ungrounded:
    "Nothing was shown because the AI kept writing things your profile does not support. Try again, or add the missing experience to your career profile if it is true.",
  llm_timeout: "The AI service was slow. Try again in a moment.",
  llm_unavailable: "The AI service was unavailable. Try again in a moment.",
  llm_invalid_output: "The AI returned an unusable answer. Try again.",
  queue_unavailable: "The background worker could not be reached. Try again shortly.",
  profile_empty: "Upload a resume or complete your career profile first.",
  job_removed: "The saved job was removed, so there is no description to write from.",
  job_description_missing: "This job has no description to write from. Track it with a pasted description instead.",
};

/** Plain names for the reasons statements were removed by the checker. */
export const REJECTION_TEXT: Record<string, string> = {
  uncited_claim: "claims without a source in your profile",
  unknown_fact: "references to facts that do not exist",
  unsupported_name: "names your profile does not mention",
  unsupported_skill: "skills your profile does not show",
  overstated_years: "overstated years of experience",
  unsupported_number: "numbers your profile does not contain",
  coached_claim: "advice to claim experience you do not have",
  contact_detail: "contact details",
  unknown_placeholder: "unknown placeholders",
  too_long: "overlong statements",
  empty: "empty statements",
};

export function rejectionText(reason: string): string {
  const plain = reason.replace(/^(question|gap)_/, "");
  return REJECTION_TEXT[plain] ?? plain.replaceAll("_", " ");
}

export function isDocumentActive(status: DocumentStatus): boolean {
  return status === "queued" || status === "running";
}

export function joinStale(reasons: DocumentStaleReason[]): string {
  const parts = reasons.map((reason) => STALE_TEXT[reason]);
  if (parts.length <= 1) return parts.join("");
  return `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
}

/** Citation numbers in first-use order, so a draft's sources read [1], [2], [3]... */
export function citationNumbers(factIdLists: string[][]): Map<string, number> {
  const numbers = new Map<string, number>();
  for (const ids of factIdLists) {
    for (const id of ids) {
      if (!numbers.has(id)) numbers.set(id, numbers.size + 1);
    }
  }
  return numbers;
}

/** "Split by commas" for the focus-skills field: trimmed, de-duplicated, at most five. */
export function parseSkills(value: string): string[] {
  const seen = new Set<string>();
  const skills: string[] = [];
  for (const part of value.split(",")) {
    const skill = part.trim().replace(/\s+/g, " ");
    if (skill && !seen.has(skill.toLowerCase())) {
      seen.add(skill.toLowerCase());
      skills.push(skill);
    }
  }
  return skills;
}

export const MAX_FOCUS_SKILLS = 5;
export const MAX_NOTES_CHARS = 10_000;
export const MAX_EVENT_NOTE_CHARS = 1_000;
export const MAX_EDITED_CHARS = 20_000;
export const LINKEDIN_MAX_CHARS = 300;

/** ISO timestamp -> value for <input type="datetime-local"> in the user's time zone. */
export function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

/** <input type="datetime-local"> value -> ISO timestamp with time zone (the server requires one), or null. */
export function fromLocalInput(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

export function formatDate(iso: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(iso));
}

/** Only http(s) links are rendered as links. */
export function safeUrl(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.toString() : null;
  } catch {
    return null;
  }
}
