"use client";

import { Undo2 } from "lucide-react";
import { useState, type FormEvent } from "react";

import {
  blankToNull,
  csvToList,
  errorMessage,
  listToCsv,
  sameValue,
} from "@/components/candidate-profile/form-utils";
import { FormActions, SectionCard } from "@/components/candidate-profile/section-card";
import { MissingValue, SourceBadge } from "@/components/candidate-profile/source-badge";
import { TextArea } from "@/components/ui/text-area";
import { TextField } from "@/components/ui/text-field";
import {
  PERSONAL_FIELDS,
  SKILL_CATEGORIES,
  type CandidateProfile,
  type FieldPath,
  type PersonalField,
  type ProfileField,
  type ProfileUpdate,
  type SkillCategory,
} from "@/types/profile";

export type SaveProfile = (changes: ProfileUpdate) => Promise<void>;

const PERSONAL_LABELS: Record<PersonalField, string> = {
  full_name: "Full name",
  email: "Email",
  phone: "Phone",
  location: "Location",
  linkedin_url: "LinkedIn",
  github_url: "GitHub",
  portfolio_url: "Portfolio",
};

const SKILL_LABELS: Record<SkillCategory, string> = {
  programming_languages: "Programming languages",
  frameworks: "Frameworks",
  ai_ml: "AI / ML",
  databases: "Databases",
  cloud_devops: "Cloud & DevOps",
  tools_platforms: "Tools & platforms",
  other: "Other technical skills",
};

const URL_FIELDS = new Set<PersonalField>(["linkedin_url", "github_url", "portfolio_url"]);

function canUseAi<T>(field: ProfileField<T>): boolean {
  return field.source === "user" && !sameValue(field.value, field.ai_value);
}

function ResetLink({ onClick, disabled }: { onClick: () => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="inline-flex items-center gap-1 text-xs font-medium text-violet-700 hover:underline disabled:opacity-50"
    >
      <Undo2 className="size-3" aria-hidden />
      Use AI value
    </button>
  );
}

function useSectionState() {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(action: () => Promise<void>) {
    setSaving(true);
    setError(null);
    try {
      await action();
      setEditing(false);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSaving(false);
    }
  }

  return { editing, setEditing, saving, error, setError, submit };
}

// ------------------------------------------------------------------ personal information
export function PersonalSection({ profile, save }: { profile: CandidateProfile; save: SaveProfile }) {
  const state = useSectionState();
  const [draft, setDraft] = useState<Record<PersonalField, string>>(
    () => Object.fromEntries(PERSONAL_FIELDS.map((f) => [f, ""])) as Record<PersonalField, string>,
  );

  function startEditing() {
    setDraft(
      Object.fromEntries(
        PERSONAL_FIELDS.map((field) => [field, profile.personal[field].value ?? ""]),
      ) as Record<PersonalField, string>,
    );
    state.setError(null);
    state.setEditing(true);
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const personal: Partial<Record<PersonalField, string | null>> = {};
    for (const field of PERSONAL_FIELDS) {
      const next = blankToNull(draft[field]);
      if (next !== profile.personal[field].value) personal[field] = next;
    }
    if (Object.keys(personal).length === 0) {
      state.setEditing(false);
      return;
    }
    void state.submit(() => save({ personal }));
  }

  return (
    <SectionCard title="Personal information" editing={state.editing} onEdit={startEditing}>
      {state.editing ? (
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            {PERSONAL_FIELDS.map((field) => (
              <TextField
                key={field}
                label={PERSONAL_LABELS[field]}
                type={field === "email" ? "email" : URL_FIELDS.has(field) ? "url" : "text"}
                value={draft[field]}
                placeholder={URL_FIELDS.has(field) ? "https://" : undefined}
                onChange={(event) => setDraft({ ...draft, [field]: event.target.value })}
              />
            ))}
          </div>
          <FormActions saving={state.saving} error={state.error} onCancel={() => state.setEditing(false)} />
        </form>
      ) : (
        <dl className="grid gap-5 sm:grid-cols-2">
          {PERSONAL_FIELDS.map((field) => {
            const item = profile.personal[field];
            return (
              <div key={field} className="min-w-0 space-y-1">
                <dt className="flex items-center gap-2 text-xs font-medium tracking-wide text-slate-500 uppercase">
                  {PERSONAL_LABELS[field]}
                  <SourceBadge source={item.source} />
                </dt>
                <dd className="truncate text-sm text-slate-900">
                  {item.value ? (
                    URL_FIELDS.has(field) ? (
                      <a href={item.value} target="_blank" rel="noopener noreferrer nofollow" className="text-blue-700 hover:underline">
                        {item.value}
                      </a>
                    ) : (
                      item.value
                    )
                  ) : (
                    <MissingValue>{item.source === "user" ? "None" : "Not found in your resume"}</MissingValue>
                  )}
                </dd>
                {canUseAi(item) && (
                  <ResetLink onClick={() => void state.submit(() => save({ reset: [`personal.${field}`] }))} disabled={state.saving} />
                )}
              </div>
            );
          })}
        </dl>
      )}
      {!state.editing && state.error && <p className="mt-3 text-sm text-red-700">{state.error}</p>}
    </SectionCard>
  );
}

