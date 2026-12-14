"use client";

import { ChevronLeft, ChevronRight, FileUp, History, IdCard, RefreshCw, SearchX, Sparkles } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { MatchCard } from "@/components/matches/match-card";
import { MatchSummaryPanel } from "@/components/matches/match-summary";
import { Alert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { EMPLOYMENT_LABELS, WORKPLACE_LABELS } from "@/lib/job-format";
import { MATCH_PAGE_SIZE, getMatchRun, getMatchSummary, getMatches, refreshMatches, toMatchParams } from "@/lib/match-api";
import { LABEL_ORDER, LABEL_TEXT, PROFILE_GAP_TEXT, hasMatchFilters, joinReasons, parseMatchQuery } from "@/lib/match-format";
import type { MatchList, MatchQuery, MatchRun, MatchSummary } from "@/types/match";

export const POLL_INTERVAL_MS = 3000;

type Load<T> = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; data: T };

function message(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function ListSkeleton() {
  return (
    <ul className="space-y-3" aria-hidden>
      {[0, 1, 2].map((index) => (
        <li key={index} className="flex animate-pulse gap-5 rounded-2xl border border-slate-200/80 bg-white p-5">
          <div className="size-[4.5rem] rounded-full bg-slate-100" />
          <div className="flex-1 space-y-2">
            <div className="h-4 w-1/2 rounded bg-slate-200" />
            <div className="h-3 w-1/3 rounded bg-slate-100" />
            <div className="h-2 w-full rounded bg-slate-100" />
            <div className="h-2 w-4/5 rounded bg-slate-100" />
          </div>
        </li>
      ))}
    </ul>
  );
}

function RunStatus({ run }: { run: MatchRun }) {
  const text =
    run.status === "queued"
      ? run.error_code
        ? "Waiting to retry after a temporary problem…"
        : "Waiting for the matching worker…"
      : "Calculating your matches…";
  return (
    <div role="status" className="flex items-center gap-2.5 rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-3 text-sm text-blue-900">
      <Spinner className="size-4 text-blue-600" />
      <span>{text} This page updates when it finishes.</span>
    </div>
  );
}

function ProfileNeeded() {
  return (
    <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
      <IdCard className="mx-auto size-8 text-slate-400" aria-hidden />
      <h2 className="mt-3 text-base font-semibold text-slate-900">Add your profile to see matches</h2>
      <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">
        Matching compares your skills, experience, and summary with each job. Upload a resume or fill in your career
        profile first.
      </p>
      <div className="mt-5 flex flex-wrap justify-center gap-2">
        <Link href="/resumes" className={buttonClasses("primary", "h-10")}>
          <FileUp className="size-4" aria-hidden />
          Upload a resume
        </Link>
        <Link href="/candidate-profile" className={buttonClasses("secondary", "h-10")}>
          Edit career profile
        </Link>
      </div>
    </div>
  );
}

function Toggle({ pressed, onClick, children }: { pressed: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={
        pressed
          ? "rounded-full bg-blue-600 px-3 py-1 text-xs font-semibold text-white"
          : "rounded-full bg-white px-3 py-1 text-xs font-medium text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50"
      }
    >
      {children}
    </button>
  );
}

function toggle<T>(values: T[], value: T): T[] {
  return values.includes(value) ? values.filter((item) => item !== value) : [...values, value];
}

function Filters({ query, onChange }: { query: MatchQuery; onChange: (next: MatchQuery) => void }) {
  return (
    <div className="flex flex-col gap-3 rounded-2xl border border-slate-200/80 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <fieldset className="flex flex-wrap items-center gap-1.5">
          <legend className="sr-only">Match strength</legend>
          {LABEL_ORDER.map((label) => (
            <Toggle
              key={label}
              pressed={query.label.includes(label)}
              onClick={() => onChange({ ...query, label: toggle(query.label, label), page: 1 })}
            >
              {LABEL_TEXT[label]}
            </Toggle>
          ))}
        </fieldset>
        <div className="flex items-center gap-2">
          <label htmlFor="match-sort" className="text-xs font-medium text-slate-600">
            Sort
          </label>
          <select
            id="match-sort"
            value={query.sort}
            onChange={(event) => onChange({ ...query, sort: event.target.value as MatchQuery["sort"], page: 1 })}
            className="h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-sm text-slate-900 focus:border-blue-500 focus:ring-4 focus:ring-blue-500/15 focus:outline-none"
          >
            <option value="score">Best match first</option>
            <option value="newest">Newest job first</option>
          </select>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <div role="group" aria-labelledby="match-filter-workplace" className="flex flex-wrap items-center gap-1.5">
          <span id="match-filter-workplace" className="mr-1 text-xs font-medium text-slate-600">
            Workplace
          </span>
          {(["remote", "hybrid", "onsite"] as const).map((value) => (
            <Toggle
              key={value}
              pressed={query.workplace_type.includes(value)}
              onClick={() => onChange({ ...query, workplace_type: toggle(query.workplace_type, value), page: 1 })}
            >
              {WORKPLACE_LABELS[value]}
            </Toggle>
          ))}
        </div>
        <div role="group" aria-labelledby="match-filter-type" className="flex flex-wrap items-center gap-1.5">
          <span id="match-filter-type" className="mr-1 text-xs font-medium text-slate-600">
            Job type
          </span>
          {(["full_time", "part_time", "contract", "internship"] as const).map((value) => (
            <Toggle
              key={value}
              pressed={query.employment_type.includes(value)}
              onClick={() => onChange({ ...query, employment_type: toggle(query.employment_type, value), page: 1 })}
            >
              {EMPLOYMENT_LABELS[value]}
            </Toggle>
          ))}
        </div>
        {hasMatchFilters(query) && (
          <button
            type="button"
            onClick={() => onChange({ ...query, label: [], workplace_type: [], employment_type: [], page: 1 })}
            className="text-xs font-semibold text-blue-700 underline-offset-2 hover:underline"
          >
            Clear filters
          </button>
        )}
      </div>
    </div>
  );
}

function Pagination({ data, onPage }: { data: MatchList; onPage: (page: number) => void }) {
  if (data.total_pages <= 1) return null;
  return (
    <nav aria-label="Pagination" className="flex items-center justify-between gap-3 pt-2">
      <Button variant="secondary" className="h-10" disabled={data.page <= 1} onClick={() => onPage(data.page - 1)}>
        <ChevronLeft className="size-4" aria-hidden />
        Previous
      </Button>
      <p className="text-sm text-slate-600">
        Page <span className="font-semibold">{data.page}</span> of {data.total_pages}
      </p>
      <Button variant="secondary" className="h-10" disabled={data.page >= data.total_pages} onClick={() => onPage(data.page + 1)}>
        Next
        <ChevronRight className="size-4" aria-hidden />
      </Button>
    </nav>
  );
}

export function MatchDashboard() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const queryKey = searchParams.toString();
  const query = useMemo(() => parseMatchQuery(new URLSearchParams(queryKey)), [queryKey]);

  const [summary, setSummary] = useState<Load<MatchSummary>>({ status: "loading" });
  const [list, setList] = useState<Load<MatchList> & { key?: string }>({ status: "loading" });
  const [version, setVersion] = useState(0); // bumps after a refresh finishes, reloading both
  const [activeRun, setActiveRun] = useState<MatchRun | null>(null);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const navigate = useCallback(
    (next: MatchQuery) => {
      const params = toMatchParams(next).toString();
      router.replace(params ? `${pathname}?${params}` : pathname, { scroll: false });
    },
    [pathname, router],
  );

  useEffect(() => {
    let cancelled = false;
    getMatchSummary()
      .then((data) => {
        if (cancelled) return;
        setSummary({ status: "ready", data });
        setActiveRun(data.active_run);
      })
      .catch((error: unknown) => {
        if (!cancelled) setSummary({ status: "error", message: message(error, "Your matches could not be loaded.") });
      });
    return () => {
      cancelled = true;
    };
  }, [version]);

  const listKey = `${queryKey}#${version}`;
  useEffect(() => {
    let cancelled = false;
    getMatches(query)
      .then((data) => {
        if (!cancelled) setList({ status: "ready", data, key: listKey });
      })
      .catch((error: unknown) => {
        if (!cancelled) setList({ status: "error", message: message(error, "Matches could not be loaded."), key: listKey });
      });
    return () => {
      cancelled = true;
    };
  }, [query, listKey]);

  // While a refresh is queued or running, poll its status; reload everything when it ends.
  const activeRunId = activeRun?.id;
  useEffect(() => {
    if (!activeRunId) return;
    const timer = window.setInterval(() => {
      getMatchRun(activeRunId)
        .then((run) => {
          if (run.status === "queued" || run.status === "running") {
            setActiveRun(run);
            return;
          }
          setActiveRun(null);
          setVersion((value) => value + 1);
        })
        .catch(() => undefined); // a missed poll is retried on the next tick
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [activeRunId]);

  async function startRefresh() {
    setStarting(true);
    setRefreshError(null);
    try {
      const accepted = await refreshMatches();
      setActiveRun(accepted.run);
    } catch (error) {
      setRefreshError(message(error, "Matching could not be started."));
    } finally {
      setStarting(false);
    }
  }

  function changePage(page: number) {
    navigate({ ...query, page });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  if (summary.status === "loading") {
    return (
      <div className="space-y-4" aria-busy="true">
        <p className="sr-only" role="status">
          Loading your matches…
        </p>
        <div className="h-32 animate-pulse rounded-2xl border border-slate-200/80 bg-white" />
        <ListSkeleton />
      </div>
    );
  }
  if (summary.status === "error") {
    return (
      <Alert tone="error">
        <p>{summary.message}</p>
        <button type="button" onClick={() => setVersion((value) => value + 1)} className="mt-2 font-semibold underline underline-offset-2">
          Try again
        </button>
      </Alert>
    );
  }

  const data = summary.data;
  if (!data.profile_ready) return <ProfileNeeded />;

  const running = activeRun !== null;
  const lastRun = data.last_run;
  const neverRun = !lastRun && !running && data.total_matches === 0;
  const listState = list.status !== "loading" && list.key === listKey ? list : ({ status: "loading" } as const);

  const refreshButton = (
    <Button onClick={startRefresh} loading={starting} disabled={running} className="h-10">
      {!starting && <RefreshCw className="size-4" aria-hidden />}
      {running ? "Refreshing…" : neverRun ? "Find my matches" : "Refresh matches"}
    </Button>
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-600">
          {data.active_jobs.toLocaleString()} active {data.active_jobs === 1 ? "job" : "jobs"} available to match.
        </p>
        {refreshButton}
      </div>

      <div className="space-y-3" aria-live="polite">
        {running && activeRun && <RunStatus run={activeRun} />}
        {refreshError && <Alert tone="error">{refreshError}</Alert>}
        {!running && lastRun?.status === "failed" && (
          <Alert tone="error">
            <p className="font-medium">The last refresh failed.</p>
            <p>{lastRun.error_message ?? "Please try again."} Your previous matches are unchanged.</p>
          </Alert>
        )}
        {!running && data.stale_matches > 0 && (
          <Alert tone="warning">
            <p className="flex items-center gap-1.5">
              <History className="size-4" aria-hidden />
              {data.stale_matches === data.total_matches ? "Your matches are" : `${data.stale_matches} matches are`} out of
              date because {joinReasons(data.stale_reasons)}. Refresh to recalculate.
            </p>
          </Alert>
        )}
        {data.profile_gaps.map((gap) => (
          <Alert key={gap} tone="info">
            {PROFILE_GAP_TEXT[gap]}{" "}
            <Link href="/candidate-profile" className="font-semibold underline underline-offset-2">
              Update your profile
            </Link>
          </Alert>
        ))}
      </div>

      {neverRun ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <Sparkles className="mx-auto size-8 text-blue-500" aria-hidden />
          <h2 className="mt-3 text-base font-semibold text-slate-900">Find jobs that fit your profile</h2>
          <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">
            CareerPilot compares your profile with every active job and explains each score. It runs in the background
            and usually takes under a minute.
          </p>
          <div className="mt-5 flex justify-center">{refreshButton}</div>
        </div>
      ) : (
        <>
          <MatchSummaryPanel summary={data} />
          <Filters query={query} onChange={navigate} />

          <section aria-labelledby="match-results-heading" aria-busy={listState.status === "loading"} className="space-y-3">
            <h2 id="match-results-heading" className="sr-only">
              Ranked job matches
            </h2>
            {listState.status === "loading" && <ListSkeleton />}
            {listState.status === "error" && (
              <Alert tone="error">
                <p>{listState.message}</p>
                <button type="button" onClick={() => setVersion((value) => value + 1)} className="mt-2 font-semibold underline underline-offset-2">
                  Try again
                </button>
              </Alert>
            )}
            {listState.status === "ready" && listState.data.items.length === 0 && (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
                <SearchX className="mx-auto size-8 text-slate-400" aria-hidden />
                <h3 className="mt-3 text-sm font-semibold text-slate-900">
                  {hasMatchFilters(query) ? "No matches with these filters" : "No matches yet"}
                </h3>
                <p className="mx-auto mt-1 max-w-sm text-sm text-slate-500">
                  {hasMatchFilters(query)
                    ? "Try removing a filter."
                    : data.active_jobs === 0
                      ? "There are no active jobs to match yet. Jobs appear once a source has been synchronised, or add one yourself."
                      : "Refresh to calculate your matches."}
                </p>
                {!hasMatchFilters(query) && data.active_jobs === 0 && (
                  <Link href="/jobs/new" className={buttonClasses("secondary", "mt-4 h-10")}>
                    Add a job
                  </Link>
                )}
              </div>
            )}
            {listState.status === "ready" && listState.data.items.length > 0 && (
              <>
                <p className="text-sm text-slate-600">
                  {listState.data.total.toLocaleString()} {listState.data.total === 1 ? "match" : "matches"}
                </p>
                <ol className="space-y-3">
                  {listState.data.items.map((match, index) => (
                    <li key={match.id}>
                      <MatchCard
                        match={match}
                        rank={query.sort === "score" ? (listState.data.page - 1) * MATCH_PAGE_SIZE + index + 1 : undefined}
                      />
                    </li>
                  ))}
                </ol>
                <Pagination data={listState.data} onPage={changePage} />
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
}
