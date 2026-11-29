import type { ReactNode } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { ShieldX } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { EmptyState } from '@/components/ui';
import { FullPageStatus } from '../layout/FullPageStatus';
import { useAuth } from './AuthProvider';

/**
 * Only same-app paths are allowed as a post-login destination: must start with a single "/"
 * and contain no backslash or scheme (guards against open redirects such as "//evil" or "/\evil").
 */
export function safeNextPath(raw: string | null | undefined): string {
  if (!raw) return '/';
  if (!raw.startsWith('/') || raw.startsWith('//') || raw.includes('\\') || /^\/[a-z][a-z0-9+.-]*:/i.test(raw)) return '/';
  if (raw.startsWith('/login')) return '/';
  return raw;
}

/** Wraps all signed-in routes. */
export function RequireAuth() {
  const { status } = useAuth();
  const location = useLocation();
  if (status === 'loading') return <FullPageStatus kind="loading" />;
  if (status === 'unreachable') return <FullPageStatus kind="unreachable" />;
  if (status === 'anonymous') {
    const next = `${location.pathname}${location.search}`;
    const search = next && next !== '/' ? `?next=${encodeURIComponent(next)}` : '';
    return <Navigate to={`/login${search}`} replace />;
  }
  return <Outlet />;
}

export function Forbidden() {
  const { t } = useTranslation();
  return <EmptyState icon={<ShieldX />} title={t('common:forbidden.title')} description={t('common:forbidden.body')} />;
}

/** Renders children only when the user has at least one of the permissions. */
export function RequirePermission({ anyOf, children }: { anyOf: readonly string[]; children: ReactNode }) {
  const { canAny } = useAuth();
  if (!canAny(anyOf)) return <Forbidden />;
  return <>{children}</>;
}
