// ============================================================================
// Lawmate - Authentication Store
// Zustand store with persist middleware for JWT auth state
// ============================================================================

'use client';

import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { toast } from 'sonner';
import apiClient, { UnauthorizedError, ApiClientError } from './api-client';
import type {
  UserResponse,
  OrgResponse,
  RegisterRequest,
} from './types';
import { UserRole } from './types';

interface BackendTokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

// FIX: Backend login now returns mfa_required flag
interface BackendLoginResponse {
  mfa_required: boolean;
  // Present when mfa_required === false
  access_token?: string;
  token_type?: string;
  expires_in?: number;
  // Present when mfa_required === true
  mfa_token?: string;
}

interface BackendAuthUser {
  id: string;
  email: string;
  full_name: string;
  title?: string | null;
  role: string;
  is_active: boolean;
  is_verified: boolean;
  created_at: string;
}

interface BackendAuthOrganisation {
  id: string;
  name: string;
  slug: string;
  plan: 'free' | 'solo' | 'pro' | 'firm' | 'agency';
  is_active: boolean;
  logo_url?: string | null;
  address?: string | null;
  phone?: string | null;
  website?: string | null;
  tin?: string | null;
  vat_reg_no?: string | null;
  timezone?: string | null;
  matter_ref_pattern?: string | null;
  member_count?: number | null;
  created_at: string;
}

interface BackendRegisterResponse {
  user: BackendAuthUser;
  organisation: BackendAuthOrganisation;
  tokens: BackendTokenResponse;
}

// Desktop-only — window.desktopSync only exists inside the Electron shell
// (see frontend/src/lib/desktop-sync.ts), so this is a harmless no-op on
// the hosted cloud site. Lets the desktop app auto-sync right after an
// admin logs in, per the "on login or manual click" trigger design.
function notifyDesktopOfLogin(role: string): void {
  if (typeof window === 'undefined') return;
  (window as unknown as { desktopSync?: { notifyLoggedIn?: (role: string) => void } }).desktopSync?.notifyLoggedIn?.(role);
}

function splitFullName(fullName: string): { firstName: string; lastName: string } {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  return {
    firstName: parts[0] ?? '',
    lastName: parts.slice(1).join(' '),
  };
}

function mapBackendUser(user: BackendAuthUser): UserResponse {
  const { firstName, lastName } = splitFullName(user.full_name);
  return {
    id: user.id,
    email: user.email,
    first_name: firstName,
    last_name: lastName,
    role: user.role as UserRole,
    title: user.title ?? undefined,
    is_active: user.is_active,
    created_at: user.created_at,
  };
}

function mapBackendOrganisation(org: BackendAuthOrganisation): OrgResponse {
  return {
    id: org.id,
    name: org.name,
    slug: org.slug,
    plan: org.plan,
    logo_url: org.logo_url ?? undefined,
    address: org.address ?? undefined,
    phone: org.phone ?? undefined,
    website: org.website ?? undefined,
    tin: org.tin ?? undefined,
    vat_reg_no: org.vat_reg_no ?? undefined,
    timezone: org.timezone ?? undefined,
    matter_ref_pattern: org.matter_ref_pattern ?? undefined,
    member_count: org.member_count ?? undefined,
    created_at: org.created_at,
  };
}

// ============================================================================
// State Interface
// ============================================================================

export interface OrgSummary {
  id: string;
  name: string;
  slug: string;
  plan: string;
  role: string;
  is_current: boolean;
}

interface AuthState {
  user: UserResponse | null;
  organisation: OrgResponse | null;
  myOrgs: OrgSummary[];
  isAuthenticated: boolean;
  isLoading: boolean;
  error: string | null;

  // MFA pending state — set when login requires a second factor
  mfaPending: boolean;
  mfaToken: string | null;

  login: (email: string, password: string) => Promise<{ mfaRequired: boolean }>;
  completeMfaLogin: (code: string) => Promise<void>;
  register: (data: RegisterRequest) => Promise<void>;
  acceptInvite: (token: string, password?: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshAuth: () => Promise<void>;
  loadFromStorage: () => Promise<void>;
  clearError: () => void;
  setUser: (user: UserResponse) => void;
  setOrganisation: (org: OrgResponse) => void;
  loadMyOrgs: () => Promise<void>;
  switchOrg: (orgId: string) => Promise<void>;
}

// ============================================================================
// Store
// ============================================================================

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      // --------------------------------------------------------------------------
      // State
      // --------------------------------------------------------------------------
      user: null,
      organisation: null,
      myOrgs: [],
      isAuthenticated: false,
      isLoading: false,
      error: null,
      mfaPending: false,
      mfaToken: null,

