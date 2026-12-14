import { Briefcase, CalendarClock, MapPin, Wallet } from "lucide-react";
import Link from "next/link";

import { ApplyLink, Attribution, EmploymentBadge, StatusBadges, WorkplaceBadge } from "@/components/jobs/job-badges";
import { countryName, formatExperience, formatSalary, postedLabel } from "@/lib/job-format";
import type { JobSummary } from "@/types/job";

function Fact({ icon: Icon, children, muted }: { icon: typeof MapPin; children: string; muted?: boolean }) {
  return (
    <span className={muted ? "flex items-center gap-1.5 text-slate-400" : "flex items-center gap-1.5 text-slate-600"}>
      <Icon className="size-4 shrink-0" aria-hidden />
      {children}
    </span>
  );
}

export function JobCard({ job }: { job: JobSummary }) {
  const salary = formatSalary(job);
  const experience = formatExperience(job.experience_min, job.experience_max);
  const place = [job.location, job.location ? null : countryName(job.country)].filter(Boolean).join(", ");

  return (
    <article className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm transition hover:border-blue-200 hover:shadow">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold text-slate-900">
            <Link
              href={`/jobs/${job.id}`}
              className="rounded focus-visible:ring-4 focus-visible:ring-blue-500/25 focus-visible:outline-none hover:text-blue-700"
            >
              {job.title}
            </Link>
          </h2>
          <p className="mt-0.5 text-sm font-medium text-slate-700">{job.company_name ?? "Company not stated"}</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <StatusBadges job={job} />
          <WorkplaceBadge value={job.workplace_type} />
          <EmploymentBadge value={job.employment_type} />
        </div>
      </div>

      <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-sm">
        <Fact icon={MapPin} muted={!place}>{place || "Location not stated"}</Fact>
        <Fact icon={Briefcase} muted={!experience}>{experience ? `${experience} experience` : "Experience not stated"}</Fact>
        <Fact icon={Wallet} muted={!salary}>
          {salary ? `${salary}${job.salary_is_estimated ? " (estimate)" : ""}` : "Salary not stated"}
        </Fact>
        <Fact icon={CalendarClock}>{postedLabel(job)}</Fact>
      </div>

      {job.description_excerpt && (
        <p className="mt-3 line-clamp-2 text-sm text-slate-500">{job.description_excerpt}</p>
      )}

      {job.skills.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Skills mentioned">
          {job.skills.slice(0, 8).map((skill) => (
            <li key={skill} className="rounded-md bg-slate-50 px-2 py-0.5 text-xs text-slate-600 ring-1 ring-slate-200">
              {skill}
            </li>
          ))}
        </ul>
      )}

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
          <span>
            Source: <span className="font-medium text-slate-700">{job.source_label}</span>
            {job.source_count > 1 && ` + ${job.source_count - 1} more`}
          </span>
          <Attribution source={job.source} text={job.attribution} />
        </div>
        <div className="flex items-center gap-2">
          <Link
            href={`/jobs/${job.id}`}
            className="inline-flex h-9 items-center rounded-lg px-3 text-sm font-semibold text-slate-700 hover:bg-slate-100"
          >
            Details
          </Link>
          <ApplyLink job={job} compact />
        </div>
      </div>
    </article>
  );
}
