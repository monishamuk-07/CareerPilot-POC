"use client";

import { FileUp } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { PersonalSection, SkillsSection, SummarySection } from "@/components/candidate-profile/basic-sections";
import {
  AchievementsSection,
  CertificationsSection,
  EducationSection,
  ExperienceSection,
  ProjectsSection,
} from "@/components/candidate-profile/list-sections";
import { SourceBadge } from "@/components/candidate-profile/source-badge";
import { Alert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { FullPageSpinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { formatDateTime } from "@/lib/format";
import { getCandidateProfile, updateCandidateProfile } from "@/lib/profile-api";
import type { CandidateProfile, ProfileUpdate } from "@/types/profile";

export function CandidateProfileView() {
  const [profile, setProfile] = useState<CandidateProfile | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    getCandidateProfile()
      .then((loaded) => {
        if (!cancelled) setProfile(loaded);
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoadError(error instanceof ApiError ? error.message : "Could not load your profile.");
      });
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  const save = useCallback(async (changes: ProfileUpdate) => {
    setProfile(await updateCandidateProfile(changes));
  }, []);

  if (loadError) {
    return (
      <div className="space-y-4">
        <Alert tone="error">{loadError}</Alert>
        <Button
          variant="secondary"
          onClick={() => {
            setLoadError(null);
            setAttempt((count) => count + 1);
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  if (!profile) return <FullPageSpinner label="Loading your profile" />;

  return (
    <div className="space-y-6">
      {profile.source_resume ? (
        <p className="text-sm text-slate-500">
          AI values come from <span className="font-medium text-slate-700">{profile.source_resume.original_filename}</span>
          {profile.source_resume.processed_at ? `, processed ${formatDateTime(profile.source_resume.processed_at)}` : ""}.{" "}
          <Link href="/resumes" className="font-medium text-blue-700 hover:underline">
            Manage resumes
          </Link>
        </p>
      ) : (
        <Alert tone="info">
          <p>No processed resume yet. Upload one to fill your profile automatically, or add details yourself.</p>
          <Link href="/resumes" className={buttonClasses("primary", "mt-3 h-9 px-3")}>
            <FileUp className="size-4" aria-hidden />
            Upload a resume
          </Link>
        </Alert>
      )}

      {profile.review_required && profile.warnings.length > 0 && (
        <Alert tone="warning">
          <p className="font-medium">Please review your profile.</p>
          <p className="mt-1">
            The AI suggested some details that could not be found in your resume. They were left out rather
            than guessed:
          </p>
          <ul className="mt-2 list-disc space-y-0.5 pl-5">
            {profile.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </Alert>
      )}

      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600">
        <span className="font-medium text-slate-700">Labels:</span>
        <span className="flex items-center gap-1.5"><SourceBadge source="ai" /> from your resume, please check</span>
        <span className="flex items-center gap-1.5"><SourceBadge source="user" /> kept when you upload a new resume</span>
        <span className="flex items-center gap-1.5"><SourceBadge source="missing" /> not in your resume</span>
      </div>

      <PersonalSection profile={profile} save={save} />
      <SummarySection profile={profile} save={save} />
      <SkillsSection profile={profile} save={save} />
      <ExperienceSection profile={profile} save={save} />
      <EducationSection profile={profile} save={save} />
      <ProjectsSection profile={profile} save={save} />
      <CertificationsSection profile={profile} save={save} />
      <AchievementsSection profile={profile} save={save} />
    </div>
  );
}