      // --------------------------------------------------------------------------
      // Actions
      // --------------------------------------------------------------------------

      login: async (email: string, password: string) => {
        set({ isLoading: true, error: null });
        try {
          // FIX: Backend now returns { mfa_required, access_token? } or { mfa_required, mfa_token }
          const data = await apiClient.post<BackendLoginResponse>('/auth/login', {
            email,
            password,
          }, { skipAuth: true });

          if (data.mfa_required && data.mfa_token) {
            // Step 1 of MFA login — store the short-lived mfa_token
            set({
              mfaPending: true,
              mfaToken: data.mfa_token,
              isLoading: false,
              error: null,
            });
            return { mfaRequired: true };
          }

          // No MFA — complete login immediately
          if (!data.access_token) {
            throw new Error('Incomplete token response from server');
          }

          apiClient.setAccessToken(data.access_token);
          if (typeof window !== 'undefined') localStorage.removeItem('lawsuite_demo_mode');

          const [user, organisation] = await Promise.all([
            apiClient.get<BackendAuthUser>('/auth/me'),
            apiClient.get<BackendAuthOrganisation>('/auth/organisation'),
          ]);
          const mappedUser = mapBackendUser(user);

          set({
            user: mappedUser,
            organisation: mapBackendOrganisation(organisation),
            isAuthenticated: true,
            isLoading: false,
            error: null,
            mfaPending: false,
            mfaToken: null,
          });

          toast.success(`Welcome back, ${mappedUser.first_name || 'there'}!`);
          void get().loadMyOrgs();
          notifyDesktopOfLogin(mappedUser.role);
          return { mfaRequired: false };
        } catch (error) {
          const message =
            error instanceof ApiClientError
              ? error.detail
              : 'Login failed. Please check your credentials.';
          set({
            isLoading: false,
            error: message,
            user: null,
            organisation: null,
            isAuthenticated: false,
            mfaPending: false,
            mfaToken: null,
          });
          void apiClient.logout();
          toast.error(message);
          throw error;
        }
      },

      completeMfaLogin: async (code: string) => {
        const { mfaToken } = get();
        if (!mfaToken) {
          throw new Error('No MFA token available. Please log in again.');
        }

        set({ isLoading: true, error: null });
        try {
          const data = await apiClient.post<BackendTokenResponse>(
            '/auth/mfa/validate',
            { mfa_token: mfaToken, code },
            { skipAuth: true }
          );

          apiClient.setAccessToken(data.access_token);

          const [user, organisation] = await Promise.all([
            apiClient.get<BackendAuthUser>('/auth/me'),
            apiClient.get<BackendAuthOrganisation>('/auth/organisation'),
          ]);
          const mappedUser = mapBackendUser(user);

          set({
            user: mappedUser,
            organisation: mapBackendOrganisation(organisation),
            isAuthenticated: true,
            isLoading: false,
            error: null,
            mfaPending: false,
            mfaToken: null,
          });

          toast.success(`Welcome back, ${mappedUser.first_name || 'there'}!`);
          void get().loadMyOrgs();
          notifyDesktopOfLogin(mappedUser.role);
        } catch (error) {
          const message =
            error instanceof ApiClientError
              ? error.detail
              : 'Invalid MFA code. Please try again.';
          set({ isLoading: false, error: message });
          toast.error(message);
          throw error;
        }
      },

      register: async (data: RegisterRequest) => {
        set({ isLoading: true, error: null });
        try {
          const response = await apiClient.post<BackendRegisterResponse>('/auth/register', {
            org_name: data.organisation_name,
            full_name: `${data.first_name} ${data.last_name}`.trim(),
            email: data.email,
            password: data.password,
          });

          apiClient.setAccessToken(response.tokens.access_token);

          set({
            user: mapBackendUser(response.user),
            organisation: mapBackendOrganisation(response.organisation),
            isAuthenticated: true,
            isLoading: false,
            error: null,
          });

          toast.success('Account created successfully! Welcome to Lawmate.');
        } catch (error) {
          const message =
            error instanceof ApiClientError
              ? error.detail
              : 'Registration failed. Please try again.';
          set({
            isLoading: false,
            error: message,
          });
          toast.error(message);
          throw error;
        }
      },

