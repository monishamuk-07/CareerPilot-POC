"use client";

import { Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";

import { canUseAi, useSectionState, type SaveProfile } from "@/components/candidate-profile/basic-sections";
import {
  blankToNull,
  csvToList,
  linesToList,
  listToCsv,
  listToLines,
  yearOrNull,
} from "@/components/candidate-profile/form-utils";
import { FormActions, SectionCard } from "@/components/candidate-profile/section-card";
import { MissingValue } from "@/components/candidate-profile/source-badge";
import { Button } from "@/components/ui/button";
import { TextArea } from "@/components/ui/text-area";
import { TextField } from "@/components/ui/text-field";
import { formatDateRange, formatPartialDate } from "@/lib/format";
import type {
  CandidateProfile,
  Certification,
  Education,
  ListSection,
  ProfileField,
  Project,
  WorkExperience,
} from "@/types/profile";

// ------------------------------------------------------------------ generic list editor
type FieldKind = "text" | "textarea" | "lines" | "csv" | "year" | "checkbox";

interface FieldDef {
  key: string;
  label: string;
  kind: FieldKind;
  hint?: string;
  placeholder?: string;
  wide?: boolean;
}

type Draft = Record<string, string | boolean>;

function toDraft(item: Record<string, unknown>, defs: FieldDef[]): Draft {
  const draft: Draft = {};
  for (const def of defs) {
    const value = item[def.key];
    if (def.kind === "checkbox") draft[def.key] = Boolean(value);
    else if (def.kind === "lines") draft[def.key] = listToLines((value as string[]) ?? []);
    else if (def.kind === "csv") draft[def.key] = listToCsv((value as string[]) ?? []);
    else draft[def.key] = value === null || value === undefined ? "" : String(value);
  }
  return draft;
}

function fromDraft(draft: Draft, defs: FieldDef[]): Record<string, unknown> {
  const item: Record<string, unknown> = {};
  for (const def of defs) {
    const value = draft[def.key];
    if (def.kind === "checkbox") item[def.key] = Boolean(value);
    else if (def.kind === "lines") item[def.key] = linesToList(String(value));
    else if (def.kind === "csv") item[def.key] = csvToList(String(value));
    else if (def.kind === "year") item[def.key] = yearOrNull(String(value));
    else item[def.key] = blankToNull(String(value));
  }
  return item;
}

function isBlank(item: Record<string, unknown>): boolean {
  return Object.values(item).every((v) => v === null || v === false || (Array.isArray(v) && v.length === 0));
}

interface ListSectionProps<T> {
  title: string;
  description?: string;
  path: Exclude<ListSection, "achievements">;
  field: ProfileField<T[]>;
  defs: FieldDef[];
  itemName: string;
  emptyText: string;
  renderItem: (item: T) => ReactNode;
  save: SaveProfile;
}

function EditableList<T extends object>({
  title,
  description,
  path,
  field,
  defs,
  itemName,
  emptyText,
  renderItem,
  save,
}: ListSectionProps<T>) {
  const state = useSectionState();
  const [drafts, setDrafts] = useState<Draft[]>([]);

  function startEditing() {
    setDrafts(field.value.map((item) => toDraft(item as Record<string, unknown>, defs)));
    state.setError(null);
    state.setEditing(true);
  }

  function update(index: number, key: string, value: string | boolean) {
    setDrafts((current) => current.map((draft, i) => (i === index ? { ...draft, [key]: value } : draft)));
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const items = drafts.map((draft) => fromDraft(draft, defs)).filter((item) => !isBlank(item));
    void state.submit(() => save({ [path]: items }));
  }

  return (
    <SectionCard
      title={title}
      description={description}
      source={field.source}
      editing={state.editing}
      onEdit={startEditing}
      onUseAiVersion={canUseAi(field) ? () => void state.submit(() => save({ reset: [path] })) : undefined}
      resetting={state.saving}
    >
      {state.editing ? (
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {drafts.map((draft, index) => (
            <fieldset key={index} className="space-y-4 rounded-xl border border-slate-200 p-4">
              <div className="flex items-center justify-between">
                <legend className="text-sm font-semibold text-slate-700">
                  {itemName} {index + 1}
                </legend>
                <Button
                  variant="ghost"
                  className="h-8 px-2 hover:text-red-700"
                  onClick={() => setDrafts((current) => current.filter((_, i) => i !== index))}
                  aria-label={`Remove ${itemName.toLowerCase()} ${index + 1}`}
                >
                  <Trash2 className="size-4" aria-hidden />
                </Button>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                {defs.map((def) => {
                  const value = draft[def.key];
                  const className = def.wide ? "sm:col-span-2" : undefined;
                  if (def.kind === "checkbox") {
                    return (
                      <label key={def.key} className="flex items-center gap-2 text-sm text-slate-700 sm:col-span-2">
                        <input
                          type="checkbox"
                          checked={Boolean(value)}
                          onChange={(event) => update(index, def.key, event.target.checked)}
                          className="size-4 rounded border-slate-300"
                        />
                        {def.label}
                      </label>
                    );
                  }
                  if (def.kind === "textarea" || def.kind === "lines" || def.kind === "csv") {
                    return (
                      <div key={def.key} className={className}>
                        <TextArea
                          label={def.label}
                          rows={def.kind === "csv" ? 2 : 3}
                          value={String(value)}
                          hint={def.hint ?? (def.kind === "lines" ? "One per line." : def.kind === "csv" ? "Separate with commas." : undefined)}
                          onChange={(event) => update(index, def.key, event.target.value)}
                        />
                      </div>
                    );
                  }
                  return (
                    <div key={def.key} className={className}>
                      <TextField
                        label={def.label}
                        value={String(value)}
                        placeholder={def.placeholder}
                        hint={def.hint}
                        inputMode={def.kind === "year" ? "numeric" : undefined}
                        onChange={(event) => update(index, def.key, event.target.value)}
                      />
                    </div>
                  );
                })}
              </div>
            </fieldset>
          ))}
          <Button variant="secondary" onClick={() => setDrafts((current) => [...current, toDraft({}, defs)])}>
            <Plus className="size-4" aria-hidden />
            Add {itemName.toLowerCase()}
          </Button>
          <FormActions saving={state.saving} error={state.error} onCancel={() => state.setEditing(false)} />
        </form>
      ) : field.value.length ? (
        <ul className="space-y-5">
          {field.value.map((item, index) => (
            <li key={index} className="border-l-2 border-slate-200 pl-4">
              {renderItem(item)}
            </li>
          ))}
        </ul>
      ) : (
        <MissingValue>{field.source === "user" ? "None" : emptyText}</MissingValue>
      )}
      {!state.editing && state.error && <p className="mt-3 text-sm text-red-700">{state.error}</p>}
    </SectionCard>
  );
}

function Bullets({ label, items }: { label?: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div className="mt-2">
      {label && <p className="text-xs font-medium text-slate-500">{label}</p>}
      <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-slate-700">
        {items.map((item, index) => (
          <li key={index}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function Tags({ items }: { items: string[] }) {
  if (!items.length) return null;
  return (
    <ul className="mt-2 flex flex-wrap gap-1.5">
      {items.map((item) => (
        <li key={item} className="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
          {item}
        </li>
      ))}
    </ul>
  );
}

function Missing({ text }: { text: string }) {
  return <span className="italic text-slate-400">{text}</span>;
}

// ------------------------------------------------------------------ sections
const DATE_HINT = "YYYY-MM or YYYY";

const EXPERIENCE_FIELDS: FieldDef[] = [
  { key: "company", label: "Company", kind: "text" },
  { key: "job_title", label: "Job title", kind: "text" },
  { key: "employment_type", label: "Employment type", kind: "text", placeholder: "e.g. Full-time" },
  { key: "location", label: "Location", kind: "text" },
  { key: "start_date", label: "Start date", kind: "text", placeholder: DATE_HINT },
  { key: "end_date", label: "End date", kind: "text", placeholder: DATE_HINT },
  { key: "is_current", label: "I currently work here", kind: "checkbox" },
  { key: "responsibilities", label: "Responsibilities", kind: "lines", wide: true },
  { key: "achievements", label: "Achievements", kind: "lines", wide: true },
  { key: "technologies", label: "Technologies", kind: "csv", wide: true },
];

const EDUCATION_FIELDS: FieldDef[] = [
  { key: "institution", label: "Institution", kind: "text", wide: true },
  { key: "degree", label: "Degree", kind: "text" },
  { key: "specialization", label: "Specialization", kind: "text" },
  { key: "start_year", label: "Start year", kind: "year", placeholder: "YYYY" },
  { key: "graduation_year", label: "Graduation year", kind: "year", placeholder: "YYYY" },
  { key: "grade", label: "Grade / CGPA", kind: "text" },
];

const PROJECT_FIELDS: FieldDef[] = [
  { key: "name", label: "Project name", kind: "text", wide: true },
  { key: "description", label: "Description", kind: "textarea", wide: true },
  { key: "technologies", label: "Technologies", kind: "csv", wide: true },
  { key: "contributions", label: "Your contributions", kind: "lines", wide: true },
  {
    key: "results",
    label: "Results and metrics",
    kind: "lines",
    wide: true,
    hint: "One per line. Only include results you can stand behind.",
  },
];

const CERTIFICATION_FIELDS: FieldDef[] = [
  { key: "name", label: "Certification", kind: "text", wide: true },
  { key: "issuer", label: "Issuing organization", kind: "text" },
  { key: "date", label: "Date", kind: "text", placeholder: DATE_HINT },
];

export function ExperienceSection({ profile, save }: { profile: CandidateProfile; save: SaveProfile }) {
  return (
    <EditableList<WorkExperience>
      title="Work experience"
      path="work_experience"
      field={profile.work_experience}
      defs={EXPERIENCE_FIELDS}
      itemName="Role"
      emptyText="No work experience found in your resume"
      save={save}
      renderItem={(job) => (
        <div>
          <p className="text-sm font-semibold text-slate-900">
            {job.job_title ?? <Missing text="Job title not found" />}
            <span className="font-normal text-slate-500"> · </span>
            {job.company ?? <Missing text="Company not found" />}
          </p>
          <p className="text-xs text-slate-500">
            {[formatDateRange(job.start_date, job.end_date, job.is_current), job.employment_type, job.location]
              .filter(Boolean)
              .join(" · ") || "Dates not found"}
          </p>
          <Bullets items={job.responsibilities} />
          <Bullets label="Achievements" items={job.achievements} />
          <Tags items={job.technologies} />
        </div>
      )}
    />
  );
}

export function EducationSection({ profile, save }: { profile: CandidateProfile; save: SaveProfile }) {
  return (
    <EditableList<Education>
      title="Education"
      path="education"
      field={profile.education}
      defs={EDUCATION_FIELDS}
      itemName="Education"
      emptyText="No education found in your resume"
      save={save}
      renderItem={(entry) => (
        <div>
          <p className="text-sm font-semibold text-slate-900">
            {entry.institution ?? <Missing text="Institution not found" />}
          </p>
          <p className="text-sm text-slate-700">
            {[entry.degree, entry.specialization].filter(Boolean).join(", ") || <Missing text="Degree not found" />}
          </p>
          <p className="text-xs text-slate-500">
            {[
              entry.start_year || entry.graduation_year
                ? `${entry.start_year ?? "?"} – ${entry.graduation_year ?? "?"}`
                : null,
              entry.grade ? `Grade: ${entry.grade}` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
      )}
    />
  );
}

export function ProjectsSection({ profile, save }: { profile: CandidateProfile; save: SaveProfile }) {
  return (
    <EditableList<Project>
      title="Projects"
      path="projects"
      field={profile.projects}
      defs={PROJECT_FIELDS}
      itemName="Project"
      emptyText="No projects found in your resume"
      save={save}
      renderItem={(project) => (
        <div>
          <p className="text-sm font-semibold text-slate-900">{project.name ?? <Missing text="Untitled project" />}</p>
          {project.description && <p className="mt-1 text-sm text-slate-700">{project.description}</p>}
          <Bullets label="Contributions" items={project.contributions} />
          <Bullets label="Results" items={project.results} />
          <Tags items={project.technologies} />
        </div>
      )}
    />
  );
}

export function CertificationsSection({ profile, save }: { profile: CandidateProfile; save: SaveProfile }) {
  return (
    <EditableList<Certification>
      title="Certifications"
      path="certifications"
      field={profile.certifications}
      defs={CERTIFICATION_FIELDS}
      itemName="Certification"
      emptyText="No certifications found in your resume"
      save={save}
      renderItem={(cert) => (
        <div>
          <p className="text-sm font-semibold text-slate-900">{cert.name}</p>
          <p className="text-xs text-slate-500">
            {[cert.issuer, formatPartialDate(cert.date)].filter(Boolean).join(" · ") || "Issuer and date not found"}
          </p>
        </div>
      )}
    />
  );
}

export function AchievementsSection({ profile, save }: { profile: CandidateProfile; save: SaveProfile }) {
  const state = useSectionState();
  const [text, setText] = useState("");
  const field = profile.achievements;

  function startEditing() {
    setText(listToLines(field.value));
    state.setError(null);
    state.setEditing(true);
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void state.submit(() => save({ achievements: linesToList(text) }));
  }

  return (
    <SectionCard
      title="Achievements and awards"
      source={field.source}
      editing={state.editing}
      onEdit={startEditing}
      onUseAiVersion={canUseAi(field) ? () => void state.submit(() => save({ reset: ["achievements"] })) : undefined}
      resetting={state.saving}
    >
      {state.editing ? (
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          <TextArea label="Achievements" rows={5} value={text} hint="One per line." onChange={(e) => setText(e.target.value)} />
          <FormActions saving={state.saving} error={state.error} onCancel={() => state.setEditing(false)} />
        </form>
      ) : field.value.length ? (
        <Bullets items={field.value} />
      ) : (
        <MissingValue>{field.source === "user" ? "None" : "No achievements found in your resume"}</MissingValue>
      )}
      {!state.editing && state.error && <p className="mt-3 text-sm text-red-700">{state.error}</p>}
    </SectionCard>
  );
}
