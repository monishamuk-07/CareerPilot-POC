"use client";

import { FileText, RotateCcw, UploadCloud, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, type DragEvent, type KeyboardEvent } from "react";

import { StatusBadge } from "@/components/resumes/status-badge";
import { useResumeStatus } from "@/components/resumes/use-resume-status";
import { Alert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { cn } from "@/lib/cn";
import { formatBytes } from "@/lib/format";
import { getUploadPolicy, retryResume, uploadResume } from "@/lib/resume-api";
import { TERMINAL_STATUSES, type Resume, type UploadPolicy } from "@/types/resume";

const ACCEPT =
  ".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const DEFAULT_MAX_BYTES = 5 * 1024 * 1024;

/** Mirrors the backend checks for quick feedback. The server re-validates the real file content. */
function validateFile(file: File, maxBytes: number): string | null {
  const name = file.name.toLowerCase();
  if (!name.endsWith(".pdf") && !name.endsWith(".docx")) {
    return "Only PDF (.pdf) and Word (.docx) files are supported.";
  }
  if (file.size === 0) return "The file is empty.";
  if (file.size > maxBytes) return `The file is larger than the ${formatBytes(maxBytes)} limit.`;
  return null;
}

type Phase = "idle" | "uploading" | "tracking";

export function ResumeUploader({ onChange }: { onChange: () => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [policy, setPolicy] = useState<UploadPolicy | null>(null);
  const [dragging, setDragging] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [uploaded, setUploaded] = useState<Resume | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [retrying, setRetrying] = useState(false);
  const { status, error: statusError } = useResumeStatus(uploaded?.id ?? null, attempt);

  const maxBytes = policy?.max_upload_bytes ?? DEFAULT_MAX_BYTES;
  const currentStatus = status?.processing_status ?? uploaded?.processing_status;
  const finished = currentStatus ? TERMINAL_STATUSES.has(currentStatus) : false;

  useEffect(() => {
    getUploadPolicy()
      .then(setPolicy)
      .catch(() => setPolicy(null)); // fall back to the default limit; the server enforces the real one
  }, []);

  // Refresh the history once processing reaches a final state.
  useEffect(() => {
    if (finished) onChange();
  }, [finished, onChange]);

  useEffect(() => () => abortRef.current?.abort(), []);

  function chooseFile(candidate: File | undefined) {
    if (!candidate) return;
    setError(validateFile(candidate, maxBytes));
    setFile(candidate);
    setUploaded(null);
    setPhase("idle");
  }

  async function startUpload() {
    if (!file) return;
    const problem = validateFile(file, maxBytes);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setProgress(0);
    setPhase("uploading");
    abortRef.current = new AbortController();
    try {
      const resume = await uploadResume(file, setProgress, abortRef.current.signal);
      setUploaded(resume);
      setPhase("tracking");
      onChange();
    } catch (caught) {
      setPhase("idle");
      setError(caught instanceof ApiError ? caught.message : "The upload failed. Please try again.");
    } finally {
      abortRef.current = null;
    }
  }

  async function retryProcessing() {
    if (!uploaded) return;
    setRetrying(true);
    try {
      const resume = await retryResume(uploaded.id);
      setUploaded(resume);
      setAttempt((count) => count + 1);
      onChange();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not retry processing.");
    } finally {
      setRetrying(false);
    }
  }

  function reset() {
    setFile(null);
    setUploaded(null);
    setError(null);
    setPhase("idle");
    if (inputRef.current) inputRef.current.value = "";
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    if (phase === "uploading") return;
    chooseFile(event.dataTransfer.files?.[0]);
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      inputRef.current?.click();
    }
  }

  const busy = phase === "uploading";

  return (
    <div className="space-y-4">
      <div
        role="button"
        tabIndex={busy ? -1 : 0}
        aria-label="Choose a resume file to upload, or drop it here"
        aria-disabled={busy || undefined}
        onClick={() => !busy && inputRef.current?.click()}
        onKeyDown={onKeyDown}
        onDragOver={(event) => {
          event.preventDefault();
          if (!busy) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cn(
          "flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-10 text-center transition-colors focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-blue-500/25",
          dragging ? "border-blue-500 bg-blue-50" : "border-slate-300 bg-slate-50/60 hover:bg-slate-50",
          busy && "cursor-not-allowed opacity-60",
        )}
      >
        <UploadCloud className="size-10 text-blue-600" aria-hidden />
        <p className="mt-3 text-sm font-semibold text-slate-900">
          Drag and drop your resume, or <span className="text-blue-700 underline">browse</span>
        </p>
        <p className="mt-1 text-xs text-slate-500">
          PDF or Word (.docx), up to {formatBytes(maxBytes)}
          {policy ? `, ${policy.max_pages} pages max` : ""}. Scanned (image-only) files are not supported.
        </p>
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          className="sr-only"
          tabIndex={-1}
          onChange={(event) => chooseFile(event.target.files?.[0])}
        />
      </div>

      {policy && !policy.ai_extraction_enabled && (
        <Alert tone="error">
          AI extraction is not configured on this server. Files are stored and their text is read, but
          no profile will be created until an AI provider is configured.
        </Alert>
      )}

      {error && <Alert tone="error">{error}</Alert>}

      {file && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <FileText className="size-8 shrink-0 text-slate-400" aria-hidden />
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-slate-900">{file.name}</p>
                <p className="text-xs text-slate-500">{formatBytes(file.size)}</p>
              </div>
            </div>
            {phase === "idle" && (
              <button
                type="button"
                onClick={reset}
                className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                aria-label="Remove selected file"
              >
                <X className="size-4" aria-hidden />
              </button>
            )}
          </div>

          {phase === "uploading" && (
            <div className="mt-4">
              <div
                className="h-2 overflow-hidden rounded-full bg-slate-100"
                role="progressbar"
                aria-label="Upload progress"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(progress * 100)}
              >
                <div
                  className="h-full rounded-full bg-gradient-to-r from-blue-600 to-violet-600 transition-[width]"
                  style={{ width: `${Math.round(progress * 100)}%` }}
                />
              </div>
              <div className="mt-2 flex items-center justify-between text-xs text-slate-500">
                <span>Uploading… {Math.round(progress * 100)}%</span>
                <button type="button" className="font-medium text-slate-700 hover:underline" onClick={() => abortRef.current?.abort()}>
                  Cancel
                </button>
              </div>
            </div>
          )}

          {phase === "tracking" && uploaded && currentStatus && (
            <div className="mt-4 space-y-3" aria-live="polite">
              <div className="flex flex-wrap items-center gap-3">
                <StatusBadge status={currentStatus} />
                <span className="text-sm text-slate-600">
                  {currentStatus === "uploaded" && "Uploaded. Waiting for the processing service…"}
                  {currentStatus === "processing" && "Reading your resume and extracting your profile…"}
                  {currentStatus === "completed" && "Your profile is ready."}
                  {currentStatus === "needs_review" &&
                    "Your profile is ready, but some details need your review."}
                  {currentStatus === "failed" && "Processing did not finish."}
                </span>
              </div>
              {status?.is_stalled && (
                <Alert tone="error">
                  Processing is taking longer than expected. The background worker may not be running.
                </Alert>
              )}
              {currentStatus === "failed" && status?.extraction_error && (
                <Alert tone="error">{status.extraction_error}</Alert>
              )}
              {statusError && <p className="text-xs text-red-600">{statusError}</p>}
              <div className="flex flex-wrap gap-2">
                {(currentStatus === "completed" || currentStatus === "needs_review") && (
                  <Link href="/candidate-profile" className={buttonClasses("primary", "h-10")}>
                    {currentStatus === "needs_review" ? "Review profile" : "View profile"}
                  </Link>
                )}
                {status?.can_retry && (
                  <Button variant="secondary" className="h-10" onClick={retryProcessing} loading={retrying}>
                    {!retrying && <RotateCcw className="size-4" aria-hidden />}
                    Retry processing
                  </Button>
                )}
                {finished && (
                  <Button variant="ghost" className="h-10" onClick={reset}>
                    Upload another file
                  </Button>
                )}
              </div>
            </div>
          )}

          {phase === "idle" && !error && (
            <div className="mt-4 flex justify-end">
              <Button onClick={startUpload}>
                <UploadCloud className="size-4" aria-hidden />
                Upload and analyse
              </Button>
            </div>
          )}
          {phase === "idle" && error && (
            <div className="mt-4 flex justify-end">
              <Button variant="secondary" onClick={() => inputRef.current?.click()}>
                Choose a different file
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