      acceptInvite: async (token: string, password?: string) => {
        set({ isLoading: true, error: null });
        try {
          const tokens = await apiClient.post<BackendTokenResponse>(
            '/auth/accept-invite',
            password ? { token, password } : { token },
            { skipAuth: true }
          );

          apiClient.setAccessToken(tokens.access_token);

          const [user, organisation] = await Promise.all([
            apiClient.get<BackendAuthUser>('/auth/me'),
            apiClient.get<BackendAuthOrganisation>('/auth/organisation'),
          ]);

          set({
            user: mapBackendUser(user),
            organisation: mapBackendOrganisation(organisation),
            isAuthenticated: true,
            isLoading: false,
            error: null,
          });

          toast.success('Invitation accepted! Welcome to Lawmate.');
          void get().loadMyOrgs();
        } catch (error) {
          const message =
            error instanceof ApiClientError
              ? error.detail
              : 'Failed to accept invitation. Please try again.';

          set({
            isLoading: false,
            error: message,
            user: null,
            organisation: null,
            isAuthenticated: false,
          });
          void apiClient.logout();
          toast.error(message);
          throw error;
        }
      },

      logout: async () => {
        await apiClient.logout();
        if (typeof window !== 'undefined') localStorage.removeItem('lawsuite_demo_mode');
        set({
          user: null,
          organisation: null,
          myOrgs: [],
          isAuthenticated: false,
          isLoading: false,
          error: null,
          mfaPending: false,
          mfaToken: null,
        });
        toast.success('You have been logged out.');
      },

      refreshAuth: async () => {
        try {
          const token = apiClient.getAccessToken();
          if (!token) {
            set({ isAuthenticated: false, user: null, organisation: null });
            return;
          }

          const [user, organisation] = await Promise.all([
            apiClient.get<BackendAuthUser>('/auth/me'),
            apiClient.get<BackendAuthOrganisation>('/auth/organisation'),
          ]);

          set({
            user: mapBackendUser(user),
            organisation: mapBackendOrganisation(organisation),
            isAuthenticated: true,
          });
        } catch (error) {
          if (error instanceof UnauthorizedError) {
            void apiClient.logout();
            set({
              user: null,
              organisation: null,
              isAuthenticated: false,
            });
          }
        }
      },

      // Called once on app boot (see app/page.tsx). The access token never
      // survives a page reload (it's memory-only) — this silently exchanges
      // the httpOnly refresh cookie for a new one via /auth/refresh, then
      // loads the user/org if that succeeded.
      loadFromStorage: async () => {
        set({ isLoading: true });
        const ok = await apiClient.hydrateSession();
        if (!ok) {
          set({ isAuthenticated: false, user: null, organisation: null, isLoading: false });
          return;
        }
        set({ isAuthenticated: true });
        await get().refreshAuth();
        set({ isLoading: false });
      },

      clearError: () => set({ error: null }),

      setUser: (user: UserResponse) => set({ user }),

      setOrganisation: (org: OrgResponse) => set({ organisation: org }),

      loadMyOrgs: async () => {
        try {
          const orgs = await apiClient.get<OrgSummary[]>('/auth/my-orgs');
          set({ myOrgs: orgs });
        } catch {
          // Non-critical — silently ignore
        }
      },

      switchOrg: async (orgId: string) => {
        set({ isLoading: true, error: null });
        try {
          const tokens = await apiClient.post<BackendTokenResponse>('/auth/switch-org', { org_id: orgId });
          apiClient.setAccessToken(tokens.access_token);

          const [user, organisation, orgs] = await Promise.all([
            apiClient.get<BackendAuthUser>('/auth/me'),
            apiClient.get<BackendAuthOrganisation>('/auth/organisation'),
            apiClient.get<OrgSummary[]>('/auth/my-orgs'),
          ]);

          const mappedUser = mapBackendUser(user);
          set({
            user: mappedUser,
            organisation: mapBackendOrganisation(organisation),
            myOrgs: orgs,
            isAuthenticated: true,
            isLoading: false,
            error: null,
          });

          toast.success(`Switched to ${organisation.name}`);
        } catch (error) {
          const message =
            error instanceof ApiClientError ? error.detail : 'Failed to switch organisation.';
          set({ isLoading: false, error: message });
          toast.error(message);
          throw error;
        }
      },
    }),
    {
      name: 'lawsuite-auth',
      partialize: (state) => ({
        user: state.user,
        organisation: state.organisation,
        isAuthenticated: state.isAuthenticated,
        // Don't persist mfa state — it's short-lived
      }),
    }
  )
);

export default useAuthStore;
