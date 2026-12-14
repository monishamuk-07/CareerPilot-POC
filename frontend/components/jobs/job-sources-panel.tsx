"use client";

import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Badge } from "@/components/jobs/job-badges";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { formatDateTime } from "@/lib/format";
import { getJobSources, startIngestion } from "@/lib/job-api";
import type { IngestionRun, JobSources, JobSourceStatus } from "@/types/job";

const STATUS_TONES: Record<IngestionRun["status"], "blue" | "slate" | "amber" | "red"> = {
  running: "blue",
  succeeded: "slate",
  partial: "amber",
  failed: "red",
};

function RunSummary({ run }: { run: IngestionRun }) {
  const stats = run.stats;
  return (
    <div className="space-y-1 text-xs text-slate-600">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={STATUS_TONES[run.status]}>{run.status}</Badge>
        <span>{formatDateTime(run.started_at)}</span>
      </div>
      {run.status !== "running" && (
        <p>
          {stats.fetched ?? 0} fetched · {stats.created ?? 0} new · {stats.updated ?? 0} updated ·{" "}
          {stats.linked_duplicates ?? 0} duplicates linked · {stats.deactivated ?? 0} no longer listed
          {stats.invalid ? ` · ${stats.invalid} invalid` : ""}
        </p>
      )}
      {run.error_message && <p className="text-amber-800">{run.error_message}</p>}
    </div>
  );
}

function SourceRow({ source }: { source: JobSourceStatus }) {
  return (
    <li className="space-y-2 py-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-slate-900">{source.label}</h3>
          <Badge>{source.kind === "ats" ? "Employer job boards" : "Job search API"}</Badge>
          {source.configured ? <Badge tone="blue">configured</Badge> : <Badge>not configured</Badge>}
          {source.running && <Badge tone="blue">running</Badge>}
        </div>
        <span className="text-xs text-slate-500">{source.active_jobs.toLocaleString()} active listings</span>
      </div>
      {source.configured ? (
        <p className="text-xs text-slate-600">Feeds: {source.feeds.join(", ")}</p>
      ) : (
        <p className="text-xs text-slate-500">
          {source.requires_credentials
            ? "Needs API credentials in the server configuration."
            : "Add company boards in the server configuration to enable it."}
        </p>
      )}
      <p className="text-xs text-slate-500">
        Last successful sync: {source.last_success_at ? formatDateTime(source.last_success_at) : "never"}
      </p>
      {source.last_run && <RunSummary run={source.last_run} />}
    </li>
  );
}

export function JobSourcesPanel() {
  const [data, setData] = useState<JobSources | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const load = useCallback(() => {
    getJobSources()
      .then((result) => {
        setData(result);
        setError(null);
      })
      .catch((caught: unknown) => setError(caught instanceof ApiError ? caught.message : "Sources could not be loaded."));
  }, []);

  useEffect(load, [load]);

  // While a run is in progress, refresh every few seconds.
  const running = data?.sources.some((source) => source.running) ?? false;
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(load, 4000);
    return () => window.clearInterval(timer);
  }, [running, load]);

  async function ingest() {
    setStarting(true);
    setNotice(null);
    setError(null);
    try {
      const result = await startIngestion();
      const skipped = Object.entries(result.skipped).map(([name, reason]) => `${name} (${reason.replace("_", " ")})`);
      setNotice(
        result.queued.length
          ? `Started: ${result.queued.join(", ")}.${skipped.length ? ` Skipped: ${skipped.join(", ")}.` : ""}`
          : `Nothing to start.${skipped.length ? ` Skipped: ${skipped.join(", ")}.` : ""}`,
      );
      window.setTimeout(load, 1500);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Ingestion could not be started.");
    } finally {
      setStarting(false);
    }
  }

  if (error && !data) return <Alert tone="error">{error}</Alert>;
  if (!data) {
    return (
      <div className="flex justify-center py-10">
        <Spinner className="size-5 text-blue-600" label="Loading sources" />
      </div>
    );
  }

  return (
    <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">Job sources</h2>
          <p className="mt-1 text-sm text-slate-500">
            {data.schedule_minutes > 0
              ? `Synchronised automatically every ${data.schedule_minutes >= 60 ? `${data.schedule_minutes / 60} hours` : `${data.schedule_minutes} minutes`} when the scheduler runs.`
              : "Automatic synchronisation is turned off."}
          </p>
        </div>
        {data.can_trigger && (
          <Button variant="secondary" className="h-10" onClick={ingest} loading={starting}>
            {!starting && <RefreshCw className="size-4" aria-hidden />}
            Sync now
          </Button>
        )}
      </div>
      <div className="mt-3 space-y-2">
        {notice && <Alert tone="info">{notice}</Alert>}
        {error && <Alert tone="error">{error}</Alert>}
      </div>
      <ul className="mt-2 divide-y divide-slate-100">
        {data.sources.map((source) => (
          <SourceRow key={source.name} source={source} />
        ))}
      </ul>
    </section>
  );
}