// ------------------------------------------------------------------ summary
export function SummarySection({ profile, save }: { profile: CandidateProfile; save: SaveProfile }) {
  const state = useSectionState();
  const [headline, setHeadline] = useState("");
  const [summary, setSummary] = useState("");
  const { headline: headlineField, summary: summaryField } = profile.summary;

  function startEditing() {
    setHeadline(headlineField.value ?? "");
    setSummary(summaryField.value ?? "");
    state.setError(null);
    state.setEditing(true);
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const changes: Partial<Record<"headline" | "summary", string | null>> = {};
    if (blankToNull(headline) !== headlineField.value) changes.headline = blankToNull(headline);
    if (blankToNull(summary) !== summaryField.value) changes.summary = blankToNull(summary);
    if (Object.keys(changes).length === 0) {
      state.setEditing(false);
      return;
    }
    void state.submit(() => save({ summary: changes }));
  }

  const resetPaths: FieldPath[] = [];
  if (canUseAi(headlineField)) resetPaths.push("summary.headline");
  if (canUseAi(summaryField)) resetPaths.push("summary.summary");

  return (
    <SectionCard
      title="Professional summary"
      editing={state.editing}
      onEdit={startEditing}
      onUseAiVersion={resetPaths.length ? () => void state.submit(() => save({ reset: resetPaths })) : undefined}
      resetting={state.saving}
    >
      {state.editing ? (
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          <TextField label="Headline" value={headline} maxLength={200} onChange={(e) => setHeadline(e.target.value)} />
          <TextArea label="Summary" value={summary} rows={5} maxLength={4000} onChange={(e) => setSummary(e.target.value)} />
          <FormActions saving={state.saving} error={state.error} onCancel={() => state.setEditing(false)} />
        </form>
      ) : (
        <div className="space-y-4">
          <div className="space-y-1">
            <p className="flex items-center gap-2 text-xs font-medium tracking-wide text-slate-500 uppercase">
              Headline <SourceBadge source={headlineField.source} />
            </p>
            {headlineField.value ? <p className="text-sm font-medium text-slate-900">{headlineField.value}</p> : <MissingValue />}
          </div>
          <div className="space-y-1">
            <p className="flex items-center gap-2 text-xs font-medium tracking-wide text-slate-500 uppercase">
              Summary <SourceBadge source={summaryField.source} />
            </p>
            {summaryField.value ? (
              <p className="whitespace-pre-line text-sm leading-6 text-slate-700">{summaryField.value}</p>
            ) : (
              <MissingValue />
            )}
          </div>
          <div className="space-y-1">
            <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">Total experience</p>
            {profile.total_experience ? (
              <p className="text-sm text-slate-900">
                {profile.total_experience.years} years{" "}
                <span className="text-slate-500">({profile.total_experience.months} months)</span>
                <span className="mt-0.5 block text-xs text-slate-500">{profile.total_experience.basis}</span>
              </p>
            ) : (
              <MissingValue>
                Not calculated: every role needs a month and year for its start and end (or “current”).
              </MissingValue>
            )}
          </div>
        </div>
      )}
      {!state.editing && state.error && <p className="mt-3 text-sm text-red-700">{state.error}</p>}
    </SectionCard>
  );
}

// ------------------------------------------------------------------ skills
export function SkillsSection({ profile, save }: { profile: CandidateProfile; save: SaveProfile }) {
  const state = useSectionState();
  const [draft, setDraft] = useState<Record<SkillCategory, string>>(
    () => Object.fromEntries(SKILL_CATEGORIES.map((c) => [c, ""])) as Record<SkillCategory, string>,
  );

  function startEditing() {
    setDraft(
      Object.fromEntries(
        SKILL_CATEGORIES.map((category) => [category, listToCsv(profile.skills[category].value)]),
      ) as Record<SkillCategory, string>,
    );
    state.setError(null);
    state.setEditing(true);
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const skills: Partial<Record<SkillCategory, string[]>> = {};
    for (const category of SKILL_CATEGORIES) {
      const next = csvToList(draft[category]);
      if (!sameValue(next, profile.skills[category].value)) skills[category] = next;
    }
    if (Object.keys(skills).length === 0) {
      state.setEditing(false);
      return;
    }
    void state.submit(() => save({ skills }));
  }

  return (
    <SectionCard
      title="Skills"
      description="Only skills named in your resume are extracted. Skills are never inferred from job titles."
      editing={state.editing}
      onEdit={startEditing}
    >
      {state.editing ? (
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            {SKILL_CATEGORIES.map((category) => (
              <TextArea
                key={category}
                label={SKILL_LABELS[category]}
                rows={2}
                value={draft[category]}
                hint="Separate skills with commas."
                onChange={(event) => setDraft({ ...draft, [category]: event.target.value })}
              />
            ))}
          </div>
          <FormActions saving={state.saving} error={state.error} onCancel={() => state.setEditing(false)} />
        </form>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2">
          {SKILL_CATEGORIES.map((category) => {
            const item = profile.skills[category];
            return (
              <div key={category} className="space-y-2">
                <p className="flex items-center gap-2 text-xs font-medium tracking-wide text-slate-500 uppercase">
                  {SKILL_LABELS[category]}
                  <SourceBadge source={item.source} />
                </p>
                {item.value.length ? (
                  <ul className="flex flex-wrap gap-1.5">
                    {item.value.map((skill) => (
                      <li key={skill} className="rounded-md bg-slate-100 px-2 py-1 text-xs font-medium text-slate-700">
                        {skill}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <MissingValue>{item.source === "user" ? "None" : "None found"}</MissingValue>
                )}
                {canUseAi(item) && (
                  <ResetLink
                    onClick={() => void state.submit(() => save({ reset: [`skills.${category}`] }))}
                    disabled={state.saving}
                  />
                )}
              </div>
            );
          })}
        </div>
      )}
      {!state.editing && state.error && <p className="mt-3 text-sm text-red-700">{state.error}</p>}
    </SectionCard>
  );
}

export { canUseAi, useSectionState };
