"use client";

import { ArrowLeft, CalendarClock, ExternalLink, FileText, PenLine, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { ApplicationStatusBadge, ReviewNotice } from "@/components/applications/application-badges";
import { StatusChanger, StatusTimeline } from "@/components/applications/application-status";
import { DocumentPanel } from "@/components/applications/document-panel";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { TextArea } from "@/components/ui/text-area";
import { TextField } from "@/components/ui/text-field";
import { ApiError } from "@/lib/api-client";
import { deleteApplication, getApplication, updateApplication } from "@/lib/application-api";
import { MAX_NOTES_CHARS, formatDate, fromLocalInput, safeUrl, toLocalInput } from "@/lib/application-format";
import { JD_MAX_CHARS, JD_MIN_CHARS, LABEL_TEXT } from "@/lib/ats-format";
import { formatDateTime } from "@/lib/format";
import { listResumes } from "@/lib/resume-api";
import type { ApplicationDetail, ApplicationUpdate } from "@/types/application";
import type { Resume } from "@/types/resume";

type Load = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; data: ApplicationDetail };

function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm sm:p-6">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-slate-900">{title}</h2>
        {action}
      </div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-0.5 py-2 sm:grid-cols-[10rem_1fr] sm:gap-3">
      <dt className="text-xs font-medium tracking-wide text-slate-500 uppercase">{label}</dt>
      <dd className="text-sm text-slate-900">{children}</dd>
    </div>
  );
}

const SELECT =
  "h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/15";

function initialValues(application: ApplicationDetail): Record<string, string> {
  return {
    next_step: application.next_step ?? "",
    next_step_at: toLocalInput(application.next_step_at),
    applied_at: toLocalInput(application.applied_at),
    notes: application.notes ?? "",
    resume_id: application.resume?.id ?? "",
    ats_analysis_id: application.ats_analysis_id ?? "",
    job_title: application.job_title,
    company_name: application.company_name ?? "",
    location: application.location ?? "",
    application_url: application.application_url ?? "",
    job_description: application.job_description ?? "",
  };
}

const TEXT_FIELDS = ["next_step", "notes", "job_title", "company_name", "location", "application_url", "job_description"];
const REQUIRED_TEXT = new Set(["job_title", "job_description"]);
const JOB_FIELDS = new Set(["job_title", "company_name", "location", "application_url", "job_description"]);

/**
 * Only the fields the user touched are sent (compared with what the form was loaded with, so text the server
 * normalised is not re-sent). An emptied optional field is cleared with null.
 */
function changes(application: ApplicationDetail, values: Record<string, string>): ApplicationUpdate {
  const initial = initialValues(application);
  const result: Record<string, string | null> = {};
  for (const name of Object.keys(initial)) {
    if (values[name] === initial[name]) continue;
    if (JOB_FIELDS.has(name) && application.source_type !== "custom") continue;
    if (name === "next_step_at" || name === "applied_at") {
      result[name] = fromLocalInput(values[name]);
    } else if (TEXT_FIELDS.includes(name)) {
      const trimmed = values[name].trim();
      result[name] = trimmed || (REQUIRED_TEXT.has(name) ? "" : null);
    } else {
      result[name] = values[name] || null;
    }
  }
  return result as ApplicationUpdate;
}

