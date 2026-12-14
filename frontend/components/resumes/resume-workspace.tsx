"use client";

import { useCallback, useEffect, useState } from "react";

import { ResumeHistory } from "@/components/resumes/resume-history";
import { ResumeUploader } from "@/components/resumes/resume-uploader";
import { Card, CardHeader } from "@/components/ui/card";
import { ApiError } from "@/lib/api-client";
import { listResumes } from "@/lib/resume-api";
import { TERMINAL_STATUSES, type Resume } from "@/types/resume";

const LIST_POLL_MS = 4000;

/** Upload card plus the history of uploaded resumes, kept in sync with the backend. */
export function ResumeWorkspace() {
  const [resumes, setResumes] = useState<Resume[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((count) => count + 1), []);

  useEffect(() => {
    let cancelled = false;
    listResumes()
      .then((list) => {
        if (cancelled) return;
        setResumes(list.items);
        setLoadError(null);
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoadError(error instanceof ApiError ? error.message : "Could not load your resumes.");
      });
    return () => {
      cancelled = true;
    };
  }, [version]);

  // While anything is queued or processing, keep the list fresh.
  const pending = resumes?.some((resume) => !TERMINAL_STATUSES.has(resume.processing_status)) ?? false;
  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(refresh, LIST_POLL_MS);
    return () => clearInterval(timer);
  }, [pending, refresh]);

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader
          title="Upload a resume"
          description="CareerPilot reads your resume and builds a structured profile you can review and edit."
        />
        <ResumeUploader onChange={refresh} />
      </Card>
      <Card>
        <CardHeader
          title="Your resumes"
          description="Files are stored privately. Only you can download them."
        />
        <ResumeHistory resumes={resumes} loadError={loadError} onChange={refresh} />
      </Card>
    </div>
  );
}
