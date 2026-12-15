import { apiRequest } from "@/lib/api-client";
import type {
  ApplicationCreated,
  ApplicationDetail,
  ApplicationInput,
  ApplicationList,
  ApplicationQuery,
  ApplicationUpdate,
  DocumentAccepted,
  DocumentDetail,
  DocumentKind,
  DocumentList,
  DocumentRequestInput,
  ExportFormat,
  StatusChange,
} from "@/types/application";

/** Typed wrappers around /api/v1/applications. Nothing here sends a message or submits an application. */

export const APPLICATIONS_PAGE_SIZE = 20;

const base = (id: string) => `/applications/${encodeURIComponent(id)}`;
const docs = (applicationId: string) => `${base(applicationId)}/documents`;
const doc = (applicationId: string, documentId: string) => `${docs(applicationId)}/${encodeURIComponent(documentId)}`;

export function toApplicationParams(query: ApplicationQuery): URLSearchParams {
  const params = new URLSearchParams({ page_size: String(APPLICATIONS_PAGE_SIZE) });
  for (const status of query.status) params.append("status", status);
  const q = query.q.trim();
  if (q) params.set("q", q);
  if (query.sort !== "updated") params.set("sort", query.sort);
  if (query.page > 1) params.set("page", String(query.page));
  return params;
}

export function listApplications(query: ApplicationQuery): Promise<ApplicationList> {
  return apiRequest<ApplicationList>(`/applications?${toApplicationParams(query).toString()}`);
}

export function createApplication(input: ApplicationInput): Promise<ApplicationCreated> {
  return apiRequest<ApplicationCreated>("/applications", { method: "POST", body: input });
}

export function getApplication(id: string): Promise<ApplicationDetail> {
  return apiRequest<ApplicationDetail>(base(id));
}

export function updateApplication(id: string, changes: ApplicationUpdate): Promise<ApplicationDetail> {
  return apiRequest<ApplicationDetail>(base(id), { method: "PATCH", body: changes });
}

export function changeStatus(id: string, change: StatusChange): Promise<ApplicationDetail> {
  return apiRequest<ApplicationDetail>(`${base(id)}/status`, { method: "POST", body: change });
}

export function deleteApplication(id: string): Promise<void> {
  return apiRequest<void>(base(id), { method: "DELETE" });
}

// --------------------------------------------------------------------------- drafts
export function listDocuments(applicationId: string, kind?: DocumentKind): Promise<DocumentList> {
  const query = kind ? `?kind=${encodeURIComponent(kind)}` : "";
  return apiRequest<DocumentList>(`${docs(applicationId)}${query}`);
}

export function requestDocument(applicationId: string, input: DocumentRequestInput): Promise<DocumentAccepted> {
  return apiRequest<DocumentAccepted>(docs(applicationId), { method: "POST", body: input });
}

export function getDocument(applicationId: string, documentId: string): Promise<DocumentDetail> {
  return apiRequest<DocumentDetail>(doc(applicationId, documentId));
}

/** Saves the user's own text; null discards it and shows the generated text again. */
export function editDocument(applicationId: string, documentId: string, editedText: string | null): Promise<DocumentDetail> {
  return apiRequest<DocumentDetail>(doc(applicationId, documentId), { method: "PATCH", body: { edited_text: editedText } });
}

export function retryDocument(applicationId: string, documentId: string): Promise<DocumentAccepted> {
  return apiRequest<DocumentAccepted>(`${doc(applicationId, documentId)}/retry`, { method: "POST" });
}

export function deleteDocument(applicationId: string, documentId: string): Promise<void> {
  return apiRequest<void>(doc(applicationId, documentId), { method: "DELETE" });
}

/** Same-origin download; the browser sends the session cookie and the server checks ownership. */
export function documentExportUrl(applicationId: string, documentId: string, format: ExportFormat): string {
  return `/api/v1${doc(applicationId, documentId)}/export?format=${format}`;
}
