"use client";

import { ArrowLeft, Check, CircleDashed, Download, History, RotateCw, ShieldAlert, Sparkles, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { TrackApplicationButton, TrackPastedLink } from "@/components/applications/track-application-button";
import { AtsComponentBars, AtsLabelBadge, AtsScoreRing, AtsStatusBadge, OutdatedBadge } from "@/components/ats/ats-visuals";
import { Alert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { analysisReportUrl, deleteAnalysis, getAnalysis, rerunAnalysis, retryAnalysis } from "@/lib/ats-api";
import {
  CATEGORY_TEXT,
  CHECK_TEXT,
  COMPONENT_TEXT,
  EDUCATION_TEXT,
  ERROR_HINTS,
  EVIDENCE_TEXT,
  EXPERIENCE_FIT_TEXT,
  MATCH_TYPE_TEXT,
  analysisTitle,
  formatScore,
  isActive,
  joinReasons,
} from "@/lib/ats-format";
import { cn } from "@/lib/cn";
import { formatDateRange, formatDateTime } from "@/lib/format";
import { years } from "@/lib/match-format";
import type { AnalysisDetail, CheckStatus, KeywordResult, Recommendation, SkillRow } from "@/types/ats";

export const POLL_INTERVAL_MS = 2500;

type Load =
  | { status: "loading"; id: string }
  | { status: "error"; id: string; message: string }
  | { status: "ready"; id: string; data: AnalysisDetail };

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
    return "This analysis does not exist or has been deleted.";
  }
  return error instanceof ApiError ? error.message : fallback;
}

function BackLink() {
  return (
    <Link href="/ats" className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900">
      <ArrowLeft className="size-4" aria-hidden />
      Back to ATS check
    </Link>
  );
}

