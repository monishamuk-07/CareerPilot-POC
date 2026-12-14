import type { Metadata } from "next";

import { ResumeWorkspace } from "@/components/resumes/resume-workspace";

export const metadata: Metadata = { title: "Resumes" };

export default function ResumesPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Resumes</h1>
        <p className="mt-1 text-sm text-slate-500">
          Upload a PDF or Word resume. Your contact details are read locally and are not sent to the AI
          service.
        </p>
      </div>
      <ResumeWorkspace />
    </div>
  );
}
