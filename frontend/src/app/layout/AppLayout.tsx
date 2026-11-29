import { useEffect, useState } from 'react';
import { Outlet, useLocation, useMatches } from 'react-router-dom';
import { Menu } from 'lucide-react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { Breadcrumbs, Drawer, IconButton, cn, type Crumb } from '@/components/ui';
import { ModuleTopbarActions } from './ModuleTopbarActions';
import { SidebarContent } from './Sidebar';
import { AiStatusChip, LanguageToggle, ThemeToggle, UserMenu } from './TopbarControls';

/** Route `handle` used by the shell: a breadcrumb label for the matched route. */
export interface RouteHandle {
  crumb?: (t: TFunction) => string;
}

const COLLAPSE_KEY = 'mizan.sidebar.collapsed';

function useBreadcrumbs(): Crumb[] {
  const { t } = useTranslation();
  const matches = useMatches();
  const crumbs: Crumb[] = [];
  for (const match of matches) {
    const handle = match.handle as RouteHandle | undefined;
    if (!handle?.crumb) continue;
    const label = handle.crumb(t);
    if (!label) continue;
    const last = crumbs[crumbs.length - 1];
    if (last && last.label === label) continue;
    crumbs.push({ label, to: match.pathname });
  }
  return crumbs;
}

export function AppLayout() {
  const { t } = useTranslation();
  const location = useLocation();
  const crumbs = useBreadcrumbs();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(COLLAPSE_KEY) === '1';
    } catch {
      return false;
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem(COLLAPSE_KEY, collapsed ? '1' : '0');
    } catch {
      /* storage unavailable */
    }
  }, [collapsed]);

  // Close the mobile drawer whenever the route changes.
  useEffect(() => setMobileOpen(false), [location.pathname]);

  return (
    <div className="min-h-dvh bg-canvas">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:start-4 focus:top-3 focus:z-[70] focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:shadow-pop"
      >
        {t('nav.skip_to_content')}
      </a>

      {/* Desktop rail: on the start side (right in Arabic). */}
      <aside
        className={cn(
          'fixed inset-y-0 start-0 z-30 hidden border-e border-line bg-surface transition-[width] duration-200 lg:block',
          collapsed ? 'w-[68px]' : 'w-64',
        )}
      >
        <SidebarContent collapsed={collapsed} onToggleCollapsed={() => setCollapsed((c) => !c)} />
      </aside>

      {/* Mobile: the same navigation in a drawer from the start side. */}
      <Drawer open={mobileOpen} onOpenChange={setMobileOpen} side="start" size="sm" title={t('nav.main')} className="max-w-72" bare>
        <SidebarContent collapsed={false} onNavigate={() => setMobileOpen(false)} />
      </Drawer>

      <div className={cn('flex min-h-dvh flex-col transition-[padding] duration-200', collapsed ? 'lg:ps-[68px]' : 'lg:ps-64')}>
        <header className="sticky top-0 z-20 flex h-16 shrink-0 items-center gap-3 border-b border-line bg-surface px-4 sm:px-6">
          <IconButton className="lg:hidden" label={t('nav.open_menu')} icon={<Menu />} onClick={() => setMobileOpen(true)} />
          <Breadcrumbs items={crumbs} className="flex-1" />
          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <ModuleTopbarActions />
            <AiStatusChip />
            <LanguageToggle />
            <ThemeToggle />
            <span aria-hidden className="mx-1 h-6 w-px bg-line max-sm:hidden" />
            <UserMenu />
          </div>
        </header>
        <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
          <div className="mx-auto w-full max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
