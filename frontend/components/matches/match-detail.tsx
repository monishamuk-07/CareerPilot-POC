"use client";

import { ArrowLeft, Check, CircleDashed, ExternalLink, History, X } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { TrackApplicationButton } from "@/components/applications/track-application-button";
import { StatusBadges, WorkplaceBadge } from "@/components/jobs/job-badges";
import { ComponentBars, LabelBadge, ScoreRing } from "@/components/matches/score-visuals";
import { Alert } from "@/components/ui/alert";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { formatDateRange, formatDateTime } from "@/lib/format";
import { countryName } from "@/lib/job-format";
import { getMatch } from "@/lib/match-api";
import { COMPONENT_TEXT, EVIDENCE_TEXT, EXPERIENCE_FIT_TEXT, formatScore, joinReasons, years } from "@/lib/match-format";
import type { MatchDetail, SkillRow } from "@/types/match";

type Load = { status: "loading" } | { status: "error"; message: string; notFound: boolean } | { status: "ready"; data: MatchDetail };

export function MatchBackLink() {
  return (
    <Link href="/matches" className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900">
      <ArrowLeft className="size-4" aria-hidden />
      Back to matches
    </Link>
  );
}

function Section({ title, children, description }: { title: string; children: ReactNode; description?: ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
      <h2 className="text-base font-semibold text-slate-900">{title}</h2>
      {description && <p className="mt-1 text-sm text-slate-500">{description}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

const SKILL_STATUS = {
  matched: { icon: Check, text: "In your profile", className: "text-emerald-700" },
  weak: { icon: CircleDashed, text: "Only in your summary", className: "text-amber-700" },
  missing: { icon: X, text: "Not found", className: "text-slate-500" },
} as const;

function SkillTable({ rows, caption }: { rows: SkillRow[]; caption: string }) {
  if (rows.length === 0) return null;
  return (
    <table className="w-full text-sm">
      <caption className="mb-2 text-left text-xs font-semibold tracking-wide text-slate-500 uppercase">{caption}</caption>
      <thead className="sr-only">
        <tr>
          <th scope="col">Skill</th>
          <th scope="col">Status</th>
          <th scope="col">Where it appears in your profile</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100">
        {rows.map((row) => {
          const status = SKILL_STATUS[row.status];
          return (
            <tr key={row.skill}>
              <th scope="row" className="py-2 pr-3 text-left font-medium text-slate-900">
                {row.skill}
              </th>
              <td className={`py-2 pr-3 ${status.className}`}>
                <span className="inline-flex items-center gap-1.5">
                  <status.icon className="size-4" aria-hidden />
                  {status.text}
                </span>
              </td>
              <td className="py-2 text-right text-xs text-slate-500">
                {row.evidence.map((source) => EVIDENCE_TEXT[source]).join(", ")}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function ExperienceSection({ match }: { match: MatchDetail }) {
  const experience = match.experience;
  const required =
    experience.required_min_years === null && experience.required_max_years === null
      ? "Not stated"
      : experience.required_max_years === null
        ? `${experience.required_min_years}+ years`
        : `${experience.required_min_years ?? 0}–${experience.required_max_years} years`;
  const yours = experience.candidate_exact
    ? years(experience.candidate_min_years)
    : experience.candidate_max_years === null
      ? `At least ${years(experience.candidate_min_years)}`
      : `Between ${years(experience.candidate_min_years)} and ${years(experience.candidate_max_years)}`;
  return (
    <Section title="Experience" description={COMPONENT_TEXT.experience.help}>
      <dl className="grid gap-4 sm:grid-cols-3">
        <div>
          <dt className="text-xs font-medium text-slate-500">The job asks for</dt>
          <dd className={experience.required_min_years === null && experience.required_max_years === null ? "mt-1 text-sm text-slate-400" : "mt-1 text-sm font-semibold text-slate-900"}>
            {required}
          </dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-slate-500">Your dated experience</dt>
          <dd className="mt-1 text-sm font-semibold text-slate-900">{yours}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-slate-500">Result</dt>
          <dd className="mt-1 text-sm font-semibold text-slate-900">{EXPERIENCE_FIT_TEXT[experience.fit]}</dd>
        </div>
      </dl>
      {experience.note && <p className="mt-3 text-sm text-slate-500">{experience.note}</p>}
      {experience.undated_entries > 0 && (
        <p className="mt-2 text-sm text-slate-500">
          {experience.undated_entries} work {experience.undated_entries === 1 ? "entry has" : "entries have"} no usable
          dates and could not be counted.
        </p>
      )}
      {experience.relevant_roles.length > 0 && (
        <div className="mt-5">
          <h3 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Relevant roles in your profile</h3>
          <ul className="mt-2 divide-y divide-slate-100">
            {experience.relevant_roles.map((role, index) => (
              <li key={`${role.job_title}-${index}`} className="py-2.5 text-sm">
                <p className="font-medium text-slate-900">
                  {role.job_title ?? "Untitled role"}
                  {role.company && <span className="font-normal text-slate-600"> · {role.company}</span>}
                </p>
                <p className="text-xs text-slate-500">
                  {formatDateRange(role.start_date, role.end_date, role.is_current) ?? "Dates not stated"}
                  {role.shared_skills.length > 0 && ` · Shared skills: ${role.shared_skills.join(", ")}`}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Section>
  );
}

export function MatchDetailView() {
  const { matchId } = useParams<{ matchId: string }>();
  const [state, setState] = useState<Load & { id?: string }>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    getMatch(matchId)
      .then((data) => {
        if (!cancelled) setState({ status: "ready", data, id: matchId });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const notFound = error instanceof ApiError && (error.status === 404 || error.status === 422);
        setState({
          status: "error",
          notFound,
          message: notFound ? "This match does not exist or is no longer available." : error instanceof ApiError ? error.message : "The match could not be loaded.",
          id: matchId,
        });
      });
    return () => {
      cancelled = true;
    };
  }, [matchId]);

  const current = state.id === matchId ? state : ({ status: "loading" } as const);

  if (current.status === "loading") {
    return (
      <div className="flex justify-center py-16">
        <Spinner className="size-5 text-blue-600" label="Loading match" />
      </div>
    );
  }
  if (current.status === "error") {
    return (
      <div className="space-y-4">
        <MatchBackLink />
        <Alert tone="error">{current.message}</Alert>
      </div>
    );
  }

  const match = current.data;
  const { job } = match;
  const place = job.location || countryName(job.country) || "Location not stated";
  const skills = match.skills;
  const basisNote = {
    required: "Compared with the skills the job lists as required.",
    required_and_preferred: "Required skills count for 80% of this score and preferred skills for 20%.",
    preferred: "The job lists only preferred skills, so those were compared.",
    mentioned: "The job has no requirements section, so skills mentioned anywhere in it were compared.",
    none: null,
  }[skills.basis];

  return (
    <div className="space-y-5">
      <MatchBackLink />

      <header className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-center">
          <ScoreRing score={match.overall_score} label={match.label} size="lg" />
          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex flex-wrap gap-1.5">
              <LabelBadge label={match.label} />
              <StatusBadges job={job} />
              <WorkplaceBadge value={job.workplace_type} />
            </div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">{job.title}</h1>
            <p className="text-sm text-slate-600">
              {job.company_name ?? "Company not stated"} · {place}
            </p>
            <p className="text-xs text-slate-500">Calculated {formatDateTime(match.computed_at)}</p>
          </div>
          <Link
            href={`/jobs/${job.id}`}
            className="inline-flex items-center gap-1.5 self-start rounded-lg px-3 py-2 text-sm font-semibold text-blue-700 ring-1 ring-blue-200 hover:bg-blue-50"
          >
            View full job
            <ExternalLink className="size-4" aria-hidden />
          </Link>
          <TrackApplicationButton jobId={job.id} className="self-start" />
        </div>
      </header>

      {!job.is_active && <Alert tone="warning">This job is no longer listed. The match is kept for reference only.</Alert>}
      {match.is_stale && (
        <Alert tone="warning">
          <span className="inline-flex items-center gap-1.5">
            <History className="size-4" aria-hidden />
            This score is out of date because {joinReasons(match.stale_reasons)}. Refresh your matches to recalculate it.
          </span>
        </Alert>
      )}
      {match.unknown_components.length > 0 && (
        <Alert tone="info">
          Some information was not available ({match.unknown_components.map((name) => COMPONENT_TEXT[name].name.toLowerCase()).join(", ")}),
          so {Math.round(match.data_completeness * 100)}% of the score rests on known facts. Missing information is never
          counted as a perfect match.
        </Alert>
      )}

      <Section title="Why this job matches">
        <ul className="list-disc space-y-1.5 pl-5 text-sm text-slate-700">
          {match.explanation.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </Section>

      <Section title="Score breakdown" description="Each part is scored from 0 to 100, then weighted.">
        <ComponentBars components={match.components} showContribution />
        <p className="mt-4 text-xs text-slate-500">
          Overall {formatScore(match.overall_score)} ={" "}
          {(["semantic", "skills", "experience"] as const)
            .map((name) => `${formatScore(match.components[name].contribution)} (${COMPONENT_TEXT[name].name.toLowerCase()})`)
            .join(" + ")}
          .
        </p>
      </Section>

      <Section title="Skills" description={basisNote ?? undefined}>
        {skills.status === "unknown" ? (
          <p className="text-sm text-slate-500">{skills.note ?? "The job does not name skills we can compare."}</p>
        ) : (
          <div className="space-y-5">
            <SkillTable rows={skills.required} caption={skills.basis === "mentioned" ? "Skills mentioned in the job" : "Required"} />
            <SkillTable rows={skills.preferred} caption="Preferred" />
            {skills.note && <p className="text-sm text-slate-500">{skills.note}</p>}
          </div>
        )}
        {match.candidate_unrecognised_skills.length > 0 && (
          <p className="mt-4 text-xs text-slate-500">
            Not compared (not in CareerPilot&apos;s skill list yet): {match.candidate_unrecognised_skills.join(", ")}.
          </p>
        )}
      </Section>

      <ExperienceSection match={match} />

      <details className="rounded-2xl border border-slate-200/80 bg-white p-6 text-sm text-slate-600 shadow-sm">
        <summary className="cursor-pointer font-semibold text-slate-900">How this score is calculated</summary>
        <div className="mt-3 space-y-2">
          <p>{match.formula.description}</p>
          <p>
            Weights: profile similarity {Math.round(match.formula.weights.semantic * 100)}%, skills{" "}
            {Math.round(match.formula.weights.skills * 100)}%, experience {Math.round(match.formula.weights.experience * 100)}%.
            Unknown parts count as {formatScore(match.formula.unknown_component_score)} or the similarity score, whichever is lower.
          </p>
          <p>
            Profile similarity maps the cosine similarity of the two embeddings ({match.similarity.toFixed(3)} here) from{" "}
            {match.formula.semantic_floor} (0 points) to {match.formula.semantic_ceiling} (100 points). Your contact details
            are never part of the text that is compared.
          </p>
          <p className="text-xs text-slate-400">Scoring version {match.formula.scoring_version}</p>
        </div>
      </details>
    </div>
  );
}
