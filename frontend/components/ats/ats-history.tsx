"use client";

import { ChevronLeft, ChevronRight, Trash2 } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AtsLabelBadge, AtsStatusBadge, OutdatedBadge } from "@/components/ats/ats-visuals";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { deleteAnalysis, listAnalyses } from "@/lib/ats-api";
import { analysisTitle, formatScore, isActive } from "@/lib/ats-format";
import { formatDateTime } from "@/lib/format";
import type { AnalysisList, AnalysisSummary } from "@/types/ats";

export const HISTORY_POLL_MS = 4000;

type Load = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; data: AnalysisList };

function HistoryRow({ item, onDeleted }: { item: AnalysisSummary; onDeleted: () => void }) {
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const title = analysisTitle(item);

  async function remove() {
    setDeleting(true);
    setError(null);
    try {
      await deleteAnalysis(item.id);
      onDeleted();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The analysis could not be deleted.");
      setDeleting(false);
      setConfirming(false);
    }
  }

  return (
    <li className="flex flex-col gap-3 py-3.5 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        <Link href={`/ats/${item.id}`} className="font-medium text-slate-900 hover:text-blue-700 hover:underline">
          {title}
          {item.company_name && <span className="font-normal text-slate-600"> · {item.company_name}</span>}
        </Link>
        <p className="mt-0.5 truncate text-xs text-slate-500">
          {item.resume_filename} · {formatDateTime(item.created_at)}
        </p>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <AtsStatusBadge status={item.status} />
          {item.status === "succeeded" && item.label && <AtsLabelBadge label={item.label} />}
          {item.is_stale && <OutdatedBadge />}
        </div>
        {error && (
          <p role="alert" className="mt-1 text-xs font-medium text-red-600">
            {error}
          </p>
        )}
      </div>
      <div className="flex items-center gap-2">
        {item.status === "succeeded" && item.overall_score !== null && (
          <span className="text-lg font-semibold text-slate-900 tabular-nums" aria-label={`Estimate ${formatScore(item.overall_score)} out of 100`}>
            {Math.round(item.overall_score)}
            <span className="text-xs font-normal text-slate-400">/100</span>
          </span>
        )}
        {confirming ? (
          <>
            <Button variant="secondary" className="h-9" loading={deleting} onClick={remove}>
              Confirm delete
            </Button>
            <Button variant="ghost" className="h-9" disabled={deleting} onClick={() => setConfirming(false)}>
              Cancel
            </Button>
          </>
        ) : (
          <Button
            variant="ghost"
            className="h-9 px-2.5"
            disabled={isActive(item.status) && !item.is_stalled}
            aria-label={`Delete analysis for ${title}`}
            onClick={() => setConfirming(true)}
          >
            <Trash2 className="size-4" aria-hidden />
          </Button>
        )}
      </div>
    </li>
  );
}

/** The signed-in user's past analyses, newest first. Polls while any listed analysis is still running. */
export function AtsHistory({ refreshKey = 0 }: { refreshKey?: number }) {
  const [page, setPage] = useState(1);
  const [state, setState] = useState<Load>({ status: "loading" });
  const [reloads, setReloads] = useState(0);

  // Fetches one page; returns null when the page emptied (after a delete) so the caller steps back.
  const fetchPage = useCallback(async (target: number): Promise<Load | null> => {
    try {
      const data = await listAnalyses({ page: target });
      if (data.items.length === 0 && target > 1) return null;
      return { status: "ready", data };
    } catch (err) {
      return { status: "error", message: err instanceof ApiError ? err.message : "Your analyses could not be loaded." };
    }
  }, []);

  const apply = useCallback(
    (next: Load | null) => {
      if (next === null) setPage((current) => Math.max(1, current - 1));
      else setState(next);
    },
    [],
  );

  useEffect(() => {
    let cancelled = false;
    fetchPage(page).then((next) => {
      if (!cancelled) apply(next);
    });
    return () => {
      cancelled = true;
    };
  }, [fetchPage, apply, page, refreshKey, reloads]);

  const hasActive = state.status === "ready" && state.data.items.some((item) => isActive(item.status) && !item.is_stalled);
  useEffect(() => {
    if (!hasActive) return;
    let cancelled = false;
    const timer = window.setInterval(() => {
      fetchPage(page).then((next) => {
        if (!cancelled) apply(next);
      });
    }, HISTORY_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [hasActive, fetchPage, apply, page]);

  if (state.status === "loading") {
    return (
      <div className="flex justify-center py-8">
        <Spinner className="size-5 text-blue-600" label="Loading your analyses" />
      </div>
    );
  }
  if (state.status === "error") return <Alert tone="error">{state.message}</Alert>;

  const { data } = state;
  if (data.total === 0) {
    return <p className="py-6 text-center text-sm text-slate-500">No analyses yet. Your results will appear here.</p>;
  }
  return (
    <div>
      <ul className="divide-y divide-slate-100" aria-label="Past analyses">
        {data.items.map((item) => (
          <HistoryRow key={item.id} item={item} onDeleted={() => setReloads((value) => value + 1)} />
        ))}
      </ul>
      {data.total_pages > 1 && (
        <nav aria-label="History pages" className="mt-3 flex items-center justify-between text-sm text-slate-600">
          <Button variant="ghost" className="h-9" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            <ChevronLeft className="size-4" aria-hidden />
            Newer
          </Button>
          <span>
            Page {data.page} of {data.total_pages}
          </span>
          <Button variant="ghost" className="h-9" disabled={page >= data.total_pages} onClick={() => setPage(page + 1)}>
            Older
            <ChevronRight className="size-4" aria-hidden />
          </Button>
        </nav>
      )}
    </div>
  );
}
