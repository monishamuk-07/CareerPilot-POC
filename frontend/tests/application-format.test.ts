import { describe, expect, it } from "vitest";

import { documentExportUrl, toApplicationParams } from "@/lib/application-api";
import {
  STATUSES,
  citationNumbers,
  fromLocalInput,
  joinStale,
  parseSkills,
  rejectionText,
  safeUrl,
  toLocalInput,
} from "@/lib/application-format";

describe("application format helpers", () => {
  it("lists all seven statuses in pipeline order", () => {
    expect(STATUSES).toEqual(["saved", "applied", "assessment", "interview", "offered", "rejected", "withdrawn"]);
  });

  it("builds list query parameters, leaving out defaults", () => {
    expect(toApplicationParams({ status: [], q: " ", sort: "updated", page: 1 }).toString()).toBe("page_size=20");
    expect(toApplicationParams({ status: ["applied", "interview"], q: "Acme", sort: "next_step", page: 3 }).toString()).toBe(
      "page_size=20&status=applied&status=interview&q=Acme&sort=next_step&page=3",
    );
  });

  it("numbers citations in first-use order", () => {
    const numbers = citationNumbers([["role-1", "role-1-b1"], [], ["role-1-b1", "proj-1"]]);
    expect([...numbers.entries()]).toEqual([["role-1", 1], ["role-1-b1", 2], ["proj-1", 3]]);
  });

  it("parses focus skills: trimmed and de-duplicated", () => {
    expect(parseSkills(" Python, kubernetes ,python,, Machine   learning")).toEqual(["Python", "kubernetes", "Machine learning"]);
  });

  it("explains stale reasons and rejections in plain words", () => {
    expect(joinStale(["profile_changed", "job_changed"])).toBe("your career profile changed and the job description changed");
    expect(rejectionText("unsupported_skill")).toBe("skills your profile does not show");
    expect(rejectionText("question_unsupported_name")).toBe("names your profile does not mention");
    expect(rejectionText("something_new")).toBe("something new");
  });

  it("round-trips datetime-local values with a time zone", () => {
    const iso = "2026-12-10T09:30:00.000Z";
    expect(fromLocalInput(toLocalInput(iso))).toBe(iso);
    expect(fromLocalInput("")).toBeNull();
    expect(toLocalInput(null)).toBe("");
  });

  it("only treats http(s) links as safe", () => {
    expect(safeUrl("https://acme.example/jobs")).toBe("https://acme.example/jobs");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(safeUrl("not a url")).toBeNull();
  });

  it("builds same-origin export links", () => {
    expect(documentExportUrl("app 1", "doc/1", "pdf")).toBe("/api/v1/applications/app%201/documents/doc%2F1/export?format=pdf");
  });
});
