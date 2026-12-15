import { describe, expect, it, vi } from "vitest";

import { EXPERIENCE_FIT_TEXT, analysisTitle, isActive, joinReasons, resumeEligibility } from "@/lib/ats-format";
import { listAnalyses } from "@/lib/ats-api";

describe("resumeEligibility", () => {
  it("accepts processed resumes and text-only failures, and rejects the rest", () => {
    expect(resumeEligibility({ processing_status: "completed", error_code: null })).toBe("ready");
    expect(resumeEligibility({ processing_status: "needs_review", error_code: null })).toBe("ready");
    expect(resumeEligibility({ processing_status: "failed", error_code: "llm_not_configured" })).toBe("text_only");
    expect(resumeEligibility({ processing_status: "failed", error_code: "scanned_document" })).toBe("unusable");
    expect(resumeEligibility({ processing_status: "failed", error_code: null })).toBe("unusable");
    expect(resumeEligibility({ processing_status: "processing", error_code: null })).toBe("processing");
  });
});

describe("display helpers", () => {
  it("joins outdated reasons into a sentence", () => {
    expect(joinReasons(["resume_changed"])).toBe("the resume changed");
    expect(joinReasons(["resume_changed", "job_changed", "scoring_changed"])).toBe(
      "the resume changed, the job description changed and the scoring method changed",
    );
  });

  it("names analyses without a title by their source", () => {
    expect(analysisTitle({ job_title: null, source_type: "custom" })).toBe("Pasted job description");
    expect(analysisTitle({ job_title: "Engineer", source_type: "job" })).toBe("Engineer");
  });

  it("treats queued and running analyses as active", () => {
    expect(isActive("queued")).toBe(true);
    expect(isActive("running")).toBe(true);
    expect(isActive("failed")).toBe(false);
  });
});

describe("listAnalyses", () => {
  it("builds the query string", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [] }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await listAnalyses({ page: 2, resumeId: "r 1", status: ["failed", "queued"] });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/ats/analyses?page_size=10&page=2&resume_id=r+1&status=failed&status=queued");
    vi.unstubAllGlobals();
  });
});

describe("EXPERIENCE_FIT_TEXT", () => {
  it("has text for every experience result the ATS API can return", () => {
    for (const fit of ["meets", "above_range", "below", "ambiguous", "job_unspecified", "candidate_unknown", "unrelated", "no_experience"] as const) {
      expect(EXPERIENCE_FIT_TEXT[fit]).toBeTruthy();
    }
  });
});
