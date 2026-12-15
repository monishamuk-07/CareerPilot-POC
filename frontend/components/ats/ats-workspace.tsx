"use client";

import { FileSearch, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { AtsHistory } from "@/components/ats/ats-history";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { TextArea } from "@/components/ui/text-area";
import { TextField } from "@/components/ui/text-field";
import { ApiError } from "@/lib/api-client";
import { analyzeResume } from "@/lib/ats-api";
import { JD_MAX_CHARS, JD_MIN_CHARS, resumeEligibility, type ResumeEligibility } from "@/lib/ats-format";
import { cn } from "@/lib/cn";
import { searchJobs } from "@/lib/job-api";
import { EMPTY_QUERY } from "@/lib/job-query";
import { listResumes } from "@/lib/resume-api";
import type { AnalyzeInput } from "@/types/ats";
import type { JobSummary } from "@/types/job";
import type { Resume } from "@/types/resume";

type Mode = "job" | "custom";
type ResumesLoad = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; items: Resume[] };
type JobsLoad = { status: "idle" | "loading" } | { status: "error"; message: string } | { status: "ready"; items: JobSummary[]; total: number };

const ELIGIBILITY_NOTE: Record<ResumeEligibility, string> = {
  ready: "",
  text_only: " (text only)",
  processing: " (still processing)",
  unusable: " (cannot be analysed)",
};

