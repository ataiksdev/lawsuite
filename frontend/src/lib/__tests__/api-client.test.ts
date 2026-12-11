import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import apiClient, { ApiClientError, NetworkError, PaymentRequiredError, UnauthorizedError } from '@/lib/api-client';

function json(status: number, body: unknown) {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('api client', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock);
    localStorage.clear();
    apiClient.setAccessToken('old-token');
  });

  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  it('calls the same-origin /api proxy with the access token', async () => {
    fetchMock.mockResolvedValueOnce(json(200, { ok: true }));

    await apiClient.get('/matters/', { page_size: 5, status: undefined });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/matters/?page_size=5');
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer old-token');
  });

  it('refreshes once on 401 using the cookie, then retries with the new token', async () => {
    fetchMock
      .mockResolvedValueOnce(json(401, { detail: 'expired' }))
      .mockResolvedValueOnce(json(200, { access_token: 'new-token' }))
      .mockResolvedValueOnce(json(200, { id: 1 }));

    await expect(apiClient.get('/auth/me')).resolves.toEqual({ id: 1 });

    const [refreshUrl, refreshInit] = fetchMock.mock.calls[1];
    expect(refreshUrl).toBe('/api/auth/refresh');
    expect(refreshInit.method).toBe('POST');
    expect(refreshInit.body).toBeUndefined(); // the refresh token only travels as an httpOnly cookie
    expect((fetchMock.mock.calls[2][1].headers as Record<string, string>).Authorization).toBe('Bearer new-token');
    expect(apiClient.getAccessToken()).toBe('new-token');
  });

  it('signs out when the refresh fails', async () => {
    fetchMock.mockResolvedValueOnce(json(401, {})).mockResolvedValueOnce(json(401, {}));

    await expect(apiClient.get('/auth/me')).rejects.toBeInstanceOf(UnauthorizedError);
    expect(apiClient.getAccessToken()).toBeNull();
  });

  it('keeps tokens out of localStorage', async () => {
    fetchMock.mockResolvedValueOnce(json(401, {})).mockResolvedValueOnce(json(200, { access_token: 'secret' }));
    fetchMock.mockResolvedValueOnce(json(200, {}));

    await apiClient.get('/auth/me');

    expect(JSON.stringify({ ...localStorage })).not.toContain('secret');
  });

  it('shows a 503 with a detail as that message, not as a timeout', async () => {
    fetchMock.mockResolvedValueOnce(json(503, { detail: 'Billing plan not configured' }));

    const error = (await apiClient.post('/billing/checkout', {}).catch((e: unknown) => e)) as Error;

    expect(error).toBeInstanceOf(ApiClientError);
    expect(error.message).toBe('Billing plan not configured');
  });

  it('treats a bare 503 on a write as "may have completed"', async () => {
    fetchMock.mockResolvedValueOnce(new Response('', { status: 503 }));

    const error = (await apiClient.post('/invoices', {}).catch((e: unknown) => e)) as Error;

    expect(error).toBeInstanceOf(NetworkError);
    expect(error.message).toMatch(/may have already completed/);
  });

  it('maps 402 to the plan-limit error', async () => {
    fetchMock.mockResolvedValueOnce(json(402, { detail: 'Upgrade to add more matters' }));

    await expect(apiClient.post('/matters/', {})).rejects.toBeInstanceOf(PaymentRequiredError);
  });

  it('joins FastAPI validation errors into one readable message', async () => {
    fetchMock.mockResolvedValueOnce(
      json(422, { detail: [{ loc: ['body', 'email'], msg: 'value is not a valid email address' }] })
    );

    const error = (await apiClient.post('/clients/', {}).catch((e: unknown) => e)) as ApiClientError;

    expect(error.status).toBe(422);
    expect(error.message).toBe('email: value is not a valid email address');
  });
});
