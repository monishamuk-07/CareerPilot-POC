import { CircleAlert, CircleCheck, Clock, LoaderCircle, TriangleAlert } from "lucide-react";

import { cn } from "@/lib/cn";
import type { ResumeStatus } from "@/types/resume";

const STYLES: Record<ResumeStatus, { label: string; className: string; Icon: typeof Clock }> = {
  uploaded: { label: "Queued", className: "bg-slate-100 text-slate-700", Icon: Clock },
  processing: { label: "Processing", className: "bg-blue-50 text-blue-700", Icon: LoaderCircle },
  completed: { label: "Completed", className: "bg-emerald-50 text-emerald-700", Icon: CircleCheck },
  needs_review: { label: "Needs review", className: "bg-amber-50 text-amber-800", Icon: TriangleAlert },
  failed: { label: "Failed", className: "bg-red-50 text-red-700", Icon: CircleAlert },
};

export function StatusBadge({ status }: { status: ResumeStatus }) {
  const { label, className, Icon } = STYLES[status];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold",
        className,
      )}
    >
      <Icon className={cn("size-3.5", status === "processing" && "animate-spin")} aria-hidden />
      {label}
    </span>
  );
}