function message(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

export function JobPicker({
  selected,
  onSelect,
  legend = "Job to analyse against",
  name = "ats-job",
}: {
  selected: JobSummary | null;
  onSelect: (job: JobSummary) => void;
  legend?: string;
  name?: string;
}) {
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [jobs, setJobs] = useState<JobsLoad>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    searchJobs({ ...EMPTY_QUERY, q: submitted })
      .then((data) => {
        if (!cancelled) setJobs({ status: "ready", items: data.items, total: data.total });
      })
      .catch((error: unknown) => {
        if (!cancelled) setJobs({ status: "error", message: message(error, "Jobs could not be loaded.") });
      });
    return () => {
      cancelled = true;
    };
  }, [submitted]);

  function search(event: { preventDefault(): void }) {
    event.preventDefault();
    if (query.trim() === submitted) return;
    setJobs({ status: "loading" });
    setSubmitted(query.trim());
  }

  return (
    <div className="space-y-3">
      <div role="search" className="flex items-end gap-2">
        <div className="flex-1">
          <TextField
            label="Search saved jobs"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") search(event);
            }}
            placeholder="Title, company, or skill"
            maxLength={200}
          />
        </div>
        <Button variant="secondary" onClick={search} aria-label="Search jobs">
          <Search className="size-4" aria-hidden />
        </Button>
      </div>
      {jobs.status === "loading" && <Spinner className="size-5 text-blue-600" label="Loading jobs" />}
      {jobs.status === "error" && <Alert tone="error">{jobs.message}</Alert>}
      {jobs.status === "ready" && jobs.items.length === 0 && (
        <p className="text-sm text-slate-500">
          No jobs found. Try another search, <Link className="font-medium text-blue-700 hover:underline" href="/jobs/new">add a job</Link>, or paste the description instead.
        </p>
      )}
      {jobs.status === "ready" && jobs.items.length > 0 && (
        <fieldset>
          <legend className="sr-only">{legend}</legend>
          <ul className="max-h-72 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200">
            {jobs.items.map((job) => (
              <li key={job.id}>
                <label
                  className={cn(
                    "flex cursor-pointer items-start gap-3 px-3 py-2.5 text-sm hover:bg-slate-50",
                    selected?.id === job.id && "bg-blue-50/60",
                  )}
                >
                  <input
                    type="radio"
                    name={name}
                    className="mt-1"
                    checked={selected?.id === job.id}
                    onChange={() => onSelect(job)}
                  />
                  <span className="min-w-0">
                    <span className="block font-medium text-slate-900">{job.title}</span>
                    <span className="block truncate text-xs text-slate-500">
                      {job.company_name ?? "Company not stated"}
                      {job.location && ` · ${job.location}`}
                      {job.is_manual && " · Added by you"}
                      {job.description_is_snippet && " · Short description only"}
                    </span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          {jobs.total > jobs.items.length && (
            <p className="mt-1.5 text-xs text-slate-500">
              Showing {jobs.items.length} of {jobs.total}. Search to narrow the list.
            </p>
          )}
        </fieldset>
      )}
    </div>
  );
}

/** Start an analysis (saved job or pasted description) and see past analyses. */
export function AtsWorkspace() {
  const router = useRouter();
  const [resumes, setResumes] = useState<ResumesLoad>({ status: "loading" });
  const [resumeId, setResumeId] = useState("");
  const [mode, setMode] = useState<Mode>("job");
  const [job, setJob] = useState<JobSummary | null>(null);
  const [description, setDescription] = useState("");
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    let cancelled = false;
    listResumes()
      .then((data) => {
        if (cancelled) return;
        setResumes({ status: "ready", items: data.items });
        const first = data.items.find((item) => resumeEligibility(item) === "ready") ??
          data.items.find((item) => resumeEligibility(item) === "text_only");
        if (first) setResumeId(first.id);
      })
      .catch((error: unknown) => {
        if (!cancelled) setResumes({ status: "error", message: message(error, "Your resumes could not be loaded.") });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const selectedResume = resumes.status === "ready" ? resumes.items.find((item) => item.id === resumeId) : undefined;
  const length = description.trim().length;

  function validate(): Record<string, string> {
    const found: Record<string, string> = {};
    if (!resumeId) found.resume_id = "Choose a resume.";
    if (mode === "job" && !job) found.job_id = "Choose a job.";
    if (mode === "custom") {
      if (length === 0) found.job_description = "Paste the job description.";
      else if (length < JD_MIN_CHARS) found.job_description = `Paste the full job description (at least ${JD_MIN_CHARS} characters).`;
      else if (length > JD_MAX_CHARS) found.job_description = `The job description can be at most ${JD_MAX_CHARS.toLocaleString()} characters.`;
    }
    return found;
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = validate();
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length > 0) return;

    const input: AnalyzeInput =
      mode === "job" && job
        ? { resume_id: resumeId, job_id: job.id }
        : {
            resume_id: resumeId,
            job_description: description,
            ...(title.trim() ? { job_title: title.trim() } : {}),
            ...(company.trim() ? { company_name: company.trim() } : {}),
          };
    setSubmitting(true);
    try {
      const accepted = await analyzeResume(input);
      router.push(`/ats/${accepted.analysis.id}`);
    } catch (error) {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length > 0) setErrors(error.fieldErrors);
      setFormError(message(error, "The analysis could not be started."));
      setSubmitting(false);
    }
  }

  if (resumes.status === "loading") {
    return (
      <div className="flex justify-center py-16">
        <Spinner className="size-5 text-blue-600" label="Loading your resumes" />
      </div>
    );
  }
  if (resumes.status === "error") return <Alert tone="error">{resumes.message}</Alert>;

  const usable = resumes.items.filter((item) => ["ready", "text_only"].includes(resumeEligibility(item)));

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <Card>
        <CardHeader
          title="New analysis"
          description="Compare one of your resumes with a job description. You get an estimate with the reasons behind it."
        />
        {usable.length === 0 ? (
          <div className="space-y-3 text-sm text-slate-600">
            <p>
              {resumes.items.length === 0
                ? "Upload a resume first. Analyses use the text extracted from your own resumes."
                : "None of your resumes can be analysed yet. Wait for processing to finish, or upload a text-based PDF or DOCX."}
            </p>
            <Link href="/resumes" className="font-semibold text-blue-700 hover:underline">
              Go to resumes
            </Link>
          </div>
        ) : (
          <form onSubmit={submit} noValidate className="space-y-5">
            {formError && <Alert tone="error">{formError}</Alert>}
            <div className="space-y-1.5">
              <label htmlFor="ats-resume" className="block text-sm font-medium text-slate-700">
                Resume
              </label>
              <select
                id="ats-resume"
                value={resumeId}
                onChange={(event) => setResumeId(event.target.value)}
                aria-invalid={errors.resume_id ? true : undefined}
                className="h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-900 shadow-sm focus:border-blue-500 focus:ring-4 focus:ring-blue-500/15 focus:outline-none"
              >
                {resumes.items.map((item) => {
                  const eligibility = resumeEligibility(item);
                  return (
                    <option key={item.id} value={item.id} disabled={eligibility === "processing" || eligibility === "unusable"}>
                      {item.original_filename}
                      {ELIGIBILITY_NOTE[eligibility]}
                    </option>
                  );
                })}
              </select>
              {selectedResume && resumeEligibility(selectedResume) === "text_only" && (
                <p className="text-xs text-amber-800">
                  This resume was not processed by AI, so only its text is analysed and some parts (such as years of
                  experience) may not be assessed.
                </p>
              )}
              {errors.resume_id && <p className="text-xs font-medium text-red-600">{errors.resume_id}</p>}
            </div>

            <fieldset className="space-y-3">
              <legend className="text-sm font-medium text-slate-700">Job description</legend>
              <div className="inline-flex rounded-lg bg-slate-100 p-1 text-sm">
                {(
                  [
                    ["job", "Saved job"],
                    ["custom", "Paste a description"],
                  ] as const
                ).map(([value, label]) => (
                  <label
                    key={value}
                    className={cn(
                      "cursor-pointer rounded-md px-3 py-1.5 font-medium transition-colors has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-blue-500/40",
                      mode === value ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900",
                    )}
                  >
                    <input
                      type="radio"
                      name="ats-source"
                      value={value}
                      className="sr-only"
                      checked={mode === value}
                      onChange={() => {
                        setMode(value);
                        setErrors({});
                      }}
                    />
                    {label}
                  </label>
                ))}
              </div>

              {mode === "job" ? (
                <div className="space-y-1.5">
                  <JobPicker selected={job} onSelect={setJob} />
                  {errors.job_id && <p className="text-xs font-medium text-red-600">{errors.job_id}</p>}
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <TextField label="Job title (optional)" value={title} maxLength={300} onChange={(event) => setTitle(event.target.value)} />
                    <TextField label="Company (optional)" value={company} maxLength={200} onChange={(event) => setCompany(event.target.value)} />
                  </div>
                  <TextArea
                    label="Job description text"
                    rows={12}
                    value={description}
                    onChange={(event) => setDescription(event.target.value)}
                    error={errors.job_description}
                    placeholder="Paste the full job description, including the requirements."
                    hint={
                      <span className={cn(length > JD_MAX_CHARS && "font-medium text-red-600")}>
                        {length.toLocaleString()} / {JD_MAX_CHARS.toLocaleString()} characters (at least {JD_MIN_CHARS}). The pasted
                        text is stored with this analysis so you can see it later; delete the analysis to remove it.
                      </span>
                    }
                  />
                </div>
              )}
            </fieldset>

            <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
              <Button type="submit" loading={submitting}>
                {!submitting && <FileSearch className="size-4" aria-hidden />}
                Analyse resume
              </Button>
              <p className="text-xs text-slate-500">
                An independent estimate of how well your resume&apos;s text covers the job. It is not any employer&apos;s ATS
                score and does not guarantee an interview.
              </p>
            </div>
          </form>
        )}
      </Card>

      <Card>
        <CardHeader title="History" description="Your previous analyses. Outdated ones were made before the resume or job changed." />
        <AtsHistory />
      </Card>
    </div>
  );
}
