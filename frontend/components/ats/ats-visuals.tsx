import { CircleAlert, CircleCheck, Clock, History, LoaderCircle } from "lucide-react";

import { cn } from "@/lib/cn";
import { COMPONENT_ORDER, COMPONENT_TEXT, LABEL_STYLES, LABEL_TEXT, STATUS_TEXT, formatScore } from "@/lib/ats-format";
import type { AtsComponent, AtsLabel, AtsStatus } from "@/types/ats";

/** Circular gauge for the ATS compatibility estimate. The number and label are text, so colour is never the only cue. */
export function AtsScoreRing({ score, label, size = "md" }: { score: number; label: AtsLabel; size?: "md" | "lg" }) {
  const radius = 26;
  const circumference = 2 * Math.PI * radius;
  const filled = (Math.max(0, Math.min(100, score)) / 100) * circumference;
  return (
    <div
      role="img"
      aria-label={`ATS compatibility estimate ${formatScore(score)} out of 100, ${LABEL_TEXT[label].toLowerCase()}`}
      className={cn("relative shrink-0", size === "lg" ? "size-28" : "size-14")}
    >
      <svg viewBox="0 0 64 64" className="size-full -rotate-90" aria-hidden>
        <circle cx="32" cy="32" r={radius} className="fill-none stroke-slate-100" strokeWidth="7" />
        <circle
          cx="32"
          cy="32"
          r={radius}
          className={cn("fill-none", LABEL_STYLES[label].stroke)}
          strokeWidth="7"
          strokeLinecap="round"
          strokeDasharray={`${filled} ${circumference}`}
        />
      </svg>
      <span
        className={cn(
          "absolute inset-0 flex items-center justify-center font-semibold text-slate-900 tabular-nums",
          size === "lg" ? "text-2xl" : "text-base",
        )}
        aria-hidden
      >
        {Math.round(score)}
      </span>
    </div>
  );
}

export function AtsLabelBadge({ label }: { label: AtsLabel }) {
  return (
    <span className={cn("rounded-md px-2 py-0.5 text-xs font-semibold ring-1", LABEL_STYLES[label].badge)}>
      {LABEL_TEXT[label]}
    </span>
  );
}

const STATUS_STYLES: Record<AtsStatus, { className: string; Icon: typeof Clock }> = {
  queued: { className: "bg-slate-100 text-slate-700", Icon: Clock },
  running: { className: "bg-blue-50 text-blue-700", Icon: LoaderCircle },
  succeeded: { className: "bg-emerald-50 text-emerald-700", Icon: CircleCheck },
  failed: { className: "bg-red-50 text-red-700", Icon: CircleAlert },
};

export function AtsStatusBadge({ status }: { status: AtsStatus }) {
  const { className, Icon } = STATUS_STYLES[status];
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold", className)}>
      <Icon className={cn("size-3.5", status === "running" && "animate-spin")} aria-hidden />
      {STATUS_TEXT[status]}
    </span>
  );
}

export function OutdatedBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-800">
      <History className="size-3.5" aria-hidden />
      Outdated
    </span>
  );
}

/** One bar per component: its 0-100 score, its weight, and the points it adds to the overall estimate. */
export function AtsComponentBars({ components }: { components: AtsComponent[] }) {
  const byName = new Map(components.map((component) => [component.name, component]));
  return (
    <dl className="space-y-3">
      {COMPONENT_ORDER.map((name) => {
        const component = byName.get(name);
        if (!component) return null;
        const known = component.status === "known" && component.score !== null;
        return (
          <div key={name}>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-xs">
              <dt className="font-medium text-slate-700">
                {COMPONENT_TEXT[name].name}{" "}
                <span className="font-normal text-slate-400">· {Math.round(component.weight * 100)}% weight</span>
              </dt>
              <dd className={known ? "font-semibold text-slate-900 tabular-nums" : "text-slate-500 italic"}>
                {known ? `${formatScore(component.score as number)}/100` : "Not assessed"}
                <span className="ml-1.5 font-normal text-slate-400 not-italic">
                  (+{formatScore(component.contribution)} pts)
                </span>
              </dd>
            </div>
            <div
              className={cn(
                "mt-1 h-2 overflow-hidden rounded-full",
                known
                  ? "bg-slate-100"
                  : "bg-[repeating-linear-gradient(135deg,#e2e8f0_0,#e2e8f0_4px,#f8fafc_4px,#f8fafc_8px)]",
              )}
              aria-hidden
            >
              {known && <div className="h-full rounded-full bg-blue-500" style={{ width: `${component.score}%` }} />}
            </div>
            {component.explanation.length > 0 && (
              <ul className="mt-1.5 space-y-0.5 text-xs text-slate-500">
                {component.explanation.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </dl>
  );
}
