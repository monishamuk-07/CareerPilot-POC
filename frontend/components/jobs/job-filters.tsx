"use client";

import { RotateCcw, SlidersHorizontal } from "lucide-react";
import { useId, useState, type FormEvent, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/text-field";
import { cn } from "@/lib/cn";
import { EMPLOYMENT_LABELS, WORKPLACE_LABELS, countryName } from "@/lib/job-format";
import { EMPTY_QUERY, activeFilterCount } from "@/lib/job-query";
import type { EmploymentType, JobFilterOptions, JobQuery, WorkplaceType } from "@/types/job";

interface JobFiltersProps {
  query: JobQuery;
  options: JobFilterOptions | null;
  onChange: (next: JobQuery) => void;
}

const selectClass =
  "h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-900 shadow-sm focus:border-blue-500 focus:ring-4 focus:ring-blue-500/15 focus:outline-none";

function Fieldset({ legend, children }: { legend: string; children: ReactNode }) {
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium text-slate-700">{legend}</legend>
      {children}
    </fieldset>
  );
}

function Select({
  label,
  value,
  onChange,
  children,
}: {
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
      <select id={id} className={selectClass} value={value} onChange={(event) => onChange(event.target.value)}>
        {children}
      </select>
    </div>
  );
}

function CheckboxGroup<T extends string>({
  legend,
  values,
  selected,
  labels,
  counts,
  onChange,
}: {
  legend: string;
  values: readonly T[];
  selected: T[];
  labels: Record<string, string>;
  counts?: Map<string, number>;
  onChange: (next: T[]) => void;
}) {
  return (
    <Fieldset legend={legend}>
      <div className="space-y-1.5">
        {values.map((value) => (
          <label key={value} className="flex cursor-pointer items-center gap-2.5 text-sm text-slate-700">
            <input
              type="checkbox"
              className="size-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
              checked={selected.includes(value)}
              onChange={(event) =>
                onChange(event.target.checked ? [...selected, value] : selected.filter((item) => item !== value))
              }
            />
            <span className="flex-1">{labels[value] ?? value}</span>
            {counts && <span className="text-xs text-slate-400">{counts.get(value) ?? 0}</span>}
          </label>
        ))}
      </div>
    </Fieldset>
  );
}

const EMPLOYMENT_VALUES: readonly EmploymentType[] = ["full_time", "part_time", "contract", "temporary", "internship"];
const WORKPLACE_VALUES: readonly WorkplaceType[] = ["remote", "hybrid", "onsite"];

/**
 * Filter panel. Checkboxes and selects apply immediately; the text and number fields
 * apply when the form is submitted, so typing does not send a request per keystroke.
 */
