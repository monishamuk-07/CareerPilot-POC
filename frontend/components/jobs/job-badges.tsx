import { Building2, ExternalLink, Globe, House, Laptop, ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";

import { buttonClasses } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { APPLY_LINK_NOTES, EMPLOYMENT_LABELS, WORKPLACE_LABELS, safeHref } from "@/lib/job-format";
import type { JobSummary, WorkplaceType } from "@/types/job";

const WORKPLACE_ICONS: Record<WorkplaceType, typeof Globe> = {
  remote: Laptop,
  hybrid: House,
  onsite: Building2,
  unknown: Globe,
};

export function Badge({ children, tone = "slate" }: { children: ReactNode; tone?: "slate" | "blue" | "amber" | "red" | "violet" }) {
  const tones = {
    slate: "bg-slate-100 text-slate-700",
    blue: "bg-blue-50 text-blue-700",
    amber: "bg-amber-50 text-amber-800",
    red: "bg-red-50 text-red-700",
    violet: "bg-violet-50 text-violet-700",
  };
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium", tones[tone])}>
      {children}
    </span>
  );
}

export function WorkplaceBadge({ value }: { value: WorkplaceType }) {
  const Icon = WORKPLACE_ICONS[value];
  return (
    <Badge tone={value === "unknown" ? "slate" : "blue"}>
      <Icon className="size-3" aria-hidden />
      {value === "unknown" ? "Workplace not stated" : WORKPLACE_LABELS[value]}
    </Badge>
  );
}

export function EmploymentBadge({ value }: { value: JobSummary["employment_type"] }) {
  return <Badge>{value === "unknown" ? "Job type not stated" : EMPLOYMENT_LABELS[value]}</Badge>;
}

export function StatusBadges({ job }: { job: Pick<JobSummary, "is_active" | "is_manual"> }) {
  return (
    <>
      {!job.is_active && <Badge tone="red">No longer listed</Badge>}
      {job.is_manual && <Badge tone="violet">Added by you</Badge>}
    </>
  );
}

/** Required attribution for aggregator listings (e.g. Adzuna's terms ask for a visible label and link). */
const ATTRIBUTION_LINKS: Record<string, string> = {
  adzuna: "https://www.adzuna.com",
  jooble: "https://jooble.org",
};

export function Attribution({ source, text }: { source: string; text: string | null }) {
  if (!text) return null;
  const href = ATTRIBUTION_LINKS[source];
  return (
    <span className="text-xs text-slate-500">
      {href ? (
        <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="font-medium underline-offset-2 hover:underline">
          {text}
        </a>
      ) : (
        text
      )}
    </span>
  );
}

export function ApplyLink({
  job,
  compact = false,
}: {
  job: Pick<JobSummary, "application_url" | "application_url_kind" | "is_active">;
  compact?: boolean;
}) {
  const href = safeHref(job.application_url);
  if (!href) {
    return <span className="text-sm text-slate-500">No application link provided</span>;
  }
  const unverified = job.application_url_kind === "unverified";
  return (
    <div className={cn("flex flex-col gap-1", compact ? "items-start" : "items-stretch sm:items-start")}>
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer nofollow"
        className={buttonClasses(job.is_active ? "primary" : "secondary", compact ? "h-9 px-3" : "h-10")}
      >
        {job.is_active ? "Apply on original site" : "View original listing"}
        <ExternalLink className="size-4" aria-hidden />
        <span className="sr-only">(opens in a new tab)</span>
      </a>
      {!compact && (
        <span className={cn("flex items-center gap-1 text-xs", unverified ? "text-amber-700" : "text-slate-500")}>
          {unverified && <ShieldAlert className="size-3.5" aria-hidden />}
          {APPLY_LINK_NOTES[job.application_url_kind]}
        </span>
      )}
    </div>
  );
}
