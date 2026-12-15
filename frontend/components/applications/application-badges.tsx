import { ShieldCheck } from "lucide-react";

import { REVIEW_NOTICE, STATUS_STYLES, STATUS_TEXT } from "@/lib/application-format";
import { cn } from "@/lib/cn";
import type { ApplicationStatus } from "@/types/application";

export function ApplicationStatusBadge({ status, className }: { status: ApplicationStatus; className?: string }) {
  return (
    <span className={cn("inline-flex items-center rounded-md px-2 py-0.5 text-xs font-semibold ring-1", STATUS_STYLES[status], className)}>
      {STATUS_TEXT[status]}
    </span>
  );
}

/** The standing reminder that drafts are for the user to check and send themselves. */
export function ReviewNotice({ className }: { className?: string }) {
  return (
    <p
      role="note"
      className={cn(
        "flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-sm font-medium text-amber-900",
        className,
      )}
    >
      <ShieldCheck className="mt-0.5 size-4 shrink-0" aria-hidden />
      {REVIEW_NOTICE}
    </p>
  );
}
