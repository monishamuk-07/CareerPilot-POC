import type { Metadata } from "next";

import { CandidateProfileView } from "@/components/candidate-profile/candidate-profile-view";

export const metadata: Metadata = { title: "Career profile" };

export default function CandidateProfilePage() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Career profile</h1>
        <p className="mt-1 text-sm text-slate-500">
          Built from your resume. Review every AI-extracted detail and correct anything that is wrong.
        </p>
      </div>
      <CandidateProfileView />
    </div>
  );
}
