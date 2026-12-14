import type { EmploymentType, JobSummary, SalaryInterval, WorkplaceType } from "@/types/job";

/** Display helpers for job data. Unknown values return null so callers can say "not stated". */

export const EMPLOYMENT_LABELS: Record<EmploymentType, string> = {
  full_time: "Full-time",
  part_time: "Part-time",
  contract: "Contract",
  temporary: "Temporary",
  internship: "Internship",
  unknown: "Not stated",
};

export const WORKPLACE_LABELS: Record<WorkplaceType, string> = {
  remote: "Remote",
  hybrid: "Hybrid",
  onsite: "On-site",
  unknown: "Not stated",
};

const INTERVAL_LABELS: Record<SalaryInterval, string> = {
  year: "per year",
  month: "per month",
  week: "per week",
  day: "per day",
  hour: "per hour",
};

export function countryName(code: string | null): string | null {
  if (!code) return null;
  try {
    return new Intl.DisplayNames(undefined, { type: "region" }).of(code.toUpperCase()) ?? code;
  } catch {
    return code;
  }
}

function money(value: number, currency: string | null): string {
  if (!currency) return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      maximumFractionDigits: value >= 1000 ? 0 : 2,
    }).format(value);
  } catch {
    return `${value.toLocaleString()} ${currency}`;
  }
}

export function formatSalary(job: Pick<
  JobSummary,
  "salary_min" | "salary_max" | "salary_currency" | "salary_interval"
>): string | null {
  const { salary_min: low, salary_max: high, salary_currency: currency, salary_interval: interval } = job;
  if (low === null && high === null) return null;
  let amount: string;
  if (low !== null && high !== null) {
    amount = low === high ? money(low, currency) : `${money(low, currency)} – ${money(high, currency)}`;
  } else if (low !== null) {
    amount = `From ${money(low, currency)}`;
  } else {
    amount = `Up to ${money(high as number, currency)}`;
  }
  return interval ? `${amount} ${INTERVAL_LABELS[interval]}` : amount;
}

export function formatExperience(min: number | null, max: number | null): string | null {
  if (min === null) return null;
  if (max !== null && max !== min) return `${min}–${max} years`;
  if (max === min) return `${min} ${min === 1 ? "year" : "years"}`;
  return `${min}+ years`;
}

export function relativeDays(iso: string): string {
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 30) return `${days} days ago`;
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(iso));
}

/** "Posted 3 days ago", or "First seen …" when the source gives no posting date. */
export function postedLabel(job: Pick<JobSummary, "posted_at" | "first_seen_at">): string {
  return job.posted_at ? `Posted ${relativeDays(job.posted_at)}` : `First seen ${relativeDays(job.first_seen_at)}`;
}

/** Only http(s) links are ever rendered (the API validates them too). */
export function safeHref(url: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.toString() : null;
  } catch {
    return null;
  }
}

export const APPLY_LINK_NOTES: Record<JobSummary["application_url_kind"], string> = {
  employer: "Opens the employer's own job page.",
  aggregator: "Opens the job search site that listed this job; it forwards you to the employer.",
  unverified: "You added this link. CareerPilot has not checked it.",
  none: "No application link was provided.",
};
