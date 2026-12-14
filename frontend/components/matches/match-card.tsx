import { ArrowRight, Briefcase, History, MapPin } from "lucide-react";
import Link from "next/link";

import { Attribution, StatusBadges, WorkplaceBadge } from "@/components/jobs/job-badges";
import { ComponentBars, LabelBadge, ScoreRing } from "@/components/matches/score-visuals";
import { SkillChips } from "@/components/matches/skill-chips";
import { countryName, formatExperience } from "@/lib/job-format";
import { joinReasons } from "@/lib/match-format";
import type { MatchItem } from "@/types/match";

/** One ranked job recommendation: score, components, skills, and the first lines of the explanation. */
export function MatchCard({ match, rank }: { match: MatchItem; rank?: number }) {
  const { job } = match;
  const place = job.location || countryName(job.country) || "Location not stated";
  const experience = formatExperience(job.experience_min, job.experience_max);

  return (
    <article
      aria-labelledby={`match-${match.id}-title`}
      className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm transition hover:border-blue-200 hover:shadow"
    >
      <div className="flex flex-col gap-5 sm:flex-row">
        <div className="flex items-center gap-3 sm:w-28 sm:flex-col sm:items-center sm:text-center">
          <ScoreRing score={match.overall_score} label={match.label} />
          <div className="flex flex-col gap-1 sm:items-center">
            <LabelBadge label={match.label} />
            {rank !== undefined && <span className="text-xs text-slate-500">Rank {rank}</span>}
          </div>
        </div>

        <div className="min-w-0 flex-1 space-y-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0">
              <h3 id={`match-${match.id}-title`} className="text-base font-semibold text-slate-900">
                <Link
                  href={`/matches/${match.id}`}
                  className="rounded hover:text-blue-700 focus-visible:ring-4 focus-visible:ring-blue-500/25 focus-visible:outline-none"
                >
                  {job.title}
                </Link>
              </h3>
              <p className="text-sm font-medium text-slate-700">{job.company_name ?? "Company not stated"}</p>
              <p className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
                <span className="inline-flex items-center gap-1">
                  <MapPin className="size-3.5" aria-hidden />
                  {place}
                </span>
                <span className="inline-flex items-center gap-1">
                  <Briefcase className="size-3.5" aria-hidden />
                  {experience ? `${experience} experience` : "Experience not stated"}
                </span>
              </p>
            </div>
            <div className="flex flex-wrap gap-1.5">
              <StatusBadges job={job} />
              <WorkplaceBadge value={job.workplace_type} />
            </div>
          </div>

          {match.is_stale && (
            <p className="inline-flex items-center gap-1.5 rounded-md bg-amber-50 px-2 py-1 text-xs text-amber-900">
              <History className="size-3.5" aria-hidden />
              Out of date: {joinReasons(match.stale_reasons)} since this was calculated.
            </p>
          )}

          <ComponentBars components={match.components} />

          <div className="space-y-2">
            <SkillChips skills={match.matched_skills} kind="matched" label="Skills you have" limit={8} />
            <SkillChips skills={match.weak_skills} kind="weak" label="Skills only mentioned in your summary" limit={6} />
            <SkillChips skills={match.missing_skills} kind="missing" label="Skills not found in your profile" limit={6} />
          </div>

          {match.explanation.length > 0 && (
            <ul className="space-y-1 text-sm text-slate-600">
              {match.explanation.slice(0, 2).map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
            {job.attribution ? (
              <Attribution source={job.source} text={job.attribution} />
            ) : (
              <span className="text-xs text-slate-500">Source: {job.source_label}</span>
            )}
            <div className="flex flex-wrap gap-4 text-sm font-semibold">
              <Link href={`/jobs/${job.id}`} className="text-slate-600 hover:text-slate-900">
                View job
              </Link>
              <Link href={`/matches/${match.id}`} className="inline-flex items-center gap-1 text-blue-700 hover:text-blue-800">
                Why this match
                <ArrowRight className="size-4" aria-hidden />
              </Link>
            </div>
          </div>
        </div>
      </div>
    </article>
  );
}