function Section({ title, description, children }: { title: string; description?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm sm:p-6">
      <h2 className="text-base font-semibold text-slate-900">{title}</h2>
      {description && <p className="mt-1 text-sm text-slate-500">{description}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

const MATCH_STYLES: Record<KeywordResult["match_type"], string> = {
  exact: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  synonym: "bg-blue-50 text-blue-800 ring-blue-200",
  contextual: "bg-amber-50 text-amber-900 ring-amber-200",
  missing: "bg-white text-slate-600 ring-slate-300",
};

function KeywordGroup({ title, items }: { title: string; items: KeywordResult[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <h3 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{title}</h3>
      <ul className="mt-2 flex flex-wrap gap-1.5">
        {items.map((item) => (
          <li
            key={item.keyword}
            className={cn("inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium ring-1", MATCH_STYLES[item.match_type])}
          >
            {item.match_type === "missing" ? <X className="size-3.5" aria-hidden /> : <Check className="size-3.5" aria-hidden />}
            {item.keyword}
            <span className="sr-only">: {MATCH_TYPE_TEXT[item.match_type]}</span>
            {item.match_type !== "exact" && item.match_type !== "missing" && (
              <span className="font-normal opacity-80" aria-hidden>
                · {MATCH_TYPE_TEXT[item.match_type].toLowerCase()}
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

const EVIDENCE_STYLES: Record<SkillRow["evidence"], { icon: typeof Check; className: string }> = {
  demonstrated: { icon: Check, className: "text-emerald-700" },
  listed: { icon: CircleDashed, className: "text-blue-700" },
  summary_only: { icon: CircleDashed, className: "text-amber-700" },
  missing: { icon: X, className: "text-slate-500" },
};

function SkillTable({ rows, caption }: { rows: SkillRow[]; caption: string }) {
  if (rows.length === 0) return null;
  return (
    <table className="w-full text-sm">
      <caption className="mb-2 text-left text-xs font-semibold tracking-wide text-slate-500 uppercase">{caption}</caption>
      <thead className="sr-only">
        <tr>
          <th scope="col">Skill</th>
          <th scope="col">Evidence</th>
          <th scope="col">Resume sections</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100">
        {rows.map((row) => {
          const style = EVIDENCE_STYLES[row.evidence];
          return (
            <tr key={row.skill}>
              <th scope="row" className="py-2 pr-3 text-left font-medium text-slate-900">
                {row.skill}
              </th>
              <td className={cn("py-2 pr-3", style.className)}>
                <span className="inline-flex items-center gap-1.5">
                  <style.icon className="size-4" aria-hidden />
                  {EVIDENCE_TEXT[row.evidence]}
                </span>
              </td>
              <td className="hidden py-2 text-right text-xs text-slate-500 sm:table-cell">{row.sections.join(", ")}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

const CHECK_STYLES: Record<CheckStatus, { icon: typeof Check; className: string }> = {
  pass: { icon: Check, className: "text-emerald-700 bg-emerald-50" },
  warning: { icon: CircleDashed, className: "text-amber-800 bg-amber-50" },
  fail: { icon: X, className: "text-red-700 bg-red-50" },
  not_applicable: { icon: CircleDashed, className: "text-slate-500 bg-slate-100" },
};

function RecommendationCard({ item }: { item: Recommendation }) {
  return (
    <li className="rounded-xl border border-slate-200 p-4">
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <span className="rounded-md bg-slate-100 px-2 py-0.5 font-semibold text-slate-700">{CATEGORY_TEXT[item.category]}</span>
        {item.origin === "ai" && (
          <span className="inline-flex items-center gap-1 rounded-md bg-violet-50 px-2 py-0.5 font-semibold text-violet-800">
            <Sparkles className="size-3" aria-hidden />
            AI suggestion
          </span>
        )}
        {item.requires_verification && (
          <span className="inline-flex items-center gap-1 rounded-md bg-amber-50 px-2 py-0.5 font-semibold text-amber-900">
            <ShieldAlert className="size-3" aria-hidden />
            Only if true for you
          </span>
        )}
      </div>
      <p className="mt-2 text-sm font-medium text-slate-900">{item.issue}</p>
      {item.current_content && (
        <blockquote className="mt-2 border-l-2 border-slate-200 pl-3 text-sm text-slate-600 italic">{item.current_content}</blockquote>
      )}
      <p className="mt-2 text-sm text-slate-700">{item.suggestion}</p>
      <p className="mt-1 text-xs text-slate-500">
        Why: {item.reason}
        {item.related_requirement && <> · Related requirement: {item.related_requirement}</>}
      </p>
    </li>
  );
}

function ExperienceSection({ analysis }: { analysis: AnalysisDetail }) {
  const { years: yearsInfo, education, relevant_roles: roles } = analysis.experience;
  const required =
    yearsInfo?.required_min == null && yearsInfo?.required_max == null
      ? "Not stated"
      : yearsInfo.required_max == null
        ? `${yearsInfo.required_min}+ years`
        : `${yearsInfo.required_min ?? 0}–${yearsInfo.required_max} years`;
  let yours = "Could not be determined";
  if (yearsInfo?.candidate_min_years != null) {
    yours =
      yearsInfo.candidate_max_years == null || yearsInfo.candidate_max_years === yearsInfo.candidate_min_years
        ? years(yearsInfo.candidate_min_years)
        : `Between ${years(yearsInfo.candidate_min_years)} and ${years(yearsInfo.candidate_max_years)}`;
  }
  return (
    <Section title="Experience and education" description={COMPONENT_TEXT.experience.help}>
      <dl className="grid gap-4 sm:grid-cols-3">
        <div>
          <dt className="text-xs font-medium text-slate-500">The job asks for</dt>
          <dd className="mt-1 text-sm font-semibold text-slate-900">{required}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-slate-500">Your dated experience</dt>
          <dd className="mt-1 text-sm font-semibold text-slate-900">{yours}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-slate-500">Result</dt>
          <dd className="mt-1 text-sm font-semibold text-slate-900">
            {yearsInfo?.fit ? EXPERIENCE_FIT_TEXT[yearsInfo.fit] : "Not assessed"}
          </dd>
        </div>
      </dl>
      {yearsInfo?.note && <p className="mt-3 text-sm text-slate-500">{yearsInfo.note}</p>}
      {education && (
        <p className="mt-3 text-sm text-slate-700">
          <span className="font-medium">Education ({education.required_level}):</span> {EDUCATION_TEXT[education.status]}
          {education.allows_equivalent_experience && education.status !== "equivalent_possible" && " (equivalent experience is accepted)"}.
        </p>
      )}
      {roles.length > 0 && (
        <div className="mt-5">
          <h3 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Relevant roles in your resume</h3>
          <ul className="mt-2 divide-y divide-slate-100">
            {roles.map((role, index) => (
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

function Report({ analysis }: { analysis: AnalysisDetail }) {
  const keywords = analysis.keywords;
  const required = analysis.skills.rows.filter((row) => row.importance !== "preferred");
  const preferred = analysis.skills.rows.filter((row) => row.importance === "preferred");
  const checks = analysis.structure_checks.filter((check) => check.status !== "not_applicable");
  const problems = checks.filter((check) => check.status !== "pass");
  const passed = checks.filter((check) => check.status === "pass");

  return (
    <>
      {analysis.text_only && (
        <Alert tone="warning">
          This resume was not processed by AI, so only its text was analysed. Parts that need structured data, such as years
          of experience, may be marked as not assessed.
        </Alert>
      )}
      {analysis.unknown_components.length > 0 && (
        <Alert tone="info">
          Some parts could not be assessed ({analysis.unknown_components.map((name) => COMPONENT_TEXT[name].name.toLowerCase()).join(", ")}).
          They count as {formatScore(analysis.unknown_component_value ?? 0)}/100, never as a full match.
        </Alert>
      )}
      {analysis.requirements?.warnings.map((warning) => (
        <Alert key={warning} tone="info">
          {warning}
        </Alert>
      ))}

      <Section title="Summary">
        <ul className="list-disc space-y-1.5 pl-5 text-sm text-slate-700">
          {analysis.summary.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </Section>

      <Section title="Score breakdown" description="Each part is scored from 0 to 100, then weighted.">
        <AtsComponentBars components={analysis.components} />
      </Section>

      <Section
        title="Keywords"
        description={
          analysis.keyword_basis === "none"
            ? "The job description names no keywords we can compare."
            : "Each keyword counts once, however often it appears. Preferred keywords are shown for reference."
        }
      >
        <div className="space-y-4">
          <KeywordGroup title="Required: found" items={keywords.filter((k) => k.importance !== "preferred" && k.match_type !== "missing")} />
          <KeywordGroup title="Required: missing" items={keywords.filter((k) => k.importance !== "preferred" && k.match_type === "missing")} />
          <KeywordGroup title="Preferred: found" items={keywords.filter((k) => k.importance === "preferred" && k.match_type !== "missing")} />
          <KeywordGroup title="Preferred: missing" items={keywords.filter((k) => k.importance === "preferred" && k.match_type === "missing")} />
        </div>
      </Section>

      <Section title="Technical skills" description={COMPONENT_TEXT.skills.help}>
        {analysis.skills.rows.length === 0 ? (
          <p className="text-sm text-slate-500">The job description names no technical skills we recognise.</p>
        ) : (
          <div className="space-y-5">
            <SkillTable rows={required} caption={analysis.skills.basis === "preferred" ? "Skills" : "Required"} />
            <SkillTable rows={preferred} caption="Preferred" />
          </div>
        )}
      </Section>

      <ExperienceSection analysis={analysis} />

      {analysis.responsibilities.length > 0 && (
        <Section title="Responsibilities" description={COMPONENT_TEXT.relevance.help}>
          <ul className="divide-y divide-slate-100">
            {analysis.responsibilities.map((item) => (
              <li key={item.responsibility} className="flex gap-3 py-2.5 text-sm">
                <span
                  className={cn(
                    "mt-0.5 shrink-0 rounded-md px-1.5 py-0.5 text-xs font-semibold",
                    item.status === "covered" && "bg-emerald-50 text-emerald-800",
                    item.status === "partial" && "bg-amber-50 text-amber-900",
                    item.status === "missing" && "bg-slate-100 text-slate-600",
                  )}
                >
                  {{ covered: "Covered", partial: "Partly", missing: "Not shown" }[item.status]}
                </span>
                <span className="min-w-0">
                  <span className="text-slate-800">{item.responsibility}</span>
                  {item.matched_terms.length > 0 && (
                    <span className="block text-xs text-slate-500">
                      Shared terms ({item.evidence}): {item.matched_terms.join(", ")}
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Structure checks" description="Checks on the extracted text only. Visual layout is not assessed.">
        <ul className="divide-y divide-slate-100">
          {[...problems, ...passed].map((check) => {
            const style = CHECK_STYLES[check.status];
            return (
              <li key={check.id} className="flex gap-3 py-2.5 text-sm">
                <span className={cn("mt-0.5 inline-flex size-6 shrink-0 items-center justify-center rounded-full", style.className)}>
                  <style.icon className="size-3.5" aria-hidden />
                </span>
                <span className="min-w-0">
                  <span className="font-medium text-slate-900">{check.label}</span>
                  <span className="sr-only">: {CHECK_TEXT[check.status]}</span>
                  <span className="block text-slate-600">{check.message}</span>
                </span>
              </li>
            );
          })}
        </ul>
      </Section>

      <Section
        title="Suggestions"
        description="Only change your resume where a suggestion is true for you. Never add skills, results, or dates you do not have."
      >
        {analysis.recommendations.length === 0 ? (
          <p className="text-sm text-slate-500">No suggestions: your resume already covers this job well.</p>
        ) : (
          <ul className="space-y-3">
            {analysis.recommendations.map((item, index) => (
              <RecommendationCard key={`${item.category}-${index}`} item={item} />
            ))}
          </ul>
        )}
        {analysis.ai && analysis.ai.status !== "disabled" && (
          <p className="mt-3 text-xs text-slate-500">
            AI suggestions: {analysis.ai.status === "failed" ? "unavailable for this analysis, rule-based suggestions only" : `${analysis.ai.suggestions?.accepted ?? 0} kept after checking them against your resume and the job`}
            {(analysis.ai.suggestions?.rejected ?? 0) > 0 && `, ${analysis.ai.suggestions?.rejected} discarded as unsupported`}.
          </p>
        )}
      </Section>

      <details className="rounded-2xl border border-slate-200/80 bg-white p-5 text-sm text-slate-600 shadow-sm sm:p-6">
        <summary className="cursor-pointer font-semibold text-slate-900">How this estimate is calculated, and its limits</summary>
        <div className="mt-3 space-y-3">
          <p>{analysis.formula.description}</p>
          <p>
            Weights:{" "}
            {analysis.components.map((component) => `${COMPONENT_TEXT[component.name].name.toLowerCase()} ${Math.round(component.weight * 100)}%`).join(", ")}.
          </p>
          <ul className="list-disc space-y-1 pl-5">
            {analysis.limitations.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
          <p className="text-xs text-slate-400">Scoring version {analysis.formula.scoring_version}</p>
        </div>
      </details>
    </>
  );
}

/** One analysis: live status while it runs, then the full report. */
export function AtsDetailView() {
  const { analysisId } = useParams<{ analysisId: string }>();
  const router = useRouter();
  const [state, setState] = useState<Load>({ status: "loading", id: analysisId });
  const [action, setAction] = useState<"retry" | "rerun" | "delete" | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [reload, setReload] = useState(0);

  const fetchDetail = useCallback(
    (): Promise<Load> =>
      getAnalysis(analysisId).then(
        (data): Load => ({ status: "ready", id: analysisId, data }),
        (error: unknown): Load => ({ status: "error", id: analysisId, message: errorMessage(error, "The analysis could not be loaded.") }),
      ),
    [analysisId],
  );

  useEffect(() => {
    let cancelled = false;
    fetchDetail().then((next) => {
      if (!cancelled) setState(next);
    });
    return () => {
      cancelled = true;
    };
  }, [fetchDetail, reload]);

  const running = state.status === "ready" && state.id === analysisId && isActive(state.data.status) && !state.data.is_stalled;
  useEffect(() => {
    if (!running) return;
    let cancelled = false;
    const timer = window.setInterval(() => {
      fetchDetail().then((next) => {
        // A failed poll keeps the last good state; the next poll tries again.
        if (!cancelled && next.status === "ready") setState(next);
      });
    }, POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [running, fetchDetail]);

  async function retry() {
    setAction("retry");
    setActionError(null);
    try {
      await retryAnalysis(analysisId);
      setReload((value) => value + 1);
    } catch (error) {
      setActionError(errorMessage(error, "The analysis could not be retried."));
    } finally {
      setAction(null);
    }
  }

  async function rerun() {
    setAction("rerun");
    setActionError(null);
    try {
      const accepted = await rerunAnalysis(analysisId);
      router.push(`/ats/${accepted.analysis.id}`);
    } catch (error) {
      setActionError(errorMessage(error, "The analysis could not be started."));
      setAction(null);
    }
  }

  async function remove() {
    setAction("delete");
    setActionError(null);
    try {
      await deleteAnalysis(analysisId);
      router.push("/ats");
    } catch (error) {
      setActionError(errorMessage(error, "The analysis could not be deleted."));
      setAction(null);
      setConfirmDelete(false);
    }
  }

  const current: Load = state.id === analysisId ? state : { status: "loading", id: analysisId };
  if (current.status === "loading") {
    return (
      <div className="flex justify-center py-16">
        <Spinner className="size-5 text-blue-600" label="Loading analysis" />
      </div>
    );
  }
  if (current.status === "error") {
    return (
      <div className="space-y-4">
        <BackLink />
        <Alert tone="error">{current.message}</Alert>
      </div>
    );
  }

  const analysis = current.data;
  const title = analysisTitle(analysis);
  const succeeded = analysis.status === "succeeded" && analysis.overall_score !== null && analysis.label !== null;
  const active = isActive(analysis.status);

  return (
    <div className="space-y-5">
      <BackLink />

      <header className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm sm:p-6">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-center">
          {succeeded && <AtsScoreRing score={analysis.overall_score as number} label={analysis.label!} size="lg" />}
          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex flex-wrap gap-1.5">
              <AtsStatusBadge status={analysis.status} />
              {succeeded && <AtsLabelBadge label={analysis.label!} />}
              {analysis.is_stale && <OutdatedBadge />}
            </div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">{title}</h1>
            <p className="text-sm text-slate-600">
              {analysis.company_name ?? "Company not stated"} ·{" "}
              {analysis.source_type === "custom" ? "Pasted description" : analysis.job_id ? <Link className="text-blue-700 hover:underline" href={`/jobs/${analysis.job_id}`}>Saved job</Link> : "Saved job (removed)"}
            </p>
            <p className="text-xs text-slate-500">
              Resume: {analysis.resume_filename} · Requested {formatDateTime(analysis.created_at)}
              {analysis.finished_at && ` · Finished ${formatDateTime(analysis.finished_at)}`}
            </p>
            {succeeded && (
              <p className="text-xs text-slate-500">
                ATS compatibility estimate: CareerPilot&apos;s own assessment, not an employer&apos;s ATS score.
              </p>
            )}
          </div>
          <div className="flex flex-wrap gap-2 sm:flex-col sm:items-stretch">
            {analysis.job_id ? (
              <TrackApplicationButton jobId={analysis.job_id} resumeId={analysis.resume_id} atsAnalysisId={analysis.id} />
            ) : (
              analysis.source_type === "custom" && <TrackPastedLink resumeId={analysis.resume_id} atsAnalysisId={analysis.id} />
            )}
            {succeeded && (
              <a href={analysisReportUrl(analysis.id)} download className={buttonClasses("secondary", "h-9")}>
                <Download className="size-4" aria-hidden />
                Download PDF
              </a>
            )}
            {confirmDelete ? (
              <div className="flex gap-2">
                <Button variant="secondary" className="h-9" loading={action === "delete"} onClick={remove}>
                  Confirm delete
                </Button>
                <Button variant="ghost" className="h-9" disabled={action === "delete"} onClick={() => setConfirmDelete(false)}>
                  Cancel
                </Button>
              </div>
            ) : (
              <Button variant="ghost" className="h-9" disabled={active && !analysis.is_stalled} onClick={() => setConfirmDelete(true)}>
                <Trash2 className="size-4" aria-hidden />
                Delete
              </Button>
            )}
          </div>
        </div>
      </header>

      {actionError && <Alert tone="error">{actionError}</Alert>}

      {active && !analysis.is_stalled && (
        <div role="status" className="flex flex-col items-center gap-3 rounded-2xl border border-slate-200/80 bg-white px-6 py-12 text-center shadow-sm">
          <Spinner className="size-6 text-blue-600" />
          <p className="font-medium text-slate-900">{analysis.status === "queued" ? "Waiting to start…" : "Analysing your resume…"}</p>
          <p className="text-sm text-slate-500">This usually takes a few seconds. The page updates by itself.</p>
        </div>
      )}

      {active && analysis.is_stalled && (
        <Alert tone="warning">
          <p>This analysis is taking much longer than expected.</p>
          {analysis.can_retry && (
            <Button variant="secondary" className="mt-2 h-9" loading={action === "retry"} onClick={retry}>
              <RotateCw className="size-4" aria-hidden />
              Try again
            </Button>
          )}
        </Alert>
      )}

      {analysis.status === "failed" && (
        <Alert tone="error">
          <p className="font-medium">The analysis failed.</p>
          <p>{(analysis.error_code && ERROR_HINTS[analysis.error_code]) ?? analysis.error_message ?? "Please try again."}</p>
          {analysis.can_retry ? (
            <Button variant="secondary" className="mt-2 h-9" loading={action === "retry"} onClick={retry}>
              <RotateCw className="size-4" aria-hidden />
              Try again
            </Button>
          ) : (
            <Link href="/ats" className="mt-2 inline-block font-semibold underline">
              Start a new analysis
            </Link>
          )}
        </Alert>
      )}

      {succeeded && analysis.is_stale && (
        <Alert tone="warning">
          <span className="inline-flex flex-wrap items-center gap-x-1.5">
            <History className="size-4" aria-hidden />
            This result is outdated because {joinReasons(analysis.stale_reasons)}.
          </span>
          {!analysis.stale_reasons.includes("job_removed") && (
            <Button variant="secondary" className="mt-2 h-9" loading={action === "rerun"} onClick={rerun}>
              <RotateCw className="size-4" aria-hidden />
              Analyse again
            </Button>
          )}
        </Alert>
      )}

      {succeeded && <Report analysis={analysis} />}
    </div>
  );
}
