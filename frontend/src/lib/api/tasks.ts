import apiClient from '../api-client';

export type BackendTaskStatus = 'todo' | 'in_progress' | 'done' | 'cancelled' | 'archived';
export type BackendTaskPriority = 'low' | 'medium' | 'high';

export interface BackendTask {
  id: string;
  matter_id: string;
  organisation_id: string;
  assigned_to?: string | null;
  created_by?: string | null;
  title: string;
  notes?: string | null;
  status: BackendTaskStatus;
  priority: BackendTaskPriority;
  due_date?: string | null;
  is_deleted: boolean;
  completed_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface BackendTaskListResponse {
  items: BackendTask[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface TaskUpsertPayload {
  title: string;
  notes?: string;
  priority?: BackendTaskPriority;
  assigned_to?: string;
  due_date?: string;
  status?: BackendTaskStatus;
  // Client-generated key so a retried create request returns the original
  // row instead of creating a duplicate. Create-only, ignored on update.
  idempotency_key?: string;
}

export interface OverdueTask {
  id: string;
  matter_id: string;
  matter_title: string;
  matter_reference_no: string;
  title: string;
  priority: BackendTaskPriority;
  due_date: string;
  assigned_to?: string | null;
}

export interface OverdueTaskListResponse {
  items: OverdueTask[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

// A task plus its parent matter/client labels — same shape as BackendTask
// with the three fields the kanban board needs for card labels already
// joined in server-side, so the board can render in one request instead
// of fetching each matter's tasks separately.
export interface BoardTask extends BackendTask {
  matter_title: string;
  matter_reference_no: string;
  client_name: string;
}

// ── Comments ──────────────────────────────────────────────────────────────────

export interface TaskComment {
  id: string;
  task_id: string;
  matter_id: string;
  author_id: string;
  author_name: string;
  body: string;
  created_at: string;
  updated_at: string;
}

export interface TaskCommentPayload {
  body: string;
}

// ── Document Links ────────────────────────────────────────────────────────────

export interface TaskDocumentLinkPayload {
  document_id: string;
}

// ── Watchers ──────────────────────────────────────────────────────────────────

export interface TaskWatcher {
  user_id: string;
  full_name: string;
  email: string;
  added_at: string;
}

// ── Task CRUD ─────────────────────────────────────────────────────────────────

export async function listMatterTasks(
  matterId: string,
  params: { status?: BackendTaskStatus; page?: number; page_size?: number } = {}
) {
  return apiClient.get<BackendTaskListResponse>(`/matters/${matterId}/tasks`, params);
}

export async function createTask(matterId: string, payload: TaskUpsertPayload) {
  return apiClient.post<BackendTask>(`/matters/${matterId}/tasks`, payload);
}

export async function updateTask(
  matterId: string,
  taskId: string,
  payload: Partial<TaskUpsertPayload>
) {
  return apiClient.patch<BackendTask>(`/matters/${matterId}/tasks/${taskId}`, payload);
}

export async function deleteTask(matterId: string, taskId: string) {
  return apiClient.delete<void>(`/matters/${matterId}/tasks/${taskId}`);
}

export async function listOverdueTasks(params: { page?: number; page_size?: number } = {}) {
  return apiClient.get<OverdueTaskListResponse>('/tasks/overdue', params);
}

// Every task across the org's non-archived matters, in one request — what
// the kanban board renders. Use this instead of calling listMatterTasks
// once per matter: that fan-out opens one DB connection per matter
// simultaneously and can exhaust the backend's connection pool once an
// org has enough matters.
export async function listBoardTasks() {
  return apiClient.get<BoardTask[]>('/tasks/board');
}

// ── Comments ──────────────────────────────────────────────────────────────────

export async function listTaskComments(matterId: string, taskId: string) {
  return apiClient.get<TaskComment[]>(`/matters/${matterId}/tasks/${taskId}/comments`);
}

export async function addTaskComment(
  matterId: string,
  taskId: string,
  payload: TaskCommentPayload
) {
  return apiClient.post<TaskComment>(
    `/matters/${matterId}/tasks/${taskId}/comments`,
    payload
  );
}

export async function deleteTaskComment(
  matterId: string,
  taskId: string,
  commentId: string
) {
  return apiClient.delete<void>(
    `/matters/${matterId}/tasks/${taskId}/comments/${commentId}`
  );
}

// ── Watchers ──────────────────────────────────────────────────────────────────

export async function listTaskWatchers(matterId: string, taskId: string) {
  return apiClient.get<TaskWatcher[]>(`/matters/${matterId}/tasks/${taskId}/watchers`);
}

export async function addTaskWatcher(
  matterId: string,
  taskId: string,
  userId: string
) {
  return apiClient.post<TaskWatcher>(
    `/matters/${matterId}/tasks/${taskId}/watchers`,
    { user_id: userId }
  );
}

export async function removeTaskWatcher(
  matterId: string,
  taskId: string,
  userId: string
) {
  return apiClient.delete<void>(
    `/matters/${matterId}/tasks/${taskId}/watchers/${userId}`
  );
}

// ── Document Links ────────────────────────────────────────────────────────────

export async function listTaskDocumentLinks(matterId: string, taskId: string) {
  return apiClient.get<import('./documents').BackendDocument[]>(
    `/matters/${matterId}/tasks/${taskId}/document-links`
  );
}

export async function addTaskDocumentLink(
  matterId: string,
  taskId: string,
  payload: TaskDocumentLinkPayload
) {
  return apiClient.post<import('./documents').BackendDocument>(
    `/matters/${matterId}/tasks/${taskId}/document-links`,
    payload
  );
}

export async function removeTaskDocumentLink(
  matterId: string,
  taskId: string,
  documentId: string
) {
  return apiClient.delete<void>(
    `/matters/${matterId}/tasks/${taskId}/document-links/${documentId}`
  );
}
