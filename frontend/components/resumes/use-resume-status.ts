"use client";

import { useEffect, useState } from "react";

import { ApiError } from "@/lib/api-client";
import { getResumeStatus } from "@/lib/resume-api";
import { TERMINAL_STATUSES, type ResumeStatusInfo } from "@/types/resume";

const POLL_INTERVAL_MS = 2000;

interface Tagged<T> {
  key: string;
  value: T;
}

/**
 * Polls /resumes/{id}/status until processing reaches a final state.
 * Pass a new ``attempt`` value to start polling again (after a retry).
 * Results are tagged with the resume id and attempt, so a status from a previous
 * upload or attempt is never shown for the current one.
 */
export function useResumeStatus(resumeId: string | null, attempt = 0) {
  const key = `${resumeId}:${attempt}`;
  const [status, setStatus] = useState<Tagged<ResumeStatusInfo> | null>(null);
  const [error, setError] = useState<Tagged<string> | null>(null);

  useEffect(() => {
    if (!resumeId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const poll = async () => {
      try {
        const next = await getResumeStatus(resumeId);
        if (cancelled) return;
        setStatus({ key, value: next });
        setError(null);
        if (!TERMINAL_STATUSES.has(next.processing_status) && !next.is_stalled) {
          timer = setTimeout(poll, POLL_INTERVAL_MS);
        }
      } catch (caught) {
        if (cancelled) return;
        setError({
          key,
          value: caught instanceof ApiError ? caught.message : "Could not check the processing status.",
        });
        timer = setTimeout(poll, POLL_INTERVAL_MS * 2);
      }
    };
    void poll();

    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [resumeId, attempt, key]);

  return {
    status: status?.key === key ? status.value : null,
    error: error?.key === key ? error.value : null,
  };
}
