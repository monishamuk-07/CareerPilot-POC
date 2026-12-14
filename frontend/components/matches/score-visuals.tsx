import { cn } from "@/lib/cn";
import { COMPONENT_TEXT, LABEL_STYLES, LABEL_TEXT, formatScore } from "@/lib/match-format";
import type { ComponentName, MatchLabel, ScoreComponent } from "@/types/match";

const ORDER: readonly ComponentName[] = ["semantic", "skills", "experience"];

/** Circular score gauge. The number and label are text, so the colour is never the only cue. */
export function ScoreRing({ score, label, size = "md" }: { score: number; label: MatchLabel; size?: "md" | "lg" }) {
  const radius = 26;
  const circumference = 2 * Math.PI * radius;
  const filled = (Math.max(0, Math.min(100, score)) / 100) * circumference;
  const box = size === "lg" ? "size-28" : "size-[4.5rem]";
  return (
    <div
      role="img"
      aria-label={`Relevance ${formatScore(score)} out of 100, ${LABEL_TEXT[label].toLowerCase()}`}
      className={cn("relative shrink-0", box)}
    >
      <svg viewBox="0 0 64 64" className="size-full -rotate-90" aria-hidden>
        <circle cx="32" cy="32" r={radius} className="fill-none stroke-slate-100" strokeWidth="7" />
        <circle
          cx="32"
          cy="32"
          r={radius}
          className={cn("fill-none transition-[stroke-dasharray]", LABEL_STYLES[label].stroke)}
          strokeWidth="7"
          strokeLinecap="round"
          strokeDasharray={`${filled} ${circumference}`}
        />
      </svg>
      <span
        className={cn(
          "absolute inset-0 flex items-center justify-center font-semibold text-slate-900 tabular-nums",
          size === "lg" ? "text-2xl" : "text-lg",
        )}
        aria-hidden
      >
        {Math.round(score)}
      </span>
    </div>
  );
}

export function LabelBadge({ label }: { label: MatchLabel }) {
  return (
    <span className={cn("rounded-md px-2 py-0.5 text-xs font-semibold ring-1", LABEL_STYLES[label].badge)}>
      {LABEL_TEXT[label]}
    </span>
  );
}

/** One bar per score component, with its weight and the points it adds to the overall score. */
export function ComponentBars({
  components,
  showContribution = false,
}: {
  components: Record<ComponentName, ScoreComponent>;
  showContribution?: boolean;
}) {
  return (
    <dl className="space-y-2.5">
      {ORDER.map((name) => {
        const component = components[name];
        const known = component.status === "known" && component.score !== null;
        const weight = Math.round(component.weight * 100);
        return (
          <div key={name}>
            <div className="flex items-baseline justify-between gap-3 text-xs">
              <dt className="font-medium text-slate-700">
                {COMPONENT_TEXT[name].name} <span className="font-normal text-slate-400">· {weight}% weight</span>
              </dt>
              <dd className={known ? "font-semibold text-slate-900 tabular-nums" : "text-slate-500 italic"}>
                {known ? `${formatScore(component.score as number)}/100` : "Not assessed"}
                {showContribution && (
                  <span className="ml-1.5 font-normal text-slate-400 not-italic">
                    (+{formatScore(component.contribution)} pts)
                  </span>
                )}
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
              {known && (
                <div className="h-full rounded-full bg-blue-500" style={{ width: `${component.score}%` }} />
              )}
            </div>
          </div>
        );
      })}
    </dl>
  );
}
