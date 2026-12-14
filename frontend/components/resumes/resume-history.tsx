"use client";

import { Download, RotateCcw, Trash2 } from "lucide-react";
import { useState } from "react";

import { StatusBadge } from "@/components/resumes/status-badge";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { formatBytes, formatDateTime } from "@/lib/format";
import { deleteResume, resumeDownloadUrl, retryResume } from "@/lib/resume-api";
import type { Resume } from "@/types/resume";

interface ResumeHistoryProps {
  resumes: Resume[] | null;
  loadError: string | null;
  onChange: () => void;
}

export function ResumeHistory({ resumes, loadError, onChange }: ResumeHistoryProps) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(id: string, action: () => Promise<unknown>) {
    setBusyId(id);
    setError(null);
    try {
      await action();
      onChange();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The action failed. Please try again.");
    } finally {
      setBusyId(null);
    }
  }

  function confirmDelete(resume: Resume) {
    const ok = window.confirm(
      `Delete "${resume.original_filename}"? The file and the data extracted from it will be removed. Your own profile edits are kept.`,
    );
    if (ok) void run(resume.id, () => deleteResume(resume.id));
  }

  if (loadError) return <Alert tone="error">{loadError}</Alert>;
  if (!resumes) {
    return (
      <div className="flex justify-center py-6">
        <Spinner className="size-5 text-blue-600" label="Loading resumes" />
      </div>
    );
  }
  if (resumes.length === 0) {
    return <p className="text-sm text-slate-500">You have not uploaded a resume yet.</p>;
  }

  return (
    <div className="space-y-3">
      {error && <Alert tone="error">{error}</Alert>}
      <ul className="divide-y divide-slate-100">
        {resumes.map((resume) => (
          <li key={resume.id} className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <p className="truncate text-sm font-medium text-slate-900">{resume.original_filename}</p>
                {resume.is_profile_source && (
                  <span className="rounded-full bg-violet-50 px-2 py-0.5 text-xs font-medium text-violet-700">
                    Used for your profile
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500">
                {resume.file_type.toUpperCase()} · {formatBytes(resume.file_size)}
                {resume.page_count ? ` · ${resume.page_count} page${resume.page_count === 1 ? "" : "s"}` : ""} ·
                Uploaded {formatDateTime(resume.created_at)}
              </p>
              {resume.processing_status === "failed" && resume.extraction_error && (
                <p className="text-xs text-red-700">{resume.extraction_error}</p>
              )}
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <StatusBadge status={resume.processing_status} />
              <a
                href={resumeDownloadUrl(resume.id)}
                className="inline-flex size-9 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-900"
                aria-label={`Download ${resume.original_filename}`}
                title="Download original"
              >
                <Download className="size-4" aria-hidden />
              </a>
              {resume.can_retry && (
                <Button
                  variant="ghost"
                  className="h-9 px-2"
                  loading={busyId === resume.id}
                  onClick={() => void run(resume.id, () => retryResume(resume.id))}
                  aria-label={`Retry processing ${resume.original_filename}`}
                  title="Retry processing"
                >
                  {busyId !== resume.id && <RotateCcw className="size-4" aria-hidden />}
                </Button>
              )}
              <Button
                variant="ghost"
                className="h-9 px-2 hover:text-red-700"
                disabled={busyId === resume.id || resume.processing_status === "processing"}
                onClick={() => confirmDelete(resume)}
                aria-label={`Delete ${resume.original_filename}`}
                title="Delete"
              >
                <Trash2 className="size-4" aria-hidden />
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
