"use client";

import { ChevronLeft, ChevronRight, Search, SearchX } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { JobCard } from "@/components/jobs/job-card";
import { JobFilters } from "@/components/jobs/job-filters";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { getJobFilters, searchJobs, toSearchParams } from "@/lib/job-api";
import { activeFilterCount, parseJobQuery } from "@/lib/job-query";
import type { JobFilterOptions, JobList, JobQuery } from "@/types/job";

type LoadState =
  | { status: "loading" }
  | { status: "error"; message: string; key: string }
  | { status: "ready"; data: JobList; key: string };

function ResultSkeleton() {
  return (
    <ul className="space-y-3" aria-hidden>
      {[0, 1, 2].map((index) => (
        <li key={index} className="animate-pulse rounded-2xl border border-slate-200/80 bg-white p-5">
          <div className="h-4 w-1/2 rounded bg-slate-200" />
          <div className="mt-2 h-3 w-1/3 rounded bg-slate-100" />
          <div className="mt-4 h-3 w-full rounded bg-slate-100" />
          <div className="mt-2 h-3 w-4/5 rounded bg-slate-100" />
        </li>
      ))}
    </ul>
  );
}

function Pagination({ data, onPage }: { data: JobList; onPage: (page: number) => void }) {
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
      <Button
        variant="secondary"
        className="h-10"
        disabled={data.page >= data.total_pages}
        onClick={() => onPage(data.page + 1)}
      >
        Next
        <ChevronRight className="size-4" aria-hidden />
      </Button>
    </nav>
  );
}

export function JobSearch() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const queryKey = searchParams.toString();
  const query = useMemo(() => parseJobQuery(new URLSearchParams(queryKey)), [queryKey]);

  const [loaded, setLoaded] = useState<LoadState>({ status: "loading" });
  const [options, setOptions] = useState<JobFilterOptions | null>(null);
  const [searchText, setSearchText] = useState(query.q);
  const [reloadToken, setReloadToken] = useState(0);
  const [syncedQ, setSyncedQ] = useState(query.q);
  if (syncedQ !== query.q) {
    setSyncedQ(query.q);
    setSearchText(query.q);
  }

  const navigate = useCallback(
    (next: JobQuery) => {
      const params = toSearchParams(next).toString();
      router.replace(params ? `${pathname}?${params}` : pathname, { scroll: false });
    },
    [pathname, router],
  );

  // Results belong to the request that produced them; anything else shows as loading.
  const requestKey = `${queryKey}#${reloadToken}`;
  const state: LoadState = "key" in loaded && loaded.key === requestKey ? loaded : { status: "loading" };

  useEffect(() => {
    let cancelled = false;
    searchJobs(query)
      .then((data) => {
        if (!cancelled) setLoaded({ status: "ready", data, key: requestKey });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const message = error instanceof ApiError ? error.message : "Jobs could not be loaded.";
        setLoaded({ status: "error", message, key: requestKey });
      });
    return () => {
      cancelled = true;
    };
  }, [query, requestKey]);

  useEffect(() => {
    getJobFilters()
      .then(setOptions)
      .catch(() => setOptions(null)); // filters still work without counts
  }, []);

  function submitSearch(event: FormEvent) {
    event.preventDefault();
    const q = searchText.trim();
    navigate({ ...query, q, page: 1, sort: q ? query.sort : "newest" });
  }

  function changePage(page: number) {
    navigate({ ...query, page });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function retry() {
    setReloadToken((token) => token + 1);
  }

  const filtersActive = activeFilterCount(query) > 0 || Boolean(query.q);

  return (
    <div className="space-y-6">
      <form role="search" onSubmit={submitSearch} className="flex flex-col gap-3 sm:flex-row">
        <label htmlFor="job-search" className="sr-only">
          Search jobs by title, company, or keyword
        </label>
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-slate-400" aria-hidden />
          <input
            id="job-search"
            type="search"
            value={searchText}
            maxLength={200}
            onChange={(event) => setSearchText(event.target.value)}
            placeholder="Title, company, or keyword"
            className="h-11 w-full rounded-lg border border-slate-200 bg-white pr-3.5 pl-10 text-sm text-slate-900 shadow-sm placeholder:text-slate-400 focus:border-blue-500 focus:ring-4 focus:ring-blue-500/15 focus:outline-none"
          />
        </div>
        <div className="flex gap-2">
          <label htmlFor="job-sort" className="sr-only">
            Sort by
          </label>
          <select
            id="job-sort"
            value={query.sort}
            onChange={(event) => navigate({ ...query, sort: event.target.value as JobQuery["sort"], page: 1 })}
            className="h-11 rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-900 shadow-sm focus:border-blue-500 focus:ring-4 focus:ring-blue-500/15 focus:outline-none"
          >
            <option value="newest">Newest first</option>
            <option value="relevance" disabled={!query.q}>
              Most relevant{query.q ? "" : " (needs a search)"}
            </option>
          </select>
          <Button type="submit" className="h-11">
            Search
          </Button>
        </div>
      </form>

      <div className="grid gap-6 lg:grid-cols-[18rem_1fr]">
        <aside className="lg:sticky lg:top-24 lg:self-start">
          <JobFilters query={query} options={options} onChange={navigate} />
        </aside>

        <section aria-labelledby="job-results-heading" aria-busy={state.status === "loading"} className="space-y-4">
          <h2 id="job-results-heading" className="sr-only">
            Results
          </h2>
          <p className="text-sm text-slate-600" aria-live="polite">
            {state.status === "ready" &&
              `${state.data.total.toLocaleString()} ${state.data.total === 1 ? "job" : "jobs"}${query.q ? ` for “${query.q}”` : ""}`}
            {state.status === "loading" && "Loading jobs…"}
          </p>

          {state.status === "loading" && <ResultSkeleton />}

          {state.status === "error" && (
            <Alert tone="error">
              <p>{state.message}</p>
              <button type="button" onClick={retry} className="mt-2 font-semibold underline underline-offset-2">
                Try again
              </button>
            </Alert>
          )}

          {state.status === "ready" && state.data.items.length === 0 && (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
              <SearchX className="mx-auto size-8 text-slate-400" aria-hidden />
              <h3 className="mt-3 text-sm font-semibold text-slate-900">
                {filtersActive ? "No jobs match these filters" : "No jobs yet"}
              </h3>
              <p className="mx-auto mt-1 max-w-sm text-sm text-slate-500">
                {filtersActive
                  ? "Try removing a filter or searching for a broader term."
                  : "Jobs appear here once a job source has been synchronised. You can also add a job description yourself."}
              </p>
            </div>
          )}

          {state.status === "ready" && state.data.items.length > 0 && (
            <>
              <ul className="space-y-3">
                {state.data.items.map((job) => (
                  <li key={job.id}>
                    <JobCard job={job} />
                  </li>
                ))}
              </ul>
              <Pagination data={state.data} onPage={changePage} />
            </>
          )}
        </section>
      </div>
    </div>
  );
}
