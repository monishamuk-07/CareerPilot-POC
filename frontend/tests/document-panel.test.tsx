import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DOCUMENT_POLL_MS, DocumentPanel } from "@/components/applications/document-panel";
import { ApiError } from "@/lib/api-client";
import {
  deleteDocument,
  editDocument,
  getDocument,
  listDocuments,
  requestDocument,
  retryDocument,
} from "@/lib/application-api";
import { REVIEW_NOTICE } from "@/lib/application-format";

import { LETTER_TEXT, documentDetail, documentSummary } from "./application-fixtures";

vi.mock("@/lib/application-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/application-api")>();
  return {
    ...actual,
    listDocuments: vi.fn(),
    requestDocument: vi.fn(),
    getDocument: vi.fn(),
    editDocument: vi.fn(),
    retryDocument: vi.fn(),
    deleteDocument: vi.fn(),
  };
});

const mocked = {
  listDocuments: vi.mocked(listDocuments),
  requestDocument: vi.mocked(requestDocument),
  getDocument: vi.mocked(getDocument),
  editDocument: vi.mocked(editDocument),
  retryDocument: vi.mocked(retryDocument),
  deleteDocument: vi.mocked(deleteDocument),
};

beforeEach(() => {
  for (const fn of Object.values(mocked)) fn.mockReset();
  mocked.listDocuments.mockResolvedValue({ items: [] });
});

afterEach(() => {
  vi.useRealTimers();
});

function renderWith(detail = documentDetail()) {
  mocked.listDocuments.mockResolvedValue({ items: [documentSummary({ ...detail })] });
  mocked.getDocument.mockResolvedValue(detail);
  return render(<DocumentPanel applicationId="app-1" />);
}

