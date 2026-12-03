import { apiRequest, uploadForm } from "@/services/apiClient";
import type { ComplaintDetail, ComplaintSummary, SubmitResult } from "@/types";

/** Guest credentials travel only in the Authorization header, never in URLs. */
const guestHeaders = (credential?: string): HeadersInit | undefined =>
  credential ? { Authorization: `Guest ${credential}` } : undefined;

export const complaintsService = {
  submit: (form: FormData, asCitizen: boolean, onProgress?: (fraction: number) => void) =>
    uploadForm<SubmitResult>("/complaints", form, { withToken: asCitizen, onProgress }),
  mine: (page = 1, pageSize = 20) =>
    apiRequest<{ items: ComplaintSummary[]; total: number; page: number; page_size: number }>(`/complaints/mine?page=${page}&page_size=${pageSize}`),
  get: (reference: string, guestCredential?: string) =>
    apiRequest<ComplaintDetail>(`/complaints/${encodeURIComponent(reference)}`, { headers: guestHeaders(guestCredential) }),
  evidenceUrl: (reference: string, evidenceId: string, guestCredential?: string) =>
    apiRequest<{ url: string; expires_in: number }>(
      `/complaints/${encodeURIComponent(reference)}/evidence/${evidenceId}/url`, { headers: guestHeaders(guestCredential) },
    ),
};
