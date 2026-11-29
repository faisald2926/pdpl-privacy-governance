import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query';
import { toast } from '@/components/ui/Toast';
import { isApiError } from './apiClient';
import i18n, { translateApiKey } from './i18n';

declare module '@tanstack/react-query' {
  interface Register {
    queryMeta: { silentError?: boolean };
    mutationMeta: { silentError?: boolean };
  }
}

/** Shows a translated toast for an API error (errors.<code>), de-duplicated by code. */
export function notifyError(error: unknown): void {
  if (error instanceof DOMException && error.name === 'AbortError') return;
  if (isApiError(error)) {
    if (error.status === 401) return; // handled by the auth layer (redirect to login)
    toast.error(translateApiKey(error.messageKey, error.params), { id: `api-error:${error.code}` });
    return;
  }
  toast.error(i18n.t('errors:unknown'), { id: 'api-error:unknown' });
}

export const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error, query) => {
      if (query.meta?.silentError) return;
      // Only toast when there is no data on screen yet; background refetch failures stay quiet.
      if (query.state.data === undefined) notifyError(error);
    },
  }),
  mutationCache: new MutationCache({
    onError: (error, _vars, _ctx, mutation) => {
      if (mutation.meta?.silentError) return;
      notifyError(error);
    },
  }),
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      retry: (failureCount, error) => {
        if (isApiError(error) && error.status >= 400 && error.status < 500) return false;
        return failureCount < 2;
      },
    },
    mutations: { retry: false },
  },
});
