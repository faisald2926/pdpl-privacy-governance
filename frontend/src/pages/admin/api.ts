import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient, type QueryParams } from '@/app/apiClient';
import { platformKeys } from '@/app/api/hooks';
import type {
  AuditItem,
  AuditVerify,
  Job,
  ModuleInfo,
  Page,
  Permission,
  PlatformSettings,
  Role,
  User,
} from '@/app/api/types';

/** TanStack Query hooks for the admin endpoints in docs/api-platform.md. */
export const adminKeys = {
  users: (params: QueryParams) => ['admin', 'users', params] as const,
  roles: ['admin', 'roles'] as const,
  permissions: ['admin', 'permissions'] as const,
  audit: (params: QueryParams) => ['audit', 'list', params] as const,
  auditVerify: ['audit', 'verify'] as const,
  jobs: (params: QueryParams) => ['jobs', 'list', params] as const,
  settings: ['platform', 'settings'] as const,
};

// Users ---------------------------------------------------------------------

export function useUsers(params: { q?: string; page: number; page_size: number }) {
  return useQuery({
    queryKey: adminKeys.users(params),
    queryFn: () => apiClient.get<Page<User>>('/admin/users', { query: params }),
    placeholderData: keepPreviousData,
  });
}

export interface UserCreate {
  username: string;
  display_name: string;
  email?: string | null;
  roles: string[];
  password: string;
}
export type UserUpdate = Partial<Pick<User, 'display_name' | 'email' | 'roles' | 'is_active'>>;

export function useCreateUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: UserCreate) => apiClient.post<User>('/admin/users', body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'users'] }),
  });
}

export function useUpdateUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: UserUpdate }) => apiClient.patch<User>(`/admin/users/${encodeURIComponent(id)}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'users'] }),
  });
}

export function useResetPassword() {
  return useMutation({
    mutationFn: (id: string) => apiClient.post<{ temporary_password: string }>(`/admin/users/${encodeURIComponent(id)}/reset-password`),
  });
}

// Roles & permissions -------------------------------------------------------

export function useRoles(enabled = true) {
  return useQuery({ queryKey: adminKeys.roles, queryFn: () => apiClient.get<Role[]>('/admin/roles'), enabled });
}

export function usePermissions() {
  return useQuery({ queryKey: adminKeys.permissions, queryFn: () => apiClient.get<Permission[]>('/admin/permissions'), staleTime: 5 * 60_000 });
}

export function useSetRolePermissions() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ key, permissions }: { key: string; permissions: string[] }) =>
      apiClient.put<Role>(`/admin/roles/${encodeURIComponent(key)}/permissions`, { permissions }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: adminKeys.roles });
      void qc.invalidateQueries({ queryKey: platformKeys.me });
    },
  });
}

// Modules -------------------------------------------------------------------

export function useSetModuleEnabled() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ key, enabled }: { key: string; enabled: boolean }) =>
      apiClient.patch<ModuleInfo>(`/platform/modules/${encodeURIComponent(key)}`, { enabled }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: platformKeys.modules });
      void qc.invalidateQueries({ queryKey: platformKeys.dashboard });
    },
  });
}

// Audit ---------------------------------------------------------------------

export interface AuditFilters {
  actor?: string;
  action?: string;
  entity_type?: string;
  module?: string;
  date_from?: string;
  date_to?: string;
  page: number;
  page_size: number;
}

export function useAudit(filters: AuditFilters) {
  return useQuery({
    queryKey: adminKeys.audit({ ...filters }),
    queryFn: () => apiClient.get<Page<AuditItem>>('/audit', { query: { ...filters } }),
    placeholderData: keepPreviousData,
  });
}

export function useAuditVerify(enabled = true) {
  return useQuery({
    queryKey: adminKeys.auditVerify,
    queryFn: () => apiClient.get<AuditVerify>('/audit/verify'),
    enabled,
    staleTime: 60_000,
    meta: { silentError: true },
  });
}

// Jobs ----------------------------------------------------------------------

export function useJobs(params: { kind?: string; status?: string; page: number }) {
  return useQuery({
    queryKey: adminKeys.jobs(params),
    queryFn: () => apiClient.get<Page<Job>>('/jobs', { query: params }),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
}

// Settings ------------------------------------------------------------------

export function useSettings(enabled = true) {
  return useQuery({
    queryKey: adminKeys.settings,
    queryFn: () => apiClient.get<PlatformSettings>('/platform/settings'),
    enabled,
    meta: { silentError: true },
  });
}

export function useSaveSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PlatformSettings) => apiClient.put<PlatformSettings>('/platform/settings', body),
    onSuccess: (data) => {
      qc.setQueryData(adminKeys.settings, data);
      void qc.invalidateQueries({ queryKey: platformKeys.aiStatus });
    },
  });
}
