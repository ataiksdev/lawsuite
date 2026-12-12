import apiClient from '../api-client';
import type { BackendMatterType } from './matters';
import type { ClientType } from './clients';

export type LeadSource = 'linkedin' | 'whatsapp' | 'referral' | 'website' | 'other';
export type LeadStage =
  | 'new'
  | 'contacted'
  | 'consultation_booked'
  | 'proposal_sent'
  | 'won'
  | 'lost';

export interface BackendFollowUp {
  id: string;
  lead_id: string;
  due_on: string; // YYYY-MM-DD
  note: string;
  created_by: string | null;
  completed_at: string | null;
  completed_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface BackendLead {
  id: string;
  organisation_id: string;
  name: string;
  company: string | null;
  email: string | null;
  phone: string | null;
  source: LeadSource;
  referred_by: string | null;
  source_detail: string | null;
  stage: LeadStage;
  lost_reason: string | null;
  matter_type: BackendMatterType | null;
  notes: string | null;
  assigned_to: string | null;
  assignee_name: string | null;
  created_by: string | null;
  next_follow_up_on: string | null;
  client_id: string | null;
  matter_id: string | null;
  converted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface BackendLeadDetail extends BackendLead {
  follow_ups: BackendFollowUp[];
}

export interface BackendLeadListResponse {
  items: BackendLead[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface LeadSummary {
  by_stage: Record<LeadStage, number>;
  by_source: Record<LeadSource, number>;
  overdue_follow_ups: number;
  due_today_follow_ups: number;
}

export interface DueFollowUp extends BackendFollowUp {
  lead_name: string;
  lead_stage: LeadStage;
}

export interface LeadListParams {
  search?: string;
  stage?: LeadStage;
  source?: LeadSource;
  assigned_to?: string;
  include_closed?: boolean;
  due?: 'overdue' | 'today' | 'week';
  page?: number;
  page_size?: number;
}

export interface LeadUpsertPayload {
  name: string;
  company?: string | null;
  email?: string | null;
  phone?: string | null;
  source?: LeadSource;
  referred_by?: string | null;
  source_detail?: string | null;
  stage?: LeadStage;
  lost_reason?: string | null;
  matter_type?: BackendMatterType | null;
  notes?: string | null;
  assigned_to?: string | null;
  // Create only: an optional first follow-up.
  next_follow_up_on?: string | null;
  follow_up_note?: string | null;
  idempotency_key?: string;
}

export interface LeadConvertPayload {
  existing_client_id?: string;
  client?: {
    name?: string;
    email?: string;
    phone?: string;
    address?: string;
    client_type?: ClientType;
  };
  matter?: {
    title?: string;
    matter_type?: BackendMatterType;
    description?: string;
    assigned_to?: string;
  };
}

export interface LeadConvertResponse {
  lead: BackendLead;
  client_id: string;
  matter_id: string;
  matter_reference_no: string;
  client_created: boolean;
}

export async function listLeads(params: LeadListParams = {}) {
  return apiClient.get<BackendLeadListResponse>(
    '/leads/',
    params as Record<string, string | number | boolean | undefined>
  );
}

export async function getLeadSummary() {
  return apiClient.get<LeadSummary>('/leads/summary');
}

export async function listDueFollowUps(withinDays = 0) {
  return apiClient.get<DueFollowUp[]>('/leads/follow-ups/due', { within_days: withinDays });
}

export async function getLead(leadId: string) {
  return apiClient.get<BackendLeadDetail>(`/leads/${leadId}`);
}

export async function createLead(payload: LeadUpsertPayload) {
  return apiClient.post<BackendLeadDetail>('/leads/', payload);
}

export async function updateLead(leadId: string, payload: Partial<LeadUpsertPayload>) {
  return apiClient.patch<BackendLeadDetail>(`/leads/${leadId}`, payload);
}

export async function deleteLead(leadId: string) {
  return apiClient.delete<void>(`/leads/${leadId}`);
}

export async function addFollowUp(leadId: string, payload: { due_on: string; note: string }) {
  return apiClient.post<BackendLeadDetail>(`/leads/${leadId}/follow-ups`, payload);
}

export async function updateFollowUp(
  leadId: string,
  followUpId: string,
  payload: { due_on?: string; note?: string; completed?: boolean }
) {
  return apiClient.patch<BackendLeadDetail>(`/leads/${leadId}/follow-ups/${followUpId}`, payload);
}

export async function deleteFollowUp(leadId: string, followUpId: string) {
  return apiClient.delete<BackendLeadDetail>(`/leads/${leadId}/follow-ups/${followUpId}`);
}

export async function convertLead(leadId: string, payload: LeadConvertPayload = {}) {
  return apiClient.post<LeadConvertResponse>(`/leads/${leadId}/convert`, payload);
}
