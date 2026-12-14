"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent, type ReactNode } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { TextArea } from "@/components/ui/text-area";
import { TextField } from "@/components/ui/text-field";
import { ApiError } from "@/lib/api-client";
import { createManualJob } from "@/lib/job-api";
import { EMPLOYMENT_LABELS, WORKPLACE_LABELS } from "@/lib/job-format";
import type { EmploymentType, ManualJobInput, SalaryInterval, WorkplaceType } from "@/types/job";

const MAX_DESCRIPTION = 30_000;

interface FormState {
  title: string;
  company_name: string;
  description: string;
  location: string;
  country: string;
  employment_type: EmploymentType | "";
  workplace_type: WorkplaceType | "";
  application_url: string;
  salary_min: string;
  salary_max: string;
  salary_currency: string;
  salary_interval: SalaryInterval | "";
}

const EMPTY: FormState = {
  title: "",
  company_name: "",
  description: "",
  location: "",
  country: "",
  employment_type: "",
  workplace_type: "",
  application_url: "",
  salary_min: "",
  salary_max: "",
  salary_currency: "",
  salary_interval: "",
};

const selectClass =
  "h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-900 shadow-sm focus:border-blue-500 focus:ring-4 focus:ring-blue-500/15 focus:outline-none";

function SelectField({ label, value, onChange, children }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-slate-700">
        {label}
      </label>
      <select id={id} value={value} onChange={(event) => onChange(event.target.value)} className={selectClass}>
        {children}
      </select>
    </div>
  );
}

function validate(form: FormState): Record<string, string> {
  const errors: Record<string, string> = {};
  if (form.title.trim().length < 2) errors.title = "Enter the job title.";
  if (!form.company_name.trim()) errors.company_name = "Enter the company name.";
  if (form.description.trim().length < 30) errors.description = "Paste the job description (at least 30 characters).";
  if (form.description.length > MAX_DESCRIPTION) errors.description = "The description is too long.";
  if (form.country && !/^[A-Za-z]{2}$/.test(form.country)) errors.country = "Use a two-letter code, e.g. DE.";
  if (form.application_url) {
    try {
      const url = new URL(form.application_url);
      if (url.protocol !== "https:" && url.protocol !== "http:") errors.application_url = "Use an http or https link.";
    } catch {
      errors.application_url = "Enter a full link, starting with https://";
    }
  }
  const low = form.salary_min ? Number(form.salary_min) : null;
  const high = form.salary_max ? Number(form.salary_max) : null;
  if (low !== null && high !== null && low > high) errors.salary_max = "Maximum must not be below minimum.";
  if ((low !== null || high !== null) && !/^[A-Za-z]{3}$/.test(form.salary_currency)) {
    errors.salary_currency = "Enter a currency code, e.g. EUR.";
  }
  return errors;
}

function toInput(form: FormState): ManualJobInput {
  const optional = (value: string) => value.trim() || null;
  return {
    title: form.title.trim(),
    company_name: form.company_name.trim(),
    description: form.description,
    location: optional(form.location),
    country: optional(form.country)?.toUpperCase() ?? null,
    employment_type: form.employment_type || null,
    workplace_type: form.workplace_type || null,
    application_url: optional(form.application_url),
    salary_min: form.salary_min ? Number(form.salary_min) : null,
    salary_max: form.salary_max ? Number(form.salary_max) : null,
    salary_currency: optional(form.salary_currency)?.toUpperCase() ?? null,
    salary_interval: form.salary_interval || null,
  };
}

export function ManualJobForm() {
  const router = useRouter();
  const [form, setForm] = useState<FormState>(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  function set<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = validate(form);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length > 0) return;
    setSaving(true);
    try {
      const job = await createManualJob(toInput(form));
      router.push(`/jobs/${job.id}`);
    } catch (error) {
      if (error instanceof ApiError) {
        setErrors(error.fieldErrors);
        setFormError(error.message);
      } else {
        setFormError("The job could not be saved. Please try again.");
      }
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-6 rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
      {formError && <Alert tone="error">{formError}</Alert>}

      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Job title" required maxLength={300} value={form.title} error={errors.title}
          onChange={(event) => set("title", event.target.value)} />
        <TextField label="Company" required maxLength={200} value={form.company_name} error={errors.company_name}
          onChange={(event) => set("company_name", event.target.value)} />
      </div>

      <TextArea
        label="Job description"
        required
        rows={12}
        value={form.description}
        maxLength={MAX_DESCRIPTION}
        error={errors.description}
        hint={`Paste the full text. Headings such as "Responsibilities" and "Requirements" help CareerPilot find skills and experience. ${form.description.length.toLocaleString()} / ${MAX_DESCRIPTION.toLocaleString()} characters.`}
        onChange={(event) => set("description", event.target.value)}
      />

      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Location (optional)" maxLength={300} value={form.location} error={errors.location}
          placeholder="e.g. Berlin, Germany" onChange={(event) => set("location", event.target.value)} />
        <TextField label="Country code (optional)" maxLength={2} value={form.country} error={errors.country}
          placeholder="DE" onChange={(event) => set("country", event.target.value)} />
        <SelectField label="Job type (optional)" value={form.employment_type}
          onChange={(value) => set("employment_type", value as FormState["employment_type"])}>
          <option value="">Detect from the description</option>
          {(["full_time", "part_time", "contract", "temporary", "internship"] as const).map((value) => (
            <option key={value} value={value}>{EMPLOYMENT_LABELS[value]}</option>
          ))}
        </SelectField>
        <SelectField label="Workplace (optional)" value={form.workplace_type}
          onChange={(value) => set("workplace_type", value as FormState["workplace_type"])}>
          <option value="">Detect from the description</option>
          {(["remote", "hybrid", "onsite"] as const).map((value) => (
            <option key={value} value={value}>{WORKPLACE_LABELS[value]}</option>
          ))}
        </SelectField>
      </div>

      <TextField
        label="Application link (optional)"
        type="url"
        maxLength={2000}
        value={form.application_url}
        error={errors.application_url}
        placeholder="https://"
        hint="CareerPilot stores this link but never opens it on the server; it is shown as not verified."
        onChange={(event) => set("application_url", event.target.value)}
      />

      <fieldset className="space-y-3">
        <legend className="text-sm font-medium text-slate-700">Salary (optional)</legend>
        <div className="grid gap-4 sm:grid-cols-4">
          <TextField label="Minimum" type="number" min={0} inputMode="numeric" value={form.salary_min}
            error={errors.salary_min} onChange={(event) => set("salary_min", event.target.value)} />
          <TextField label="Maximum" type="number" min={0} inputMode="numeric" value={form.salary_max}
            error={errors.salary_max} onChange={(event) => set("salary_max", event.target.value)} />
          <TextField label="Currency" maxLength={3} placeholder="EUR" value={form.salary_currency}
            error={errors.salary_currency} onChange={(event) => set("salary_currency", event.target.value)} />
          <SelectField label="Per" value={form.salary_interval}
            onChange={(value) => set("salary_interval", value as FormState["salary_interval"])}>
            <option value="">Not stated</option>
            <option value="year">Year</option>
            <option value="month">Month</option>
            <option value="hour">Hour</option>
          </SelectField>
        </div>
      </fieldset>

      <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
        <Button variant="ghost" onClick={() => router.push("/jobs")} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" loading={saving}>
          {saving ? "Saving…" : "Save job"}
        </Button>
      </div>
    </form>
  );
}