function DetailsForm({
  application,
  onSaved,
  onCancel,
}: {
  application: ApplicationDetail;
  onSaved: (next: ApplicationDetail) => void;
  onCancel: () => void;
}) {
  const custom = application.source_type === "custom";
  const [values, setValues] = useState<Record<string, string>>(() => initialValues(application));
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    listResumes()
      .then((data) => {
        if (!cancelled) setResumes(data.items);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const set = (name: string) => (event: { target: { value: string } }) =>
    setValues((current) => ({ ...current, [name]: event.target.value }));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const found: Record<string, string> = {};
    if (values.notes.length > MAX_NOTES_CHARS) found.notes = `Notes can be at most ${MAX_NOTES_CHARS.toLocaleString()} characters.`;
    if (custom) {
      if (!values.job_title.trim()) found.job_title = "Enter the job title.";
      const length = values.job_description.trim().length;
      if (length < JD_MIN_CHARS || length > JD_MAX_CHARS) found.job_description = `The description must be ${JD_MIN_CHARS}–${JD_MAX_CHARS.toLocaleString()} characters.`;
      if (values.application_url.trim() && !safeUrl(values.application_url.trim())) found.application_url = "Enter a full http(s) link.";
    }
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    const update = changes(application, values);
    if (Object.keys(update).length === 0) {
      onCancel();
      return;
    }
    setSaving(true);
    try {
      onSaved(await updateApplication(application.id, update));
    } catch (err) {
      setErrors(err instanceof ApiError ? { ...err.fieldErrors, form: err.message } : { form: "Your changes could not be saved." });
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-4" aria-label="Edit application details">
      {custom && (
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Job title" value={values.job_title} onChange={set("job_title")} maxLength={300} error={errors.job_title} />
          <TextField label="Company" value={values.company_name} onChange={set("company_name")} maxLength={200} />
          <TextField label="Location" value={values.location} onChange={set("location")} maxLength={200} />
          <TextField label="Application link" type="url" value={values.application_url} onChange={set("application_url")} error={errors.application_url} />
          <div className="sm:col-span-2">
            <TextArea label="Job description" rows={8} value={values.job_description} onChange={set("job_description")} error={errors.job_description} hint="Changing it marks existing drafts as out of date." />
          </div>
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Next step" value={values.next_step} onChange={set("next_step")} maxLength={200} placeholder="For example: technical interview" />
        <TextField label="Next step date" type="datetime-local" value={values.next_step_at} onChange={set("next_step_at")} />
        <TextField label="Applied on" type="datetime-local" value={values.applied_at} onChange={set("applied_at")} />
        <div className="space-y-1.5">
          <label htmlFor="details-resume" className="block text-sm font-medium text-slate-700">
            Resume used
          </label>
          <select id="details-resume" className={SELECT} value={values.resume_id} onChange={set("resume_id")}>
            <option value="">None</option>
            {resumes.map((item) => (
              <option key={item.id} value={item.id}>
                {item.original_filename}
              </option>
            ))}
            {application.resume && !resumes.some((item) => item.id === application.resume?.id) && (
              <option value={application.resume.id}>{application.resume.original_filename}</option>
            )}
          </select>
        </div>
        {application.ats_analyses.length > 0 && (
          <div className="space-y-1.5">
            <label htmlFor="details-ats" className="block text-sm font-medium text-slate-700">
              Linked ATS check
            </label>
            <select id="details-ats" className={SELECT} value={values.ats_analysis_id} onChange={set("ats_analysis_id")}>
              <option value="">None</option>
              {application.ats_analyses.map((item) => (
                <option key={item.id} value={item.id}>
                  {formatDateTime(item.created_at)}
                  {item.overall_score !== null ? ` · ${Math.round(item.overall_score)}/100` : ` · ${item.status}`}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>
      <TextArea label="Private notes" rows={4} value={values.notes} onChange={set("notes")} error={errors.notes} hint="Only you can see notes. They are never sent to the AI." />
      {errors.form && <Alert tone="error">{errors.form}</Alert>}
      <div className="flex gap-2">
        <Button type="submit" className="h-10" loading={saving}>
          Save details
        </Button>
        <Button variant="ghost" className="h-10" disabled={saving} onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function Overview({ application }: { application: ApplicationDetail }) {
  const url = safeUrl(application.application_url);
  return (
    <dl className="divide-y divide-slate-100">
      <Row label="Job">
        {application.source_type === "job" ? (
          application.job_id && application.job_available ? (
            <Link href={`/jobs/${application.job_id}`} className="font-medium text-blue-700 hover:underline">
              View saved job
            </Link>
          ) : (
            <span className="text-amber-700">The saved job is no longer listed</span>
          )
        ) : (
          "Pasted description"
        )}
      </Row>
      <Row label="Application link">
        {url ? (
          <a href={url} target="_blank" rel="noopener noreferrer nofollow" className="inline-flex items-center gap-1 font-medium text-blue-700 hover:underline">
            Open the employer&apos;s page
            <ExternalLink className="size-3.5" aria-hidden />
            <span className="sr-only">(opens in a new tab)</span>
          </a>
        ) : (
          <span className="text-slate-400">Not set</span>
        )}
      </Row>
      <Row label="Resume used">
        {application.resume ? (
          <span className="inline-flex items-center gap-1.5">
            <FileText className="size-4 text-slate-400" aria-hidden />
            {application.resume.original_filename}
          </span>
        ) : (
          <span className="text-slate-400">Not linked</span>
        )}
      </Row>
      <Row label="Next step">
        {application.next_step ? (
          <span className="inline-flex items-center gap-1.5">
            <CalendarClock className="size-4 text-slate-400" aria-hidden />
            {application.next_step}
            {application.next_step_at && ` · ${formatDateTime(application.next_step_at)}`}
          </span>
        ) : (
          <span className="text-slate-400">None</span>
        )}
      </Row>
      <Row label="Applied on">{application.applied_at ? formatDate(application.applied_at) : <span className="text-slate-400">Not yet</span>}</Row>
      <Row label="Tracked since">{formatDate(application.created_at)}</Row>
      <Row label="Notes">
        {application.notes ? <span className="whitespace-pre-line">{application.notes}</span> : <span className="text-slate-400">None</span>}
      </Row>
    </dl>
  );
}

function AtsList({ application }: { application: ApplicationDetail }) {
  if (application.ats_analyses.length === 0) {
    return (
      <p className="text-sm text-slate-500">
        No ATS check for this job yet.{" "}
        <Link href="/ats" className="font-medium text-blue-700 hover:underline">
          Run one
        </Link>{" "}
        to see how your resume covers it.
      </p>
    );
  }
  return (
    <ul className="divide-y divide-slate-100">
      {application.ats_analyses.map((item) => (
        <li key={item.id} className="flex items-center justify-between gap-3 py-2.5 text-sm">
          <Link href={`/ats/${item.id}`} className="font-medium text-blue-700 hover:underline">
            {formatDateTime(item.created_at)}
          </Link>
          <span className="flex items-center gap-2 text-slate-600">
            {item.linked && <span className="rounded bg-blue-50 px-1.5 py-0.5 text-xs font-medium text-blue-700">Linked</span>}
            {item.overall_score !== null && item.label
              ? `${Math.round(item.overall_score)}/100 · ${LABEL_TEXT[item.label]}`
              : item.status}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** One application: overview, status and history, job snapshot, ATS checks and drafts. */
export function ApplicationWorkspace() {
  const params = useParams<{ applicationId: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const id = params.applicationId;
  const [state, setState] = useState<Load>({ status: "loading" });
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getApplication(id)
      .then((data) => {
        if (!cancelled) setState({ status: "ready", data });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const notFound = err instanceof ApiError && (err.status === 404 || err.status === 422);
        setState({
          status: "error",
          message: notFound ? "This application does not exist or has been deleted." : err instanceof ApiError ? err.message : "The application could not be loaded.",
        });
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  async function remove() {
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteApplication(id);
      router.push("/applications");
    } catch (err) {
      setDeleteError(err instanceof ApiError ? err.message : "The application could not be deleted.");
      setDeleting(false);
      setConfirmDelete(false);
    }
  }

  const back = (
    <Link href="/applications" className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900">
      <ArrowLeft className="size-4" aria-hidden />
      Back to applications
    </Link>
  );

  if (state.status === "loading") {
    return (
      <div className="flex justify-center py-16">
        <Spinner className="size-5 text-blue-600" label="Loading application" />
      </div>
    );
  }
  if (state.status === "error") {
    return (
      <div className="space-y-4">
        {back}
        <Alert tone="error">{state.message}</Alert>
      </div>
    );
  }

  const application = state.data;
  const update = (next: ApplicationDetail) => setState({ status: "ready", data: next });

  return (
    <div className="space-y-5">
      {back}
      {search.get("existing") === "1" && <Alert tone="info">You already track this job, so your existing application is shown.</Alert>}

      <header className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm sm:p-6">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0 space-y-1.5">
            <ApplicationStatusBadge status={application.status} />
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">{application.job_title}</h1>
            <p className="text-sm text-slate-600">
              {[application.company_name ?? "Company not stated", application.location].filter(Boolean).join(" · ")}
            </p>
            <p className="text-xs text-slate-500">
              {application.status === "saved" ? "Saved" : "Status changed"} {formatDateTime(application.status_changed_at)}
            </p>
          </div>
          <div className="flex gap-2">
            {confirmDelete ? (
              <>
                <Button variant="secondary" className="h-9" loading={deleting} onClick={remove}>
                  Confirm delete
                </Button>
                <Button variant="ghost" className="h-9" disabled={deleting} onClick={() => setConfirmDelete(false)}>
                  Cancel
                </Button>
              </>
            ) : (
              <Button variant="ghost" className="h-9 text-red-700 hover:bg-red-50" onClick={() => setConfirmDelete(true)}>
                <Trash2 className="size-4" aria-hidden />
                Delete application
              </Button>
            )}
          </div>
        </div>
        {confirmDelete && (
          <p className="mt-3 text-sm text-slate-600">This deletes the application, its history and all its drafts.</p>
        )}
        {deleteError && (
          <div className="mt-3">
            <Alert tone="error">{deleteError}</Alert>
          </div>
        )}
      </header>

      <ReviewNotice />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <div className="min-w-0 space-y-5 lg:col-span-2">
          <Section
            title="Overview"
            action={
              !editing && (
                <Button variant="ghost" className="h-9" onClick={() => { setEditing(true); setSaved(false); }}>
                  <PenLine className="size-4" aria-hidden />
                  Edit details
                </Button>
              )
            }
          >
            {saved && !editing && (
              <div className="mb-3">
                <Alert tone="success">Details saved.</Alert>
              </div>
            )}
            {editing ? (
              <DetailsForm
                application={application}
                onSaved={(next) => {
                  update(next);
                  setEditing(false);
                  setSaved(true);
                }}
                onCancel={() => setEditing(false)}
              />
            ) : (
              <Overview application={application} />
            )}
          </Section>
          <DocumentPanel applicationId={application.id} />
        </div>
        <div className="min-w-0 space-y-5">
          <Section title="Status">
            <StatusChanger application={application} onChanged={update} />
          </Section>
          <Section title="History">
            <StatusTimeline events={application.events} />
          </Section>
          <Section title="ATS checks">
            <AtsList application={application} />
          </Section>
          {application.job_description && (
            <Section title="Job description">
              <details>
                <summary className="cursor-pointer text-sm font-medium text-blue-700">Show the pasted description</summary>
                <p className="mt-3 max-h-96 overflow-y-auto text-sm whitespace-pre-line text-slate-700">{application.job_description}</p>
              </details>
            </Section>
          )}
        </div>
      </div>
    </div>
  );
}
