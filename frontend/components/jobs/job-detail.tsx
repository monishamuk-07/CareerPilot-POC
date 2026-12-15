"use client";

import { ArrowLeft, Briefcase, Building2, CalendarClock, Globe, MapPin, Trash2, Wallet } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { TrackApplicationButton } from "@/components/applications/track-application-button";
import { ApplyLink, Attribution, Badge, EmploymentBadge, StatusBadges, WorkplaceBadge } from "@/components/jobs/job-badges";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FullPageSpinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { formatDateTime } from "@/lib/format";
import { deleteJob, getJob } from "@/lib/job-api";
import { countryName, formatExperience, formatSalary, postedLabel, safeHref } from "@/lib/job-format";
import type { FieldSource, JobDetail as Job } from "@/types/job";

const ORIGIN_NOTES: Record<FieldSource["origin"], string> = {
  source: "from the listing",
  extracted: "read from the description",
  config: "from source settings",
  user: "entered by you",
};

function Origin({ field }: { field?: FieldSource }) {
  if (!field || field.origin === "source") return null;
  return <span className="ml-1 text-xs font-normal text-slate-400">({ORIGIN_NOTES[field.origin]})</span>;
}

function Fact({ icon: Icon, label, children }: { icon: typeof MapPin; label: string; children: ReactNode }) {
  return (
    <div className="flex items-start gap-3">
      <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
        <Icon className="size-4" aria-hidden />
      </span>
      <div className="min-w-0">
        <dt className="text-xs font-medium tracking-wide text-slate-500 uppercase">{label}</dt>
        <dd className="text-sm text-slate-900">{children}</dd>
      </div>
    </div>
  );
}

function NotStated({ children = "Not stated" }: { children?: string }) {
  return <span className="text-slate-400">{children}</span>;
}

