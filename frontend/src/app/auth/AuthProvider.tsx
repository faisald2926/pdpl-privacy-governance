import { createContext, useCallback, useContext, useEffect, useMemo, useRef, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { toast } from '@/components/ui/Toast';
import { apiClient, isApiError, setUnauthorizedHandler } from '../apiClient';
import { platformKeys } from '../api/hooks';
import type { Locale, Me, ThemePreference } from '../api/types';
import { useTheme } from '../theme/ThemeProvider';
import { hasAnyPermission, hasPermission } from './permissions';

type AuthStatus = 'loading' | 'authenticated' | 'anonymous' | 'unreachable';

interface AuthContextValue {
  user: Me | null;
  status: AuthStatus;
  can: (permission: string) => boolean;
  canAny: (permissions: readonly string[]) => boolean;
  login: (username: string, password: string) => Promise<Me>;
  logout: () => Promise<void>;
  retry: () => void;
  /** Change language; saved locally and, when signed in, to the profile. */
  setLocale: (locale: Locale) => void;
  /** Change theme; saved locally and, when signed in, to the profile. */
  setThemePreference: (theme: ThemePreference) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

async function fetchMe(): Promise<Me | null> {
  try {
    return await apiClient.get<Me>('/auth/me', { skipAuthRedirect: true });
  } catch (error) {
    if (isApiError(error) && error.status === 401) return null;
    throw error;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const { t, i18n } = useTranslation();
  const { preference, setPreference } = useTheme();
  // Set when the user changes language/theme before signing in, so the profile does not override that choice.
  const touchedBeforeLogin = useRef(false);

  const meQuery = useQuery({
    queryKey: platformKeys.me,
    queryFn: fetchMe,
    staleTime: 5 * 60_000,
    retry: 1,
    meta: { silentError: true },
  });

  const user = meQuery.data ?? null;
  const status: AuthStatus = meQuery.isPending ? 'loading' : meQuery.isError ? 'unreachable' : user ? 'authenticated' : 'anonymous';

  // A 401 anywhere means the session ended: drop cached data; RequireAuth sends the user to /login.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      const hadSession = !!queryClient.getQueryData(platformKeys.me);
      queryClient.setQueryData(platformKeys.me, null);
      if (hadSession) toast.info(t('auth:session_expired'), { id: 'session-expired' });
    });
    return () => setUnauthorizedHandler(null);
  }, [queryClient, t]);

  const savePreference = useCallback(
    (patch: Partial<Pick<Me, 'locale' | 'theme'>>) => {
      const current = queryClient.getQueryData<Me | null>(platformKeys.me);
      if (!current) {
        touchedBeforeLogin.current = true;
        return;
      }
      queryClient.setQueryData<Me | null>(platformKeys.me, { ...current, ...patch });
      apiClient.patch<Me>('/auth/me', patch).catch(() => {
        /* preference is still applied locally; not worth an error toast */
      });
    },
    [queryClient],
  );

  const setLocale = useCallback(
    (locale: Locale) => {
      void i18n.changeLanguage(locale);
      savePreference({ locale });
    },
    [i18n, savePreference],
  );

  const setThemePreference = useCallback(
    (theme: ThemePreference) => {
      setPreference(theme);
      savePreference({ theme });
    },
    [setPreference, savePreference],
  );

  const login = useCallback(
    async (username: string, password: string) => {
      const res = await apiClient.post<{ user: Me }>('/auth/login', { username, password }, { skipAuthRedirect: true });
      const me = res.user;
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== 'auth' });
      if (touchedBeforeLogin.current) {
        // Keep what the user picked on the sign-in screen and store it on the profile.
        const locale: Locale = i18n.language === 'en' ? 'en' : 'ar';
        const patch = { locale, theme: preference };
        queryClient.setQueryData(platformKeys.me, { ...me, ...patch });
        apiClient.patch('/auth/me', patch).catch(() => undefined);
      } else {
        queryClient.setQueryData(platformKeys.me, me);
        if (me.locale && me.locale !== i18n.language) void i18n.changeLanguage(me.locale);
        if (me.theme) setPreference(me.theme);
      }
      touchedBeforeLogin.current = false;
      return me;
    },
    [queryClient, i18n, preference, setPreference],
  );

  const logout = useCallback(async () => {
    try {
      await apiClient.post('/auth/logout', undefined, { skipAuthRedirect: true });
    } finally {
      queryClient.setQueryData(platformKeys.me, null);
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== 'auth' });
    }
  }, [queryClient]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      status,
      can: (p) => hasPermission(user, p),
      canAny: (ps) => hasAnyPermission(user, ps),
      login,
      logout,
      retry: () => void meQuery.refetch(),
      setLocale,
      setThemePreference,
    }),
    [user, status, login, logout, meQuery, setLocale, setThemePreference],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}

/** Permission check for components: `const can = useCan(); can('audit.read')`. */
export function useCan(): (permission: string) => boolean {
  return useAuth().can;
}
