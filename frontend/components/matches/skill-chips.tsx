import { Check, CircleDashed, X } from "lucide-react";

import { cn } from "@/lib/cn";

type Kind = "matched" | "weak" | "missing";

const STYLES: Record<Kind, { className: string; icon: typeof Check; srPrefix: string }> = {
  matched: { className: "bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200", icon: Check, srPrefix: "You have" },
  weak: { className: "bg-amber-50 text-amber-900 ring-1 ring-amber-200", icon: CircleDashed, srPrefix: "Only in your summary" },
  missing: { className: "border border-dashed border-slate-300 bg-white text-slate-600", icon: X, srPrefix: "Not in your profile" },
};

/** A list of skills marked as matched, weakly evidenced, or missing (icon + text, not colour alone). */
export function SkillChips({ skills, kind, label, limit }: { skills: string[]; kind: Kind; label: string; limit?: number }) {
  if (skills.length === 0) return null;
  const shown = limit ? skills.slice(0, limit) : skills;
  const hidden = skills.length - shown.length;
  const { className, icon: Icon, srPrefix } = STYLES[kind];
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label={label}>
      {shown.map((skill) => (
        <li key={skill} className={cn("inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs", className)}>
          <Icon className="size-3" aria-hidden />
          <span className="sr-only">{srPrefix}: </span>
          {skill}
        </li>
      ))}
      {hidden > 0 && <li className="px-1 py-0.5 text-xs text-slate-500">+{hidden} more</li>}
    </ul>
  );
}