function SkillList({ title, skills, note }: { title: string; skills: string[]; note?: string }) {
  if (skills.length === 0) return null;
  return (
    <div>
      <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
      {note && <p className="text-xs text-slate-500">{note}</p>}
      <ul className="mt-2 flex flex-wrap gap-1.5">
        {skills.map((skill) => (
          <li key={skill} className="rounded-md bg-slate-50 px-2 py-0.5 text-xs text-slate-700 ring-1 ring-slate-200">
            {skill}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Description as plain text: paragraphs and "- " bullets, never rendered as HTML. */
function Description({ text }: { text: string }) {
  const blocks = text.split(/\n{2,}/);
  return (
    <div className="space-y-3 text-sm leading-relaxed text-slate-700">
      {blocks.map((block, index) => {
        const lines = block.split("\n");
        const bullets = lines.filter((line) => line.startsWith("- "));
        const heading = lines.length > 1 && !lines[0].startsWith("- ") && lines[0].length <= 90 ? lines[0] : null;
        if (bullets.length > 0 && bullets.length === lines.length - (heading ? 1 : 0)) {
          return (
            <div key={index}>
              {heading && <p className="font-semibold text-slate-900">{heading}</p>}
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {bullets.map((line, bulletIndex) => (
                  <li key={bulletIndex}>{line.slice(2)}</li>
                ))}
              </ul>
            </div>
          );
        }
        return (
          <p key={index} className="whitespace-pre-line">
            {block}
          </p>
        );
      })}
    </div>
  );
}

export function JobDetailView() {
  const params = useParams<{ jobId: string }>();
  const router = useRouter();
  const jobId = params.jobId;
  const [loaded, setLoaded] = useState<{ id: string; job: Job | null; error: string | null } | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getJob(jobId)
      .then((job) => {
        if (!cancelled) setLoaded({ id: jobId, job, error: null });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const message =
          error instanceof ApiError && (error.status === 404 || error.status === 422)
            ? "This job does not exist or is not available to you."
            : error instanceof ApiError
              ? error.message
              : "The job could not be loaded.";
        setLoaded({ id: jobId, job: null, error: message });
      });
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  if (!loaded || loaded.id !== jobId) return <FullPageSpinner label="Loading job" />;
  if (!loaded.job) {
    return (
      <div className="mx-auto max-w-3xl space-y-4">
        <BackLink />
        <Alert tone="error">{loaded.error}</Alert>
      </div>
    );
  }

  const job = loaded.job;
  const salary = formatSalary(job);
  const experience = formatExperience(job.experience_min, job.experience_max);
  const website = safeHref(job.company_website);

  async function remove() {
    if (!window.confirm(`Delete "${job.title}"? This removes the job you added.`)) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteJob(job.id);
      router.replace("/jobs?scope=mine");
    } catch (error) {
      setDeleteError(error instanceof ApiError ? error.message : "The job could not be deleted.");
      setDeleting(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <BackLink />

      {!job.is_active && (
        <Alert tone="warning">
          This job is no longer listed by its source
          {job.deactivated_at ? ` (since ${formatDateTime(job.deactivated_at)})` : ""}. It may have been filled
          or withdrawn.
        </Alert>
      )}

      <header className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap gap-1.5">
          <StatusBadges job={job} />
          <WorkplaceBadge value={job.workplace_type} />
          <EmploymentBadge value={job.employment_type} />
        </div>
        <h1 className="mt-3 text-2xl font-semibold tracking-tight text-slate-900">{job.title}</h1>
        <p className="mt-1 text-base font-medium text-slate-700">{job.company_name ?? "Company not stated"}</p>
        <div className="mt-5 flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-start gap-3">
            <ApplyLink job={job} />
            <TrackApplicationButton jobId={job.id} />
          </div>
          {job.is_manual && (
            <Button variant="ghost" className="h-10 text-red-700 hover:bg-red-50" onClick={remove} loading={deleting}>
              {!deleting && <Trash2 className="size-4" aria-hidden />}
              Delete
            </Button>
          )}
        </div>
        {deleteError && (
          <div className="mt-3">
            <Alert tone="error">{deleteError}</Alert>
          </div>
        )}
      </header>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          {job.responsibilities.length > 0 && (
            <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
              <h2 className="text-base font-semibold text-slate-900">
                Responsibilities
                <Origin field={job.field_sources.responsibilities} />
              </h2>
              <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm text-slate-700">
                {job.responsibilities.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          )}

          <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
            <h2 className="text-base font-semibold text-slate-900">Job description</h2>
            {job.description_is_snippet && (
              <div className="mt-3">
                <Alert tone="info">
                  {job.source_label} only provides a short excerpt. The full description is on the original listing.
                </Alert>
              </div>
            )}
            <div className="mt-4">
              {job.description ? <Description text={job.description} /> : <NotStated>No description provided</NotStated>}
            </div>
          </section>
        </div>

        <aside className="space-y-6">
          <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
            <h2 className="sr-only">Job facts</h2>
            <dl className="space-y-4">
              <Fact icon={Building2} label="Company">
                {job.company_name ?? <NotStated />}
                {website && (
                  <a href={website} target="_blank" rel="noopener noreferrer nofollow" className="block text-xs text-blue-700 hover:underline">
                    Company website
                  </a>
                )}
              </Fact>
              <Fact icon={MapPin} label="Location">
                {job.location ?? <NotStated />}
                <Origin field={job.field_sources.location} />
              </Fact>
              <Fact icon={Globe} label="Country">
                {countryName(job.country) ?? <NotStated />}
                <Origin field={job.field_sources.country} />
              </Fact>
              <Fact icon={Briefcase} label="Experience">
                {experience ?? <NotStated />}
                <Origin field={job.field_sources.experience} />
              </Fact>
              <Fact icon={Wallet} label="Salary">
                {salary ?? <NotStated />}
                {salary && job.salary_is_estimated && (
                  <span className="block text-xs text-amber-700">Estimated by {job.source_label}, not stated by the employer</span>
                )}
                {salary && <Origin field={job.field_sources.salary} />}
              </Fact>
              <Fact icon={CalendarClock} label="Dates">
                {postedLabel(job)}
                {job.expires_at && <span className="block text-xs text-slate-500">Closes {formatDateTime(job.expires_at)}</span>}
              </Fact>
            </dl>
          </section>

          {(job.required_skills.length > 0 || job.preferred_skills.length > 0 || job.skills.length > 0) && (
            <section className="space-y-4 rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
              <h2 className="text-base font-semibold text-slate-900">Skills</h2>
              <p className="text-xs text-slate-500">Recognised in the job text. Only skills named in the posting are listed.</p>
              <SkillList title="Required" skills={job.required_skills} />
              <SkillList title="Nice to have" skills={job.preferred_skills} />
              {job.required_skills.length === 0 && job.preferred_skills.length === 0 && (
                <SkillList title="Mentioned" skills={job.skills} note="The posting does not say which are required." />
              )}
            </section>
          )}

          <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
            <h2 className="text-base font-semibold text-slate-900">Sources</h2>
            <ul className="mt-3 space-y-3">
              {job.sources.length === 0 && <li className="text-sm text-slate-600">Added by you</li>}
              {job.sources.map((listing) => {
                const href = safeHref(listing.source_url);
                return (
                  <li key={`${listing.source}-${listing.source_job_id}`} className="text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium text-slate-900">{listing.source_label}</span>
                      {!listing.is_active && <Badge tone="red">removed</Badge>}
                      {listing.match_method !== "new" && <Badge>matched as duplicate</Badge>}
                    </div>
                    <p className="text-xs text-slate-500">Last seen {formatDateTime(listing.last_seen_at)}</p>
                    {href && (
                      <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="text-xs text-blue-700 hover:underline">
                        Original listing
                      </a>
                    )}
                    <div>
                      <Attribution source={listing.source} text={listing.attribution} />
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}

export function BackLink() {
  return (
    <Link href="/jobs" className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900">
      <ArrowLeft className="size-4" aria-hidden />
      Back to jobs
    </Link>
  );
}
