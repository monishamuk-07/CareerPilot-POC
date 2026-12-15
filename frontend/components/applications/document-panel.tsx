"use client";

import { Check, Copy, Download, PenLine, RotateCcw, RotateCw, Sparkles, Trash2 } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { ReviewNotice } from "@/components/applications/application-badges";
import { DraftEvidence } from "@/components/applications/draft-content";
import { Alert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import {
  deleteDocument,
  documentExportUrl,
  editDocument,
  getDocument,
  listDocuments,
  requestDocument,
  retryDocument,
} from "@/lib/application-api";
import {
  DOCUMENT_ERROR_HINTS,
  DOCUMENT_STATUS_TEXT,
  KINDS,
  KIND_TEXT,
  LENGTH_TEXT,
  LINKEDIN_MAX_CHARS,
  MAX_EDITED_CHARS,
  MAX_FOCUS_SKILLS,
  RECIPIENT_TEXT,
  TONE_TEXT,
  isDocumentActive,
  joinStale,
  parseSkills,
  rejectionText,
} from "@/lib/application-format";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import type {
  DocumentDetail,
  DocumentKind,
  DocumentSummary,
  DraftLength,
  ExportFormat,
  GenerationOptions,
  RecipientRole,
  Tone,
} from "@/types/application";

export const DOCUMENT_POLL_MS = 2500;

const FIELD =
  "h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/15";

function message(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

// --------------------------------------------------------------------------- generation options
function GenerateForm({
  applicationId,
  kind,
  hasVersions,
  onRequested,
}: {
  applicationId: string;
  kind: DocumentKind;
  hasVersions: boolean;
  onRequested: (document: DocumentDetail, created: boolean) => void;
}) {
  const id = useId();
  const [tone, setTone] = useState<Tone>("professional");
  const [length, setLength] = useState<DraftLength>("medium");
  const [skills, setSkills] = useState("");
  const [role, setRole] = useState<RecipientRole | "">("");
  const [recipient, setRecipient] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);
  const isMessage = kind !== "interview_prep";
  const hasLength = kind === "cover_letter" || kind === "outreach_email";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    const focus = parseSkills(skills);
    if (focus.length > MAX_FOCUS_SKILLS) {
      setError(`Choose at most ${MAX_FOCUS_SKILLS} skills to emphasise.`);
      return;
    }
    const options: Partial<GenerationOptions> = { focus_skills: focus };
    if (isMessage) {
      options.tone = tone;
      if (hasLength) options.length = length;
      if (role) options.recipient_role = role;
      if (recipient.trim()) options.recipient_name = recipient.trim();
    }
    inFlight.current = true;
    setSubmitting(true);
    setError(null);
    try {
      const accepted = await requestDocument(applicationId, { kind, options });
      onRequested(accepted.document, accepted.created);
    } catch (err) {
      setError(message(err, "The draft could not be requested."));
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/60 p-4" aria-label={`Options for the ${KIND_TEXT[kind].title.toLowerCase()}`}>
      <div className="grid gap-3 sm:grid-cols-2">
        {isMessage && (
          <div className="space-y-1.5">
            <label htmlFor={`${id}-tone`} className="block text-sm font-medium text-slate-700">
              Tone
            </label>
            <select id={`${id}-tone`} className={FIELD} value={tone} onChange={(e) => setTone(e.target.value as Tone)}>
              {(Object.keys(TONE_TEXT) as Tone[]).map((value) => (
                <option key={value} value={value}>
                  {TONE_TEXT[value]}
                </option>
              ))}
            </select>
          </div>
        )}
        {hasLength && (
          <div className="space-y-1.5">
            <label htmlFor={`${id}-length`} className="block text-sm font-medium text-slate-700">
              Length
            </label>
            <select id={`${id}-length`} className={FIELD} value={length} onChange={(e) => setLength(e.target.value as DraftLength)}>
              {(Object.keys(LENGTH_TEXT) as DraftLength[]).map((value) => (
                <option key={value} value={value}>
                  {LENGTH_TEXT[value]}
                </option>
              ))}
            </select>
          </div>
        )}
        {isMessage && (
          <div className="space-y-1.5">
            <label htmlFor={`${id}-role`} className="block text-sm font-medium text-slate-700">
              Writing to (optional)
            </label>
            <select id={`${id}-role`} className={FIELD} value={role} onChange={(e) => setRole(e.target.value as RecipientRole | "")}>
              <option value="">Not specified</option>
              {(Object.keys(RECIPIENT_TEXT) as RecipientRole[]).map((value) => (
                <option key={value} value={value}>
                  {RECIPIENT_TEXT[value]}
                </option>
              ))}
            </select>
          </div>
        )}
        {isMessage && (
          <div className="space-y-1.5">
            <label htmlFor={`${id}-recipient`} className="block text-sm font-medium text-slate-700">
              Recipient&apos;s name (optional)
            </label>
            <input id={`${id}-recipient`} className={FIELD} value={recipient} maxLength={100} onChange={(e) => setRecipient(e.target.value)} aria-describedby={`${id}-recipient-hint`} />
            <p id={`${id}-recipient-hint`} className="text-xs text-slate-500">
              Used only in the greeting. Never sent to the AI.
            </p>
          </div>
        )}
        <div className="space-y-1.5 sm:col-span-2">
          <label htmlFor={`${id}-skills`} className="block text-sm font-medium text-slate-700">
            Skills to emphasise (optional)
          </label>
          <input
            id={`${id}-skills`}
            className={FIELD}
            value={skills}
            maxLength={300}
            placeholder="For example: Python, Kubernetes"
            onChange={(e) => setSkills(e.target.value)}
            aria-describedby={`${id}-skills-hint`}
          />
          <p id={`${id}-skills-hint`} className="text-xs text-slate-500">
            Up to {MAX_FOCUS_SKILLS}, separated by commas. Only skills your career profile shows can be emphasised.
          </p>
        </div>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      <Button type="submit" className="h-10" loading={submitting}>
        {!submitting && <Sparkles className="size-4" aria-hidden />}
        {hasVersions ? "Write a new version" : `Write ${KIND_TEXT[kind].title.toLowerCase()}`}
      </Button>
    </form>
  );
}

// --------------------------------------------------------------------------- one draft
function Warnings({ document }: { document: DocumentDetail }) {
  const validation = document.validation;
  const rejected = validation?.rejected ?? 0;
  const reasons = Object.keys(validation?.reasons ?? {});
  return (
    <div className="space-y-2">
      {document.is_stale && (
        <Alert tone="warning">
          Out of date: {joinStale(document.stale_reasons)} after this draft was written. Write a new version to use the
          latest information.
        </Alert>
      )}
      {document.needs_input && (
        <Alert tone="warning">
          Highlighted placeholders such as [number] need your own details before you use this draft.
        </Alert>
      )}
      {rejected > 0 && (
        <Alert tone="info">
          {rejected} statement{rejected === 1 ? " was" : "s were"} removed because your profile does not support{" "}
          {rejected === 1 ? "it" : "them"}
          {reasons.length > 0 && ` (${reasons.map(rejectionText).join("; ")})`}. Nothing unsupported is shown as a fact.
        </Alert>
      )}
      {validation?.ai_unavailable && (
        <Alert tone="info">
          Written with rule-based questions because AI drafting was unavailable. Answer points are quoted from your profile.
        </Alert>
      )}
      {document.review_required && (
        <Alert tone="warning">Your career profile was flagged for review when this was written. Check the facts it cites.</Alert>
      )}
    </div>
  );
}

function DraftActions({ applicationId, document }: { applicationId: string; document: DocumentDetail }) {
  const [copied, setCopied] = useState<"idle" | "copied" | "failed">("idle");

  async function copy() {
    try {
      await navigator.clipboard.writeText(document.text ?? "");
      setCopied("copied");
    } catch {
      setCopied("failed");
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="secondary" className="h-9" onClick={copy}>
        {copied === "copied" ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
        {copied === "copied" ? "Copied" : "Copy text"}
      </Button>
      {(["txt", "docx", "pdf"] as ExportFormat[]).map((format) => (
        <a key={format} href={documentExportUrl(applicationId, document.id, format)} download className={buttonClasses("ghost", "h-9")}>
          <Download className="size-4" aria-hidden />
          {format.toUpperCase()}
        </a>
      ))}
      <span role="status" className="sr-only">
        {copied === "copied" ? "Draft copied to the clipboard" : ""}
      </span>
      {copied === "failed" && (
        <span role="alert" className="text-xs font-medium text-red-600">
          Copying failed: select the text and copy it yourself.
        </span>
      )}
    </div>
  );
}

function DraftEditor({
  applicationId,
  document,
  onSaved,
}: {
  applicationId: string;
  document: DocumentDetail;
  onSaved: (next: DocumentDetail) => void;
}) {
  const id = useId();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(document.text ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(value: string | null) {
    if (value !== null && value.length > MAX_EDITED_CHARS) {
      setError(`Your text can be at most ${MAX_EDITED_CHARS.toLocaleString()} characters.`);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const next = await editDocument(applicationId, document.id, value);
      onSaved(next);
      setText(next.text ?? "");
      setEditing(false);
    } catch (err) {
      setError(message(err, "Your changes could not be saved."));
    } finally {
      setSaving(false);
    }
  }

  const overLimit = document.kind === "outreach_linkedin" && (editing ? text : document.text ?? "").length > LINKEDIN_MAX_CHARS;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold text-slate-900">
          {document.is_edited ? "Your edited text" : "Draft text"}
          {document.is_edited && document.edited_at && (
            <span className="ml-2 text-xs font-normal text-slate-500">saved {formatDateTime(document.edited_at)}</span>
          )}
        </h4>
        {!editing && (
          <div className="flex gap-2">
            <Button variant="ghost" className="h-9" onClick={() => { setText(document.text ?? ""); setEditing(true); }}>
              <PenLine className="size-4" aria-hidden />
              Edit
            </Button>
            {document.is_edited && (
              <Button variant="ghost" className="h-9" loading={saving} onClick={() => save(null)}>
                {!saving && <RotateCcw className="size-4" aria-hidden />}
                Reset to generated
              </Button>
            )}
          </div>
        )}
      </div>
      {editing ? (
        <div className="space-y-2">
          <label htmlFor={`${id}-text`} className="sr-only">
            Edit draft text
          </label>
          <textarea
            id={`${id}-text`}
            rows={14}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="w-full rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 font-[inherit] text-sm leading-relaxed shadow-sm focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/15"
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button className="h-9" loading={saving} onClick={() => save(text)}>
              Save my version
            </Button>
            <Button variant="ghost" className="h-9" disabled={saving} onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <span className="text-xs text-slate-500 tabular-nums">{text.length.toLocaleString()} characters</span>
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-slate-200 bg-white p-4 text-sm leading-relaxed whitespace-pre-wrap text-slate-800" data-testid="draft-text">
          {document.text}
        </div>
      )}
      {overLimit && (
        <Alert tone="warning">LinkedIn connection notes are limited to {LINKEDIN_MAX_CHARS} characters; shorten it before sending.</Alert>
      )}
      {error && <Alert tone="error">{error}</Alert>}
    </div>
  );
}

function DraftView({
  applicationId,
  summary,
  onChanged,
  onDeleted,
}: {
  applicationId: string;
  summary: DocumentSummary;
  onChanged: () => void;
  onDeleted: () => void;
}) {
  const [document, setDocument] = useState<DocumentDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [action, setAction] = useState<"retry" | "delete" | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const previousStatus = useRef<string | null>(null);

  const load = useCallback(async () => {
    try {
      const next = await getDocument(applicationId, summary.id);
      setDocument(next);
      setError(null);
      return next;
    } catch (err) {
      setError(message(err, "The draft could not be loaded."));
      return null;
    }
  }, [applicationId, summary.id]);

  useEffect(() => {
    let cancelled = false;
    getDocument(applicationId, summary.id)
      .then((next) => {
        if (!cancelled) {
          setDocument(next);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(message(err, "The draft could not be loaded."));
      });
    return () => {
      cancelled = true;
    };
  }, [applicationId, summary.id]);

  const polling = document !== null && isDocumentActive(document.status) && !document.is_stalled;
  useEffect(() => {
    if (!polling) return;
    const timer = window.setInterval(() => {
      void load();
    }, DOCUMENT_POLL_MS);
    return () => window.clearInterval(timer);
  }, [polling, load]);

  // Tell the version list when a draft finishes, so its status there updates too.
  useEffect(() => {
    if (!document) return;
    if (previousStatus.current && previousStatus.current !== document.status) onChanged();
    previousStatus.current = document.status;
  }, [document, onChanged]);

  async function retry() {
    setAction("retry");
    try {
      const accepted = await retryDocument(applicationId, summary.id);
      setDocument(accepted.document);
      onChanged();
    } catch (err) {
      setError(message(err, "The draft could not be retried."));
    } finally {
      setAction(null);
    }
  }

  async function remove() {
    setAction("delete");
    try {
      await deleteDocument(applicationId, summary.id);
      onDeleted();
    } catch (err) {
      setError(message(err, "The draft could not be deleted."));
      setAction(null);
      setConfirmDelete(false);
    }
  }

  if (!document) {
    return error ? (
      <Alert tone="error">{error}</Alert>
    ) : (
      <div className="flex justify-center py-6">
        <Spinner className="size-5 text-blue-600" label="Loading draft" />
      </div>
    );
  }

  const active = isDocumentActive(document.status);
  return (
    <article aria-label={`${KIND_TEXT[document.kind].title}, version ${document.version}`} className="min-w-0 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="font-semibold text-slate-900">Version {document.version}</span>
          <span
            className={cn(
              "rounded-md px-2 py-0.5 text-xs font-semibold ring-1",
              document.status === "succeeded" && "bg-emerald-50 text-emerald-800 ring-emerald-200",
              document.status === "failed" && "bg-red-50 text-red-800 ring-red-200",
              active && "bg-blue-50 text-blue-800 ring-blue-200",
            )}
          >
            {document.is_stalled ? "Stalled" : DOCUMENT_STATUS_TEXT[document.status]}
          </span>
          {document.method === "rules" && <span className="text-xs text-slate-500">Rule-based</span>}
          {document.method === "ai" && <span className="text-xs text-slate-500">Written by AI, checked against your profile</span>}
          {document.is_edited && <span className="text-xs font-medium text-violet-700">Edited by you</span>}
        </div>
        <div className="flex gap-2">
          {confirmDelete ? (
            <>
              <Button variant="secondary" className="h-9" loading={action === "delete"} onClick={remove}>
                Confirm delete
              </Button>
              <Button variant="ghost" className="h-9" disabled={action === "delete"} onClick={() => setConfirmDelete(false)}>
                Cancel
              </Button>
            </>
          ) : (
            <Button
              variant="ghost"
              className="h-9"
              disabled={active && !document.is_stalled}
              aria-label={`Delete version ${document.version}`}
              onClick={() => setConfirmDelete(true)}
            >
              <Trash2 className="size-4" aria-hidden />
            </Button>
          )}
        </div>
      </div>

      {active && !document.is_stalled && (
        <div role="status" className="flex items-center gap-2 rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-3 text-sm text-blue-900">
          <Spinner className="size-4" />
          {document.status === "queued" ? "Waiting to start…" : "Writing your draft and checking every statement against your profile…"}
        </div>
      )}
      {document.is_stalled && (
        <Alert tone="warning">
          This draft has been waiting much longer than expected.
          <Button variant="secondary" className="mt-2 h-9" loading={action === "retry"} onClick={retry}>
            {action !== "retry" && <RotateCw className="size-4" aria-hidden />}
            Try again
          </Button>
        </Alert>
      )}
      {document.status === "failed" && (
        <Alert tone="error">
          <p>{document.error_message ?? "The draft could not be written."}</p>
          {document.error_code && DOCUMENT_ERROR_HINTS[document.error_code] && (
            <p className="mt-1">{DOCUMENT_ERROR_HINTS[document.error_code]}</p>
          )}
          {document.can_retry && (
            <Button variant="secondary" className="mt-2 h-9" loading={action === "retry"} onClick={retry}>
              {action !== "retry" && <RotateCw className="size-4" aria-hidden />}
              Try again
            </Button>
          )}
        </Alert>
      )}
      {error && <Alert tone="error">{error}</Alert>}

      {document.status === "succeeded" && document.text !== null && (
        <>
          <ReviewNotice />
          <Warnings document={document} />
          <DraftEditor key={document.id} applicationId={applicationId} document={document} onSaved={(next) => { setDocument(next); onChanged(); }} />
          <DraftActions applicationId={applicationId} document={document} />
          <details className="rounded-xl border border-slate-200 p-4" open>
            <summary className="cursor-pointer text-sm font-semibold text-slate-900">How this draft is supported</summary>
            <p className="mt-1 text-xs text-slate-500">
              Each statement about you cites the fact from your career profile it rests on.
              {document.source_resume && ` Your profile is based on ${document.source_resume}.`}
            </p>
            <div className="mt-4">
              <DraftEvidence document={document} />
            </div>
          </details>
        </>
      )}
    </article>
  );
}

// --------------------------------------------------------------------------- one kind
type Versions = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; items: DocumentSummary[] };

function KindPanel({ applicationId, kind }: { applicationId: string; kind: DocumentKind }) {
  const [versions, setVersions] = useState<Versions>({ status: "loading" });
  const [selected, setSelected] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloads, setReloads] = useState(0);

  useEffect(() => {
    let cancelled = false;
    listDocuments(applicationId, kind)
      .then((data) => {
        if (cancelled) return;
        setVersions({ status: "ready", items: data.items });
        setSelected((current) => (current && data.items.some((item) => item.id === current) ? current : data.items[0]?.id ?? null));
      })
      .catch((err: unknown) => {
        if (!cancelled) setVersions({ status: "error", message: message(err, "Your drafts could not be loaded.") });
      });
    return () => {
      cancelled = true;
    };
  }, [applicationId, kind, reloads]);

  const refresh = useCallback(() => setReloads((count) => count + 1), []);

  function requested(document: DocumentDetail, created: boolean) {
    setNotice(created ? null : "A draft of this kind is already being written, so it is shown instead of starting another.");
    setSelected(document.id);
    refresh();
  }

  const items = versions.status === "ready" ? versions.items : [];
  const current = items.find((item) => item.id === selected) ?? null;

  return (
    <div className="space-y-5">
      <p className="text-sm text-slate-600">{KIND_TEXT[kind].description}</p>
      <GenerateForm applicationId={applicationId} kind={kind} hasVersions={items.length > 0} onRequested={requested} />
      {notice && <Alert tone="info">{notice}</Alert>}
      {versions.status === "loading" && <Spinner className="size-5 text-blue-600" label="Loading drafts" />}
      {versions.status === "error" && <Alert tone="error">{versions.message}</Alert>}
      {versions.status === "ready" && items.length === 0 && (
        <p className="text-sm text-slate-500">No drafts yet. Choose your options and write the first one.</p>
      )}
      {items.length > 0 && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[12rem_1fr]">
          <nav aria-label="Versions" className="min-w-0">
            <h4 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Versions</h4>
            <ul className="mt-2 flex gap-1.5 overflow-x-auto lg:flex-col">
              {items.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    aria-current={item.id === selected ? "true" : undefined}
                    onClick={() => setSelected(item.id)}
                    className={cn(
                      "w-full rounded-lg px-3 py-2 text-left text-sm whitespace-nowrap ring-1 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-blue-500/25",
                      item.id === selected ? "bg-blue-50 text-blue-800 ring-blue-200" : "bg-white text-slate-700 ring-slate-200 hover:bg-slate-50",
                    )}
                  >
                    <span className="font-semibold">v{item.version}</span>{" "}
                    <span className="text-xs">
                      {item.is_stalled ? "Stalled" : DOCUMENT_STATUS_TEXT[item.status]}
                      {item.is_stale && " · out of date"}
                      {item.is_edited && " · edited"}
                    </span>
                    <span className="block text-xs text-slate-500">{formatDateTime(item.created_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          {current && (
            <DraftView
              key={current.id}
              applicationId={applicationId}
              summary={current}
              onChanged={refresh}
              onDeleted={() => {
                setSelected(null);
                refresh();
              }}
            />
          )}
        </div>
      )}
    </div>
  );
}

/** Tabs for the four kinds of draft. Arrow keys move between tabs. */
export function DocumentPanel({ applicationId }: { applicationId: string }) {
  const id = useId();
  const [kind, setKind] = useState<DocumentKind>("cover_letter");
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const index = KINDS.indexOf(kind);
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % KINDS.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + KINDS.length) % KINDS.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = KINDS.length - 1;
    else return;
    event.preventDefault();
    setKind(KINDS[next]);
    tabs.current[next]?.focus();
  }

  return (
    <section aria-labelledby={`${id}-title`} className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm sm:p-6">
      <h2 id={`${id}-title`} className="text-base font-semibold text-slate-900">
        Drafts
      </h2>
      <p className="mt-1 text-sm text-slate-500">
        Written only from the verified facts in your career profile. Your name, contact details, the recipient&apos;s name
        and your notes are never sent to the AI.
      </p>
      <div role="tablist" aria-label="Draft type" onKeyDown={onKeyDown} className="mt-4 flex gap-1 overflow-x-auto overflow-y-hidden border-b border-slate-200">
        {KINDS.map((value, index) => (
          <button
            key={value}
            ref={(element) => {
              tabs.current[index] = element;
            }}
            type="button"
            role="tab"
            id={`${id}-tab-${value}`}
            aria-selected={kind === value}
            aria-controls={`${id}-panel`}
            tabIndex={kind === value ? 0 : -1}
            onClick={() => setKind(value)}
            className={cn(
              "-mb-px border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-blue-500/25",
              kind === value ? "border-blue-600 text-blue-700" : "border-transparent text-slate-600 hover:text-slate-900",
            )}
          >
            {KIND_TEXT[value].tab}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-tab-${kind}`} className="pt-5">
        <KindPanel key={kind} applicationId={applicationId} kind={kind} />
      </div>
    </section>
  );
}
