import { CalendarClock, Cpu } from "lucide-react";

import { SkillChips } from "@/components/matches/skill-chips";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { LABEL_ORDER, LABEL_STYLES, LABEL_TEXT } from "@/lib/match-format";
import type { MatchSummary } from "@/types/match";

/** Overview of the user's matches: distribution by label, last update, and common skills. */
export function MatchSummaryPanel({ summary }: { summary: MatchSummary }) {
  const total = summary.total_matches;
  return (
    <section aria-labelledby="match-summary-heading" className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 id="match-summary-heading" className="text-base font-semibold text-slate-900">
          {total.toLocaleString()} {total === 1 ? "matched job" : "matched jobs"}
        </h2>
        <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
          <span className="inline-flex items-center gap-1">
            <CalendarClock className="size-3.5" aria-hidden />
            {summary.last_success_at ? `Updated ${formatDateTime(summary.last_success_at)}` : "Not calculated yet"}
          </span>
          <span className="inline-flex items-center gap-1" title={`${summary.embedding.dimensions}-dimensional embeddings`}>
            <Cpu className="size-3.5" aria-hidden />
            {summary.embedding.model}
          </span>
        </p>
      </div>

      {total > 0 && (
        <>
          <div className="mt-4 flex h-3 overflow-hidden rounded-full bg-slate-100" aria-hidden>
            {LABEL_ORDER.map((label) =>
              summary.by_label[label] > 0 ? (
                <div
                  key={label}
                  className={LABEL_STYLES[label].bar}
                  style={{ width: `${(summary.by_label[label] / total) * 100}%` }}
                />
              ) : null,
            )}
          </div>
          <ul className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4" aria-label="Matches by strength">
            {LABEL_ORDER.map((label) => (
              <li key={label} className="flex items-center gap-2">
                <span className={cn("size-2.5 rounded-full", LABEL_STYLES[label].bar)} aria-hidden />
                <span className="text-slate-600">{LABEL_TEXT[label]}</span>
                <span className="ml-auto font-semibold text-slate-900 tabular-nums sm:ml-0">{summary.by_label[label]}</span>
              </li>
            ))}
          </ul>
        </>
      )}

      {(summary.top_matched_skills.length > 0 || summary.top_missing_skills.length > 0) && (
        <div className="mt-5 grid gap-4 border-t border-slate-100 pt-4 md:grid-cols-2">
          {summary.top_matched_skills.length > 0 && (
            <div>
              <h3 className="mb-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">Your skills in demand</h3>
              <SkillChips skills={summary.top_matched_skills.map((item) => item.name)} kind="matched" label="Skills of yours that your top matches ask for" />
            </div>
          )}
          {summary.top_missing_skills.length > 0 && (
            <div>
              <h3 className="mb-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">Most requested gaps</h3>
              <SkillChips skills={summary.top_missing_skills.map((item) => item.name)} kind="missing" label="Skills your top matches ask for that your profile does not show" />
            </div>
          )}
        </div>
      )}

      <p className="mt-4 text-xs text-slate-500">
        Scores estimate how relevant a job is to your profile. They are not the chance of being hired.
      </p>
    </section>
  );
}
