"use client";

import { ArrowRight } from "lucide-react";
import { useId, useState, type FormEvent } from "react";

import { ApplicationStatusBadge } from "@/components/applications/application-badges";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { changeStatus } from "@/lib/application-api";
import { MAX_EVENT_NOTE_CHARS, STATUSES, STATUS_TEXT, fromLocalInput } from "@/lib/application-format";
import { formatDateTime } from "@/lib/format";
import type { ApplicationDetail, ApplicationStatus, StatusEvent } from "@/types/application";

const FIELD =
  "w-full rounded-lg border border-slate-200 bg-white px-3 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/15";

/** Status history, most recently recorded first. */
export function StatusTimeline({ events }: { events: StatusEvent[] }) {
  if (events.length === 0) return <p className="text-sm text-slate-500">No status changes recorded yet.</p>;
  return (
    <ol aria-label="Status history" className="relative space-y-4 border-l border-slate-200 pl-5">
      {events.map((event) => (
        <li key={event.id} className="relative">
          <span className="absolute top-1.5 -left-[25px] size-2.5 rounded-full bg-blue-600 ring-4 ring-white" aria-hidden />
          <div className="flex flex-wrap items-center gap-1.5 text-sm">
            {event.from_status ? (
              <>
                <ApplicationStatusBadge status={event.from_status} />
                <ArrowRight className="size-3.5 text-slate-400" aria-label="to" />
              </>
            ) : (
              <span className="text-slate-600">Tracked as</span>
            )}
            <ApplicationStatusBadge status={event.to_status} />
          </div>
          <p className="mt-1 text-xs text-slate-500">
            <time dateTime={event.occurred_at}>{formatDateTime(event.occurred_at)}</time>
          </p>
          {event.note && <p className="mt-1 text-sm whitespace-pre-line text-slate-700">{event.note}</p>}
        </li>
      ))}
    </ol>
  );
}

/** Move the application to another status, with an optional note and the date it happened. */
export function StatusChanger({ application, onChanged }: { application: ApplicationDetail; onChanged: (next: ApplicationDetail) => void }) {
  const id = useId();
  const options = STATUSES.filter((status) => status !== application.status);
  const [status, setStatus] = useState<ApplicationStatus>(options[0]);
  const [note, setNote] = useState("");
  const [when, setWhen] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    if (note.length > MAX_EVENT_NOTE_CHARS) {
      setError(`The note can be at most ${MAX_EVENT_NOTE_CHARS.toLocaleString()} characters.`);
      return;
    }
    const occurredAt = fromLocalInput(when);
    if (when && occurredAt && new Date(occurredAt).getTime() > Date.now() + 5 * 60_000) {
      setError("The date cannot be in the future.");
      return;
    }
    setSaving(true);
    setError(null);
    setDone(null);
    try {
      const next = await changeStatus(application.id, {
        status,
        ...(note.trim() ? { note: note.trim() } : {}),
        ...(occurredAt ? { occurred_at: occurredAt } : {}),
      });
      setNote("");
      setWhen("");
      setDone(`Status changed to ${STATUS_TEXT[status]}.`);
      setStatus(STATUSES.find((value) => value !== next.status) ?? status);
      onChanged(next);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The status could not be changed.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3" aria-label="Change status">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label htmlFor={`${id}-status`} className="block text-sm font-medium text-slate-700">
            New status
          </label>
          <select id={`${id}-status`} className={`${FIELD} h-10`} value={status} onChange={(e) => setStatus(e.target.value as ApplicationStatus)}>
            {options.map((value) => (
              <option key={value} value={value}>
                {STATUS_TEXT[value]}
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-1.5">
          <label htmlFor={`${id}-when`} className="block text-sm font-medium text-slate-700">
            When (optional)
          </label>
          <input id={`${id}-when`} type="datetime-local" className={`${FIELD} h-10`} value={when} onChange={(e) => setWhen(e.target.value)} />
        </div>
      </div>
      <div className="space-y-1.5">
        <label htmlFor={`${id}-note`} className="block text-sm font-medium text-slate-700">
          Note (optional)
        </label>
        <textarea
          id={`${id}-note`}
          rows={2}
          className={`${FIELD} py-2`}
          value={note}
          maxLength={MAX_EVENT_NOTE_CHARS}
          onChange={(e) => setNote(e.target.value)}
        />
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {done && <Alert tone="success">{done}</Alert>}
      <Button type="submit" variant="secondary" className="h-10" loading={saving}>
        Update status
      </Button>
    </form>
  );
}