describe("DocumentPanel", () => {
  it("requests a cover letter with the chosen options, then polls until it is ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const queued = documentDetail({ status: "queued", method: null, content: null, facts: {}, text: null, generated_text: null, validation: null });
    mocked.requestDocument.mockResolvedValue({ document: queued, created: true, mode: "celery" });
    render(<DocumentPanel applicationId="app-1" />);
    expect(await screen.findByText(/No drafts yet/)).toBeTruthy();

    await user.selectOptions(screen.getByLabelText("Tone"), "warm");
    await user.selectOptions(screen.getByLabelText("Length"), "short");
    await user.selectOptions(screen.getByLabelText("Writing to (optional)"), "hiring_manager");
    await user.type(screen.getByLabelText("Recipient's name (optional)"), "Jordan Avery");
    expect(screen.getByText("Used only in the greeting. Never sent to the AI.")).toBeTruthy();
    await user.type(screen.getByLabelText("Skills to emphasise (optional)"), "PyTorch, MLflow");

    mocked.listDocuments.mockResolvedValue({ items: [documentSummary({ status: "queued" })] });
    mocked.getDocument.mockResolvedValueOnce(queued).mockResolvedValueOnce({ ...queued, status: "running" }).mockResolvedValue(documentDetail());
    await user.click(screen.getByRole("button", { name: /Write cover letter/ }));
    expect(mocked.requestDocument).toHaveBeenCalledWith("app-1", {
      kind: "cover_letter",
      options: { focus_skills: ["PyTorch", "MLflow"], tone: "warm", length: "short", recipient_role: "hiring_manager", recipient_name: "Jordan Avery" },
    });

    expect(await screen.findByText("Waiting to start…")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(DOCUMENT_POLL_MS));
    expect(await screen.findByText(/Writing your draft and checking every statement/)).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(DOCUMENT_POLL_MS));
    expect((await screen.findByTestId("draft-text")).textContent).toBe(LETTER_TEXT);
    expect(screen.getByRole("button", { name: /Write a new version/ })).toBeTruthy();
  });

  it("shows the draft with its citations, the review notice, downloads and copy", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    renderWith();
    const draft = await screen.findByRole("article", { name: "Cover letter, version 1" });

    expect(within(draft).getByRole("note").textContent).toContain(REVIEW_NOTICE);
    expect(within(draft).getByText("Ready to review")).toBeTruthy();
    expect(within(draft).getByText("Written by AI, checked against your profile")).toBeTruthy();

    // Every claim cites a numbered fact from the profile, and each number links to the fact.
    const sources = within(draft).getByText("Sources from your career profile").parentElement as HTMLElement;
    const items = within(sources).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      "[1]Machine Learning Engineer at Visionary AI Ltd (2021-03 to present)",
      "[2]Trained and deployed PyTorch computer vision models serving 3 million predictions per day",
      "[3]Built MLflow experiment tracking and a model registry for 12 data scientists",
    ]);
    const citation = within(draft).getByRole("link", { name: "Source 3" });
    expect(citation.getAttribute("href")).toBe(`#${items[2].id}`);
    expect(within(draft).getByText(/Your profile is based on ada-resume.pdf/)).toBeTruthy();

    for (const format of ["txt", "docx", "pdf"]) {
      expect(within(draft).getByRole("link", { name: format.toUpperCase() }).getAttribute("href")).toBe(
        `/api/v1/applications/app-1/documents/doc-1/export?format=${format}`,
      );
    }
    await userEvent.click(within(draft).getByRole("button", { name: /Copy text/ }));
    expect(writeText).toHaveBeenCalledWith(LETTER_TEXT);
    expect(within(draft).getByRole("button", { name: /Copied/ })).toBeTruthy();

    // Nothing here sends anything.
    expect(screen.queryByRole("button", { name: /send/i })).toBeNull();
  });

  it("warns about out-of-date drafts, placeholders, removed statements and profiles under review", async () => {
    renderWith(documentDetail({
      is_stale: true,
      stale_reasons: ["profile_changed", "job_changed"],
      needs_input: true,
      review_required: true,
      validation: { accepted: 3, rejected: 2, reasons: { unsupported_skill: 1, uncited_claim: 1 }, needs_input: true },
    }));
    await screen.findByRole("article");
    expect(screen.getByText(/Out of date: your career profile changed and the job description changed/)).toBeTruthy();
    expect(screen.getByText(/placeholders such as \[number\]/)).toBeTruthy();
    expect(screen.getByText(/2 statements were removed because your profile does not support them \(skills your profile does not show; claims without a source in your profile\)/)).toBeTruthy();
    expect(screen.getByText(/flagged for review/)).toBeTruthy();
  });

  it("explains failures and retries", async () => {
    const failed = documentDetail({
      status: "failed", method: null, content: null, facts: {}, text: null, generated_text: null, validation: null,
      error_code: "llm_ungrounded", can_retry: true,
      error_message: "The AI kept writing statements your profile does not support, so the draft was discarded.",
    });
    renderWith(failed);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("so the draft was discarded");
    expect(alert.textContent).toContain("add the missing experience to your career profile if it is true");
    expect(screen.queryByTestId("draft-text")).toBeNull(); // nothing unsupported is ever shown

    mocked.retryDocument.mockResolvedValue({ document: { ...failed, status: "queued", error_code: null, error_message: null }, created: true, mode: "inline" });
    await userEvent.click(within(alert).getByRole("button", { name: /Try again/ }));
    expect(mocked.retryDocument).toHaveBeenCalledWith("app-1", "doc-1");
    expect(await screen.findByText("Waiting to start…")).toBeTruthy();
  });

  it("says when AI drafting is not configured", async () => {
    renderWith(documentDetail({
      status: "failed", content: null, text: null, generated_text: null, error_code: "llm_not_configured",
      error_message: "AI drafting is not configured on this server.", can_retry: true,
    }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Interview preparation still works with rule-based questions");
  });

  it("edits, saves and resets the text", async () => {
    renderWith();
    await userEvent.click(await screen.findByRole("button", { name: /^Edit$/ }));
    const box = screen.getByLabelText("Edit draft text");
    expect((box as HTMLTextAreaElement).value).toBe(LETTER_TEXT);
    await userEvent.clear(box);
    await userEvent.type(box, "My own letter.");
    const edited = documentDetail({ is_edited: true, edited_text: "My own letter.", text: "My own letter.", edited_at: "2026-12-12T11:00:00Z" });
    mocked.editDocument.mockResolvedValue(edited);
    mocked.getDocument.mockResolvedValue(edited);
    await userEvent.click(screen.getByRole("button", { name: "Save my version" }));
    expect(mocked.editDocument).toHaveBeenCalledWith("app-1", "doc-1", "My own letter.");
    expect((await screen.findByTestId("draft-text")).textContent).toBe("My own letter.");
    expect(screen.getByText("Your edited text")).toBeTruthy();
    expect(screen.getByText("Edited by you")).toBeTruthy();

    mocked.editDocument.mockResolvedValue(documentDetail());
    await userEvent.click(screen.getByRole("button", { name: /Reset to generated/ }));
    expect(mocked.editDocument).toHaveBeenLastCalledWith("app-1", "doc-1", null);
    expect((await screen.findByTestId("draft-text")).textContent).toBe(LETTER_TEXT);
  });

  it("shows save errors without losing the text", async () => {
    renderWith();
    await userEvent.click(await screen.findByRole("button", { name: /^Edit$/ }));
    mocked.editDocument.mockRejectedValue(new ApiError(409, "This draft has no text yet."));
    await userEvent.click(screen.getByRole("button", { name: "Save my version" }));
    expect((await screen.findByRole("alert")).textContent).toContain("no text yet");
    expect(screen.getByLabelText("Edit draft text")).toBeTruthy();
  });

  it("switches between versions and deletes one after confirmation", async () => {
    mocked.listDocuments.mockResolvedValue({
      items: [documentSummary({ id: "doc-2", version: 2, is_stale: true, stale_reasons: ["job_changed"] }), documentSummary()],
    });
    mocked.getDocument.mockImplementation(async (_app, id) => documentDetail({ id, version: id === "doc-2" ? 2 : 1 }));
    render(<DocumentPanel applicationId="app-1" />);
    const versions = await screen.findByRole("navigation", { name: "Versions" });
    expect(await screen.findByRole("article", { name: "Cover letter, version 2" })).toBeTruthy();
    expect(within(versions).getByText(/out of date/)).toBeTruthy();

    await userEvent.click(within(versions).getByRole("button", { name: /v1/ }));
    expect(await screen.findByRole("article", { name: "Cover letter, version 1" })).toBeTruthy();
    expect(mocked.getDocument).toHaveBeenLastCalledWith("app-1", "doc-1");

    mocked.deleteDocument.mockResolvedValue(undefined);
    await userEvent.click(screen.getByRole("button", { name: "Delete version 1" }));
    expect(mocked.deleteDocument).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
    expect(mocked.deleteDocument).toHaveBeenCalledWith("app-1", "doc-1");
  });

  it("does not allow deleting a draft that is being written", async () => {
    renderWith(documentDetail({ status: "running", content: null, text: null, generated_text: null }));
    expect(((await screen.findByRole("button", { name: "Delete version 1" })) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows the running draft instead of starting a second one", async () => {
    renderWith();
    await screen.findByRole("article");
    mocked.requestDocument.mockResolvedValue({ document: documentDetail({ status: "running" }), created: false, mode: "celery" });
    await userEvent.click(screen.getByRole("button", { name: /Write a new version/ }));
    expect(await screen.findByText(/already being written, so it is shown instead/)).toBeTruthy();
  });

  it("checks focus skills and shows the server's reason for refusing", async () => {
    render(<DocumentPanel applicationId="app-1" />);
    const skills = await screen.findByLabelText("Skills to emphasise (optional)");
    await userEvent.type(skills, "a, b, c, d, e, f");
    await userEvent.click(screen.getByRole("button", { name: /Write cover letter/ }));
    expect(screen.getByText("Choose at most 5 skills to emphasise.")).toBeTruthy();
    expect(mocked.requestDocument).not.toHaveBeenCalled();

    await userEvent.clear(skills);
    await userEvent.type(skills, "COBOL");
    mocked.requestDocument.mockRejectedValue(new ApiError(422, "“COBOL” is not a skill in your profile, so it cannot be emphasised."));
    await userEvent.click(screen.getByRole("button", { name: /Write cover letter/ }));
    expect((await screen.findByRole("alert")).textContent).toContain("not a skill in your profile");
  });

  it("moves between tabs with the keyboard and adapts the options", async () => {
    render(<DocumentPanel applicationId="app-1" />);
    const coverTab = screen.getByRole("tab", { name: "Cover letter" });
    expect(coverTab.getAttribute("aria-selected")).toBe("true");
    coverTab.focus();
    await userEvent.keyboard("{ArrowRight}");
    const linkedin = screen.getByRole("tab", { name: "LinkedIn" });
    expect(linkedin.getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(linkedin);
    expect(await screen.findByText(/300 characters at most/)).toBeTruthy();
    expect(screen.queryByLabelText("Length")).toBeNull();
    expect(mocked.listDocuments).toHaveBeenLastCalledWith("app-1", "outreach_linkedin");

    await userEvent.keyboard("{End}");
    expect(screen.getByRole("tab", { name: "Interview prep" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.queryByLabelText("Tone")).toBeNull();
    expect(screen.queryByLabelText("Recipient's name (optional)")).toBeNull();
    expect(screen.getByRole("button", { name: /Write interview preparation/ })).toBeTruthy();
  });

  it("renders interview questions, quoted answer points and gaps", async () => {
    mocked.listDocuments.mockImplementation(async (_app, kind) =>
      kind === "interview_prep" ? { items: [documentSummary({ kind: "interview_prep", method: "rules" })] } : { items: [] },
    );
    mocked.getDocument.mockResolvedValue(documentDetail({
      kind: "interview_prep",
      method: "rules",
      content: {
        questions: [
          { question: "Tell us about a time you used PyTorch.", category: "technical", requirement: "PyTorch", answer_points: [{ text: "Trained and deployed PyTorch computer vision models serving 3 million predictions per day", fact_ids: ["role-1-b1"], flags: [] }] },
          { question: "Tell me about a time you disagreed with a colleague.", category: "behavioral", requirement: null, answer_points: [] },
        ],
        gaps: [{ requirement: "JAX", question: "This role uses JAX. What is your experience with it?", advice: "Your profile does not show JAX. Say so honestly." }],
      },
      text: "Interview preparation…",
      validation: { accepted: 0, rejected: 0, reasons: {}, needs_input: false, ai_unavailable: "llm_not_configured" },
    }));
    render(<DocumentPanel applicationId="app-1" />);
    await userEvent.click(screen.getByRole("tab", { name: "Interview prep" }));
    const draft = await screen.findByRole("article", { name: "Interview preparation, version 1" });
    expect(within(draft).getByText("Technical questions")).toBeTruthy();
    expect(within(draft).getByText("Behavioural (HR) questions")).toBeTruthy();
    expect(within(draft).getByText("From the job: PyTorch")).toBeTruthy();
    expect(within(draft).getByText(/No matching experience in your profile/)).toBeTruthy();
    expect(within(draft).getByText("Gaps to prepare for")).toBeTruthy();
    expect(within(draft).getByText(/Say so honestly/)).toBeTruthy();
    expect(within(draft).getByText(/Written with rule-based questions/)).toBeTruthy();
    expect(within(draft).getByText("Rule-based")).toBeTruthy();
  });

  it("warns when an edited LinkedIn note is over the limit", async () => {
    mocked.listDocuments.mockResolvedValue({ items: [documentSummary({ kind: "outreach_linkedin" })] });
    mocked.getDocument.mockResolvedValue(documentDetail({ kind: "outreach_linkedin", text: "Hi Jordan, short note.", content: { sentences: [] } }));
    render(<DocumentPanel applicationId="app-1" />);
    await userEvent.click(screen.getByRole("tab", { name: "LinkedIn" }));
    await userEvent.click(await screen.findByRole("button", { name: /^Edit$/ }));
    await userEvent.click(screen.getByLabelText("Edit draft text"));
    await userEvent.paste("x".repeat(300));
    expect(screen.getByText(/limited to 300 characters/)).toBeTruthy();
  });
});
