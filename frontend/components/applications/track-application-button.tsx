"use client";

import { ClipboardList } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { Button, buttonClasses } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { createApplication } from "@/lib/application-api";

interface TrackProps {
  jobId: string;
  resumeId?: string;
  atsAnalysisId?: string;
  className?: string;
}

/**
 * Starts tracking a saved job (or opens the existing application: the server never creates a second one for the
 * same job). Disabled while the request runs so a double click cannot send it twice.
 */
export function TrackApplicationButton({ jobId, resumeId, atsAnalysisId, className }: TrackProps) {
  const router = useRouter();
  const inFlight = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function track() {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setError(null);
    try {
      const result = await createApplication({
        job_id: jobId,
        ...(resumeId ? { resume_id: resumeId } : {}),
        ...(atsAnalysisId ? { ats_analysis_id: atsAnalysisId } : {}),
      });
      router.push(`/applications/${result.application.id}${result.created ? "" : "?existing=1"}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The application could not be created.");
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <div className={className}>
      <Button variant="secondary" className="h-10" loading={pending} onClick={track}>
        {!pending && <ClipboardList className="size-4" aria-hidden />}
        Track application
      </Button>
      {error && (
        <p role="alert" className="mt-1.5 text-xs font-medium text-red-600">
          {error}
        </p>
      )}
    </div>
  );
}

/** For an ATS analysis of a pasted description: the description is not returned by the API, so it is pasted again. */
export function TrackPastedLink({ resumeId, atsAnalysisId, className }: { resumeId: string; atsAnalysisId: string; className?: string }) {
  const params = new URLSearchParams({ resume: resumeId, ats: atsAnalysisId });
  return (
    <Link href={`/applications/new?${params.toString()}`} className={buttonClasses("secondary", className ?? "h-9")}>
      <ClipboardList className="size-4" aria-hidden />
      Track application
    </Link>
  );
}