export function JobFilters({ query, options, onChange }: JobFiltersProps) {
  const [draft, setDraft] = useState({
    location: query.location,
    experience_min: query.experience_min,
    experience_max: query.experience_max,
    salary_min: query.salary_min,
  });
  const [expanded, setExpanded] = useState(false);
  const count = activeFilterCount(query);

  // Keep the text fields in step when the URL changes (back button, "Clear filters").
  const [synced, setSynced] = useState(query);
  if (synced !== query) {
    setSynced(query);
    setDraft({
      location: query.location,
      experience_min: query.experience_min,
      experience_max: query.experience_max,
      salary_min: query.salary_min,
    });
  }

  const experienceError =
    draft.experience_min && draft.experience_max && Number(draft.experience_min) > Number(draft.experience_max)
      ? "Minimum must not be above maximum."
      : undefined;

  function apply(next: Partial<JobQuery>) {
    onChange({ ...query, ...next, page: 1 });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (experienceError) return;
    apply(draft);
  }

  const toCounts = (items: { value: string; count: number }[] | undefined) =>
    new Map((items ?? []).map((item) => [item.value, item.count]));

  return (
    <section aria-labelledby="job-filters-heading" className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <h2 id="job-filters-heading" className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <SlidersHorizontal className="size-4" aria-hidden />
          Filters
          {count > 0 && <span className="rounded-full bg-blue-50 px-2 py-0.5 text-xs text-blue-700">{count}</span>}
        </h2>
        <button
          type="button"
          className="text-sm font-medium text-blue-700 lg:hidden"
          aria-expanded={expanded}
          aria-controls="job-filter-fields"
          onClick={() => setExpanded((value) => !value)}
        >
          {expanded ? "Hide" : "Show"}
        </button>
      </div>

      <form
        id="job-filter-fields"
        onSubmit={submit}
        className={cn("mt-4 space-y-5", expanded ? "block" : "hidden lg:block")}
        noValidate
      >
        <TextField
          label="Location contains"
          placeholder="e.g. Berlin"
          value={draft.location}
          maxLength={100}
          onChange={(event) => setDraft({ ...draft, location: event.target.value })}
        />

        <Select label="Country" value={query.country} onChange={(value) => apply({ country: value })}>
          <option value="">Any country</option>
          {(options?.countries ?? []).map((option) => (
            <option key={option.value} value={option.value}>
              {countryName(option.value)} ({option.count})
            </option>
          ))}
          {query.country && !options?.countries.some((option) => option.value === query.country) && (
            <option value={query.country}>{countryName(query.country)}</option>
          )}
        </Select>

        <CheckboxGroup
          legend="Workplace"
          values={WORKPLACE_VALUES}
          selected={query.workplace_type}
          labels={WORKPLACE_LABELS}
          counts={toCounts(options?.workplace_types)}
          onChange={(next) => apply({ workplace_type: next })}
        />

        <CheckboxGroup
          legend="Job type"
          values={EMPLOYMENT_VALUES}
          selected={query.employment_type}
          labels={EMPLOYMENT_LABELS}
          counts={toCounts(options?.employment_types)}
          onChange={(next) => apply({ employment_type: next })}
        />

        <Fieldset legend="Years of experience required">
          <div className="grid grid-cols-2 gap-2">
            <TextField
              label="From"
              type="number"
              inputMode="numeric"
              min={0}
              max={40}
              value={draft.experience_min}
              onChange={(event) => setDraft({ ...draft, experience_min: event.target.value })}
            />
            <TextField
              label="To"
              type="number"
              inputMode="numeric"
              min={0}
              max={40}
              value={draft.experience_max}
              error={experienceError}
              onChange={(event) => setDraft({ ...draft, experience_max: event.target.value })}
            />
          </div>
          <p className="text-xs text-slate-500">Jobs that do not state experience are hidden while this is set.</p>
        </Fieldset>

        <Fieldset legend="Salary">
          <TextField
            label="At least"
            type="number"
            inputMode="numeric"
            min={0}
            value={draft.salary_min}
            onChange={(event) => setDraft({ ...draft, salary_min: event.target.value })}
          />
          <Select
            label="Currency"
            value={query.salary_currency}
            onChange={(value) => apply({ salary_currency: value })}
          >
            <option value="">Any currency</option>
            {(options?.salary_currencies ?? []).map((option) => (
              <option key={option.value} value={option.value}>
                {option.value} ({option.count})
              </option>
            ))}
          </Select>
          <p className="text-xs text-slate-500">Only jobs that state a salary are shown while this is set.</p>
        </Fieldset>

        <Select
          label="Posted within"
          value={query.posted_within_days}
          onChange={(value) => apply({ posted_within_days: value })}
        >
          <option value="">Any time</option>
          <option value="1">24 hours</option>
          <option value="3">3 days</option>
          <option value="7">7 days</option>
          <option value="30">30 days</option>
        </Select>

        {options && options.sources.length > 0 && (
          <CheckboxGroup
            legend="Source"
            values={options.sources.map((option) => option.value)}
            selected={query.source}
            labels={Object.fromEntries(options.sources.map((option) => [option.value, option.label]))}
            counts={toCounts(options.sources)}
            onChange={(next) => apply({ source: next })}
          />
        )}

        <Select
          label="Show"
          value={query.scope}
          onChange={(value) => apply({ scope: value as JobQuery["scope"] })}
        >
          <option value="all">All jobs</option>
          <option value="shared">Jobs from sources</option>
          <option value="mine">Jobs I added</option>
        </Select>

        <div className="flex gap-2 border-t border-slate-100 pt-4">
          <Button type="submit" className="h-10 flex-1">
            Apply
          </Button>
          <Button
            variant="ghost"
            className="h-10"
            onClick={() => onChange({ ...EMPTY_QUERY, q: query.q, sort: query.sort })}
            disabled={count === 0}
          >
            <RotateCcw className="size-4" aria-hidden />
            Clear
          </Button>
        </div>
      </form>
    </section>
  );
}
