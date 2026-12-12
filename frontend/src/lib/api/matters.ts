import apiClient from '../api-client';

export type BackendMatterStatus =
  | 'intake'
  | 'open'
  | 'pending'
  | 'in_review'
  | 'closed'
  | 'archived';

export type BackendMatterType =
  | 'advisory'
  | 'litigation'
  | 'compliance'
  | 'drafting'
  | 'transactional'
  | 'corporate'
  | 'property'
  | 'intellectual_property'
  | 'labour'
  | 'adr'
  | 'probate'
  | 'entertainment'
  | 'sports'
  | 'audit';

export interface BackendMatterClient {
  id: string;
  name: string;
  email?: string | null;
}

export interface BackendMatter {
  id: string;
  organisation_id: string;
  client_id: string;
  client?: BackendMatterClient | null;
  assigned_to?: string | null;
  title: string;
  reference_no: string;
  matter_type: BackendMatterType;
  status: BackendMatterStatus;
  description?: string | null;
  suit_no?: string | null;
  court?: string | null;
  court_division?: string | null;
  judge?: string | null;
  opposing_party?: string | null;
  opposing_counsel?: string | null;
  drive_folder_url?: string | null;
  drive_folder_id?: string | null;
  opened_at: string;
  target_close_at?: string | null;
  closed_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface BackendMatterListResponse {
  items: BackendMatter[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface MatterListParams {
  status?: BackendMatterStatus;
  client_id?: string;
  assigned_to?: string;
  search?: string;
  page?: number;
  page_size?: number;
}

export interface MatterUpsertPayload {
  title: string;
  client_id: string;
  matter_type: BackendMatterType;
  description?: string;
  assigned_to?: string;
  target_close_at?: string;
  suit_no?: string;
  court?: string;
  court_division?: string;
  judge?: string;
  opposing_party?: string;
  opposing_counsel?: string;
  // Edit-only: firms may keep their own file numbers.
  reference_no?: string;
  // Client-generated key so a retried create request returns the original
  // row instead of creating a duplicate. Create-only, ignored on update.
  idempotency_key?: string;
}

export async function listMatters(params: MatterListParams = {}) {
  return apiClient.get<BackendMatterListResponse>(
    '/matters/',
    params as Record<string, string | number | boolean | undefined>
  );
}

export async function getMatter(matterId: string) {
  return apiClient.get<BackendMatter>(`/matters/${matterId}`);
}

export async function createMatter(payload: MatterUpsertPayload) {
  return apiClient.post<BackendMatter>('/matters/', payload);
}

export async function updateMatter(matterId: string, payload: Partial<MatterUpsertPayload>) {
  return apiClient.patch<BackendMatter>(`/matters/${matterId}`, payload);
}

export async function changeMatterStatus(
  matterId: string,
  payload: { status: BackendMatterStatus; reason?: string }
) {
  return apiClient.patch<BackendMatter>(`/matters/${matterId}/status`, payload);
}

// ── Drive folder linking ──────────────────────────────────────────────────────

export interface DriveFolderInfo {
  folder_id: string;
  folder_name: string;
  folder_url: string;
  file_count: number;
  imported_count: number;
}

export async function linkDriveFolder(
  matterId: string,
  payload: {
    folder_id?: string;
    folder_url?: string;
    import_existing?: boolean;
  }
): Promise<DriveFolderInfo> {
  return apiClient.post<DriveFolderInfo>(`/matters/${matterId}/drive-folder`, payload);
}

export async function syncDriveFolder(
  matterId: string
): Promise<{ file_count: number; imported_count: number }> {
  return apiClient.post<{ file_count: number; imported_count: number }>(
    `/matters/${matterId}/drive-folder/sync`,
    {}
  );
}

export async function createDriveFolder(
  matterId: string
): Promise<DriveFolderInfo> {
  return apiClient.post<DriveFolderInfo>(
    `/matters/${matterId}/drive-folder/create`,
    {}
  );
}
