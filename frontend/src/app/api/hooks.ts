import { useQuery } from '@tanstack/react-query';
import { apiClient } from '../apiClient';
import type { AiStatus, AiTask, Dashboard, ModuleInfo, PlatformInfo } from './types';

/** Query keys for core platform data. Modules define their own keys under [moduleKey, ...]. */
export const platformKeys = {
  me: ['auth', 'me'] as const,
  info: ['platform', 'info'] as const,
  modules: ['platform', 'modules'] as const,
  dashboard: ['platform', 'dashboard'] as const,
  aiStatus: ['ai', 'status'] as const,
  aiTasks: ['ai', 'tasks'] as const,
};

export function usePlatformInfo() {
  return useQuery({
    queryKey: platformKeys.info,
    queryFn: () => apiClient.get<PlatformInfo>('/platform/info'),
    staleTime: Infinity,
    meta: { silentError: true },
  });
}

/** Module status from the API. Drives greyed-out nav items and dashboard cards. */
export function usePlatformModules(enabled = true) {
  return useQuery({
    queryKey: platformKeys.modules,
    queryFn: () => apiClient.get<ModuleInfo[]>('/platform/modules'),
    enabled,
    staleTime: 60_000,
    refetchInterval: 120_000,
    meta: { silentError: true },
  });
}

export function useDashboard() {
  return useQuery({
    queryKey: platformKeys.dashboard,
    queryFn: () => apiClient.get<Dashboard>('/platform/dashboard'),
    refetchInterval: 60_000,
  });
}

export function useAiStatus(enabled = true) {
  return useQuery({
    queryKey: platformKeys.aiStatus,
    queryFn: () => apiClient.get<AiStatus>('/ai/status'),
    enabled,
    staleTime: 30_000,
    refetchInterval: 60_000,
    meta: { silentError: true },
  });
}

export function useAiTasks(enabled = true) {
  return useQuery({
    queryKey: platformKeys.aiTasks,
    queryFn: () => apiClient.get<AiTask[]>('/ai/tasks'),
    staleTime: 5 * 60_000,
    enabled,
  });
}
