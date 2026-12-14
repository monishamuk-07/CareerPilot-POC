import { CircleDashed, Sparkles, UserCheck } from "lucide-react";

import { cn } from "@/lib/cn";
import type { FieldSource } from "@/types/profile";

const BADGES: Record<FieldSource, { label: string; className: string; Icon: typeof Sparkles; title: string }> = {
  ai: {
    label: "AI-extracted",
    className: "bg-violet-50 text-violet-700",
    Icon: Sparkles,
    title: "Extracted from your resume by AI. Please check it.",
  },
  user: {
    label: "Edited by you",
    className: "bg-emerald-50 text-emerald-700",
    Icon: UserCheck,
    title: "You entered or confirmed this. New resumes will not overwrite it.",
  },
  missing: {
    label: "Not found",
    className: "bg-slate-100 text-slate-600",
    Icon: CircleDashed,
    title: "Not found in your resume. You can add it.",
  },
};

export function SourceBadge({ source, className }: { source: FieldSource; className?: string }) {
  const { label, className: tone, Icon, title } = BADGES[source];
  return (
    <span
      title={title}
      className={cn(
        "inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold",
        tone,
        className,
      )}
    >
      <Icon className="size-3" aria-hidden />
      {label}
    </span>
  );
}

export function MissingValue({ children = "Not found in your resume" }: { children?: string }) {
  return <span className="text-sm italic text-slate-400">{children}</span>;
}
