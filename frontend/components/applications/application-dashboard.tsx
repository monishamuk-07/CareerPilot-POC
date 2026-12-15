"use client";

import { CalendarClock, ChevronLeft, ChevronRight, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { ApplicationStatusBadge, ReviewNotice } from "@/components/applications/application-badges";
import { Alert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { listApplications } from "@/lib/application-api";
import { SORT_TEXT, STATUSES, STATUS_STYLES, STATUS_TEXT, formatDate } from "@/lib/application-format";
import { cn } from "@/lib/cn";
import type { ApplicationList, ApplicationQuery, ApplicationSort, ApplicationStatus, ApplicationSummary } from "@/types/application";

type Load = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; data: ApplicationList };

const INITIAL: ApplicationQuery = { status: [], q: "", sort: "updated", page: 1 };

function ApplicationRow({ item }: { item: ApplicationSummary }) {
  return (
    <li className="flex flex-col gap-2 py-4 sm:flex-row sm:items-center sm:gap-4">
      <div className="min-w-0 flex-1">
        <Link href={`/applications/${item.id}`} className="font-medium text-slate-900 hover:text-blue-700 hover:underline">
          {item.job_title}
        </Link>
        <p className="mt-0.5 truncate text-sm text-slate-600">
          {[item.company_name ?? "Company not stated", item.location].filter(Boolean).join(" · ")}
        </p>
        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
          <span>Updated {formatDate(item.updated_at)}</span>
          {item.resume && <span>Resume: {item.resume.original_filename}</span>}
          {item.ats_score !== null && <span>ATS estimate {Math.round(item.ats_score)}/100</span>}
          {!item.job_available && item.source_type === "job" && <span className="text-amber-700">Job no longer listed</span>}
        </div>
        {item.next_step && (
          <p className="mt-1 inline-flex items-center gap-1.5 text-xs font-medium text-slate-700">
            <CalendarClock className="size-3.5" aria-hidden />
            Next: {item.next_step}
            {item.next_step_at && ` (${formatDate(item.next_step_at)})`}
          </p>
        )}
      </div>
      <ApplicationStatusBadge status={item.status} className="self-start sm:self-center" />
    </li>
  );
}

/** Every application the user tracks, filterable by status, searchable and sortable. */
export function ApplicationDashboard() {
  const [query, setQuery] = useState<ApplicationQuery>(INITIAL);
  const [search, setSearch] = useState("");
  const [state, setState] = useState<Load>({ status: "loading" });
  const [reloads, setReloads] = useState(0);

  useEffect(() => {
    let cancelled = false;
    listApplications(query)
      .then((data) => {
        if (!cancelled) setState({ status: "ready", data });
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setState({ status: "error", message: err instanceof ApiError ? err.message : "Your applications could not be loaded." });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [query, reloads]);

  function toggleStatus(status: ApplicationStatus) {
    setQuery((current) => ({
      ...current,
      page: 1,
      status: current.status.includes(status) ? current.status.filter((item) => item !== status) : [...current.status, status],
    }));
  }

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setQuery((current) => ({ ...current, q: search.trim().slice(0, 100), page: 1 }));
  }

  const counts = state.status === "ready" ? state.data.counts : {};
  const totalAll = STATUSES.reduce((sum, status) => sum + (counts[status] ?? 0), 0);
  const filtered = query.status.length > 0 || query.q !== "";

  return (
    <div className="space-y-5">
      <ReviewNotice />

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <form role="search" onSubmit={submitSearch} className="flex flex-1 gap-2">
          <label htmlFor="application-search" className="sr-only">
            Search applications
          </label>
          <input
            id="application-search"
            type="search"
            value={search}
            maxLength={100}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search by job title or company"
            className="h-10 w-full rounded-lg border border-slate-200 bg-white px-3.5 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/15"
          />
          <Button type="submit" variant="secondary" className="h-10">
            <Search className="size-4" aria-hidden />
            Search
          </Button>
        </form>
        <div className="flex gap-2">
          <label htmlFor="application-sort" className="sr-only">
            Sort applications
          </label>
          <select
            id="application-sort"
            value={query.sort}
            onChange={(event) => setQuery((current) => ({ ...current, sort: event.target.value as ApplicationSort, page: 1 }))}
            className="h-10 rounded-lg border border-slate-200 bg-white px-3 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/15"
          >
            {(Object.keys(SORT_TEXT) as ApplicationSort[]).map((sort) => (
              <option key={sort} value={sort}>
                {SORT_TEXT[sort]}
              </option>
            ))}
          </select>
          <Link href="/applications/new" className={buttonClasses("primary", "h-10")}>
            <Plus className="size-4" aria-hidden />
            New application
          </Link>
        </div>
      </div>

      <fieldset>
        <legend className="sr-only">Filter by status</legend>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            aria-pressed={query.status.length === 0}
            onClick={() => setQuery((current) => ({ ...current, status: [], page: 1 }))}
            className={cn(
              "rounded-full px-3 py-1.5 text-sm font-medium ring-1 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-blue-500/25",
              query.status.length === 0 ? "bg-slate-900 text-white ring-slate-900" : "bg-white text-slate-700 ring-slate-200 hover:bg-slate-50",
            )}
          >
            All <span className="tabular-nums">({totalAll})</span>
          </button>
          {STATUSES.map((status) => {
            const active = query.status.includes(status);
            return (
              <button
                key={status}
                type="button"
                aria-pressed={active}
                onClick={() => toggleStatus(status)}
                className={cn(
                  "rounded-full px-3 py-1.5 text-sm font-medium ring-1 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-blue-500/25",
                  active ? STATUS_STYLES[status] : "bg-white text-slate-700 ring-slate-200 hover:bg-slate-50",
                  active && "ring-2",
                )}
              >
                {STATUS_TEXT[status]} <span className="tabular-nums">({counts[status] ?? 0})</span>
              </button>
            );
          })}
        </div>
      </fieldset>

      <section aria-label="Applications" className="rounded-2xl border border-slate-200/80 bg-white px-5 shadow-sm sm:px-6">
        {state.status === "loading" && (
          <div className="flex justify-center py-10">
            <Spinner className="size-5 text-blue-600" label="Loading your applications" />
          </div>
        )}
        {state.status === "error" && (
          <div className="space-y-3 py-5">
            <Alert tone="error">{state.message}</Alert>
            <Button variant="secondary" className="h-9" onClick={() => setReloads((count) => count + 1)}>
              Try again
            </Button>
          </div>
        )}
        {state.status === "ready" && state.data.items.length === 0 && (
          <div className="py-10 text-center">
            {filtered ? (
              <p className="text-sm text-slate-600">No applications match these filters.</p>
            ) : (
              <>
                <p className="font-medium text-slate-900">No applications yet</p>
                <p className="mt-1 text-sm text-slate-500">
                  Track a job from its page, a match or an ATS check, or add one with a pasted job description.
                </p>
                <Link href="/applications/new" className={buttonClasses("secondary", "mt-4 h-9")}>
                  <Plus className="size-4" aria-hidden />
                  Add your first application
                </Link>
              </>
            )}
          </div>
        )}
        {state.status === "ready" && state.data.items.length > 0 && (
          <>
            <p className="pt-4 text-xs text-slate-500" aria-live="polite">
              {state.data.total} application{state.data.total === 1 ? "" : "s"}
              {filtered ? " match" : ""}
            </p>
            <ul className="divide-y divide-slate-100">
              {state.data.items.map((item) => (
                <ApplicationRow key={item.id} item={item} />
              ))}
            </ul>
            {state.data.total_pages > 1 && (
              <nav aria-label="Pagination" className="flex items-center justify-between border-t border-slate-100 py-3">
                <Button
                  variant="ghost"
                  className="h-9"
                  disabled={query.page <= 1}
                  onClick={() => setQuery((current) => ({ ...current, page: current.page - 1 }))}
                >
                  <ChevronLeft className="size-4" aria-hidden />
                  Previous
                </Button>
                <span className="text-sm text-slate-600">
                  Page {state.data.page} of {state.data.total_pages}
                </span>
                <Button
                  variant="ghost"
                  className="h-9"
                  disabled={query.page >= state.data.total_pages}
                  onClick={() => setQuery((current) => ({ ...current, page: current.page + 1 }))}
                >
                  Next
                  <ChevronRight className="size-4" aria-hidden />
                </Button>
              </nav>
            )}
          </>
        )}
      </section>
    </div>
  );
}
