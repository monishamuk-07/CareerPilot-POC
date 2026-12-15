"use client";

import { ArrowLeft, ClipboardList } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { JobPicker } from "@/components/ats/ats-workspace";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { TextArea } from "@/components/ui/text-area";
import { TextField } from "@/components/ui/text-field";
import { ApiError } from "@/lib/api-client";
import { createApplication } from "@/lib/application-api";
import { MAX_NOTES_CHARS, STATUSES, STATUS_TEXT, safeUrl } from "@/lib/application-format";
import { JD_MAX_CHARS, JD_MIN_CHARS } from "@/lib/ats-format";
import { cn } from "@/lib/cn";
import { listResumes } from "@/lib/resume-api";
import type { ApplicationInput, ApplicationStatus } from "@/types/application";
import type { JobSummary } from "@/types/job";
import type { Resume } from "@/types/resume";

type Source = "job" | "custom";
type Errors = Partial<Record<"job" | "job_title" | "job_description" | "application_url" | "notes" | "form", string>>;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function linkParam(value: string | null): string {
  return value && UUID.test(value) ? value : "";
}

const SELECT =
  "h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/15";

/** Track a saved job or a pasted job description. Opening it again for a tracked job shows the existing one. */
export function NewApplicationForm() {
  const router = useRouter();
  const params = useSearchParams();
  const atsId = linkParam(params.get("ats"));
  const presetResume = linkParam(params.get("resume"));

  const [source, setSource] = useState<Source>(atsId ? "custom" : "job");
  const [job, setJob] = useState<JobSummary | null>(null);
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [location, setLocation] = useState("");
  const [url, setUrl] = useState("");
  const [description, setDescription] = useState("");
  const [status, setStatus] = useState<ApplicationStatus>("saved");
  const [resumeId, setResumeId] = useState(presetResume);
  const [notes, setNotes] = useState("");
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [errors, setErrors] = useState<Errors>({});
  const [submitting, setSubmitting] = useState(false);
  const inFlight = useRef(false);

  useEffect(() => {
    let cancelled = false;
    listResumes()
      .then((data) => {
        if (!cancelled) setResumes(data.items);
      })
      .catch(() => {
        // Linking a resume is optional; the form works without the list.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function validate(): Errors {
    const found: Errors = {};
    if (source === "job" && !job) found.job = "Choose a job.";
    if (source === "custom") {
      if (!title.trim()) found.job_title = "Enter the job title.";
      const length = description.trim().length;
      if (length < JD_MIN_CHARS) found.job_description = `Paste at least ${JD_MIN_CHARS} characters of the job description.`;
      if (length > JD_MAX_CHARS) found.job_description = `The description is too long (at most ${JD_MAX_CHARS.toLocaleString()} characters).`;
      if (url.trim() && !safeUrl(url.trim())) found.application_url = "Enter a full http(s) link.";
    }
    if (notes.length > MAX_NOTES_CHARS) found.notes = `Notes can be at most ${MAX_NOTES_CHARS.toLocaleString()} characters.`;
    return found;
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    const found = validate();
    setErrors(found);
    if (Object.keys(found).length > 0) return;

    const links = {
      status,
      ...(resumeId ? { resume_id: resumeId } : {}),
      ...(atsId && source === "custom" ? { ats_analysis_id: atsId } : {}),
      ...(notes.trim() ? { notes: notes.trim() } : {}),
    };
    const input: ApplicationInput =
      source === "job" && job
        ? { job_id: job.id, ...links }
        : {
            job_description: description.trim(),
            job_title: title.trim(),
            ...(company.trim() ? { company_name: company.trim() } : {}),
            ...(location.trim() ? { location: location.trim() } : {}),
            ...(url.trim() ? { application_url: url.trim() } : {}),
            ...links,
          };

    inFlight.current = true;
    setSubmitting(true);
    try {
      const result = await createApplication(input);
      router.push(`/applications/${result.application.id}${result.created ? "" : "?existing=1"}`);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrors({ ...(err.fieldErrors as Errors), form: err.message });
      } else {
        setErrors({ form: "The application could not be created." });
      }
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-5">
      <Link href="/applications" className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900">
        <ArrowLeft className="size-4" aria-hidden />
        Back to applications
      </Link>
      <form onSubmit={submit} noValidate className="space-y-5 rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm sm:p-6">
        <fieldset>
          <legend className="text-sm font-medium text-slate-700">Job</legend>
          <div className="mt-2 inline-flex rounded-lg bg-slate-100 p-1">
            {(["job", "custom"] as const).map((value) => (
              <label
                key={value}
                className={cn(
                  "cursor-pointer rounded-md px-3 py-1.5 text-sm font-medium has-[:focus-visible]:ring-4 has-[:focus-visible]:ring-blue-500/25",
                  source === value ? "bg-white text-slate-900 shadow-sm" : "text-slate-600",
                )}
              >
                <input type="radio" name="application-source" value={value} className="sr-only" checked={source === value} onChange={() => setSource(value)} />
                {value === "job" ? "A saved job" : "Paste a description"}
              </label>
            ))}
          </div>
        </fieldset>

        {atsId && source === "custom" && (
          <Alert tone="info">
            This application will be linked to your ATS check. Paste the same job description again: CareerPilot does not
            copy it from the analysis.
          </Alert>
        )}

        {source === "job" ? (
          <div>
            <JobPicker selected={job} onSelect={setJob} legend="Job to track" name="application-job" />
            {errors.job && <p className="mt-1.5 text-xs font-medium text-red-600">{errors.job}</p>}
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label="Job title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} error={errors.job_title} required />
            <TextField label="Company (optional)" value={company} onChange={(e) => setCompany(e.target.value)} maxLength={200} />
            <TextField label="Location (optional)" value={location} onChange={(e) => setLocation(e.target.value)} maxLength={200} />
            <TextField
              label="Application link (optional)"
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://"
              error={errors.application_url}
            />
            <div className="sm:col-span-2">
              <TextArea
                label="Job description"
                rows={10}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                error={errors.job_description}
                hint={`${description.trim().length.toLocaleString()} characters (at least ${JD_MIN_CHARS}). Drafts are written from this text.`}
              />
            </div>
          </div>
        )}

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="new-status" className="block text-sm font-medium text-slate-700">
              Status
            </label>
            <select id="new-status" className={SELECT} value={status} onChange={(e) => setStatus(e.target.value as ApplicationStatus)}>
              {STATUSES.map((value) => (
                <option key={value} value={value}>
                  {STATUS_TEXT[value]}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1.5">
            <label htmlFor="new-resume" className="block text-sm font-medium text-slate-700">
              Resume used (optional)
            </label>
            <select id="new-resume" className={SELECT} value={resumeId} onChange={(e) => setResumeId(e.target.value)}>
              <option value="">None</option>
              {resumes.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.original_filename}
                </option>
              ))}
              {resumeId && !resumes.some((item) => item.id === resumeId) && <option value={resumeId}>Resume from your ATS check</option>}
            </select>
          </div>
        </div>

        <TextArea
          label="Private notes (optional)"
          rows={3}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          error={errors.notes}
          hint="Only you can see notes. They are never sent to the AI."
        />

        {errors.form && <Alert tone="error">{errors.form}</Alert>}
        <Button type="submit" loading={submitting}>
          {!submitting && <ClipboardList className="size-4" aria-hidden />}
          Track application
        </Button>
      </form>
    </div>
  );
}
