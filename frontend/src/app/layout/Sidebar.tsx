import type { ReactNode } from 'react';
import { Link, NavLink } from 'react-router-dom';
import {
  Blocks,
  LayoutDashboard,
  ListChecks,
  Lock,
  MessageSquareText,
  PanelLeftClose,
  PanelLeftOpen,
  Plug,
  ScrollText,
  Settings,
  ShieldCheck,
  TriangleAlert,
  Users,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Skeleton, Tooltip, cn } from '@/components/ui';
import { useAuth } from '../auth/AuthProvider';
import { PERMISSIONS } from '../auth/permissions';
import { moduleBasePath, type ResolvedModule } from '../modules';
import { useModuleName, useModuleReason, useResolvedModules } from '../useModules';
import { Logo } from './Logo';

interface AdminLink {
  to: string;
  labelKey: string;
  icon: ReactNode;
  permission: string;
}

export const ADMIN_LINKS: AdminLink[] = [
  { to: '/admin/users', labelKey: 'nav.users', icon: <Users />, permission: PERMISSIONS.usersManage },
  { to: '/admin/roles', labelKey: 'nav.roles', icon: <ShieldCheck />, permission: PERMISSIONS.rolesManage },
  { to: '/admin/modules', labelKey: 'nav.modules_admin', icon: <Blocks />, permission: PERMISSIONS.modulesManage },
  { to: '/admin/audit', labelKey: 'nav.audit', icon: <ScrollText />, permission: PERMISSIONS.auditRead },
  { to: '/admin/jobs', labelKey: 'nav.jobs', icon: <ListChecks />, permission: PERMISSIONS.jobsRead },
  { to: '/admin/settings', labelKey: 'nav.settings', icon: <Settings />, permission: PERMISSIONS.settingsManage },
];

const itemBase =
  'group relative flex h-9 items-center gap-3 rounded-md px-2.5 text-base transition-colors [&>svg]:size-[18px] [&>svg]:shrink-0';
// Active state is styled from aria-current (set by NavLink), so className stays a plain string.
// That matters because Tooltip's Slot merges className as a string and cannot call a function.
// The indicator bar is the signature teal; the label stays in the strong text colour.
const activeClasses =
  'aria-[current=page]:bg-accent-soft aria-[current=page]:font-medium aria-[current=page]:text-fg aria-[current=page]:[&>svg]:text-accent-strong ' +
  "aria-[current=page]:before:absolute aria-[current=page]:before:inset-y-2 aria-[current=page]:before:-start-3 aria-[current=page]:before:w-[3px] aria-[current=page]:before:rounded-full aria-[current=page]:before:bg-accent aria-[current=page]:before:content-['']";

function navClasses(muted = false) {
  return cn(itemBase, muted ? 'text-fg-subtle hover:bg-surface-3' : 'text-fg-muted hover:bg-surface-3 hover:text-fg', activeClasses);
}

function SidebarLink({ to, icon, label, collapsed, end, onNavigate }: { to: string; icon: ReactNode; label: string; collapsed: boolean; end?: boolean; onNavigate?: () => void }) {
  return (
    <Tooltip content={label} placement="end" disabled={!collapsed}>
      <NavLink to={to} end={end} onClick={onNavigate} aria-label={collapsed ? label : undefined} className={cn(navClasses(), collapsed && 'justify-center px-0')}>
        {icon}
        {!collapsed && <span className="truncate">{label}</span>}
      </NavLink>
    </Tooltip>
  );
}

function ModuleNavItem({ module, collapsed, onNavigate }: { module: ResolvedModule; collapsed: boolean; onNavigate?: () => void }) {
  const { t } = useTranslation();
  const name = useModuleName()(module);
  const reason = useModuleReason()(module);
  const Icon = module.manifest.icon;
  const status = module.status;
  const tooltip =
    status === 'ready' ? (collapsed ? name : null) : (
      <span className="flex flex-col gap-0.5">
        <span className="font-semibold">{name}</span>
        <span className="opacity-80">{t(`labels:module_status.${status}`)}</span>
        <span>{reason}</span>
      </span>
    );

  const trailing =
    status === 'needs_setup' ? (
      <Plug aria-hidden className="ms-auto size-3.5 text-fg-subtle" />
    ) : status === 'disabled' ? (
      <Lock aria-hidden className="ms-auto size-3.5 text-fg-subtle" />
    ) : status === 'degraded' ? (
      <TriangleAlert aria-hidden className="ms-auto size-3.5 text-warning" />
    ) : null;

  const srStatus = status !== 'ready' ? <span className="sr-only">({t(`labels:module_status.${status}`)}: {reason})</span> : null;

  if (status === 'disabled') {
    // Disabled modules are visible (so users know they exist) but not clickable.
    return (
      <Tooltip content={tooltip} placement="end">
        <span role="link" aria-disabled="true" tabIndex={0} className={cn(itemBase, 'cursor-not-allowed text-fg-subtle opacity-70', collapsed && 'justify-center px-0')}>
          <Icon aria-hidden />
          {!collapsed && <span className="truncate">{name}</span>}
          {!collapsed && trailing}
          {srStatus}
        </span>
      </Tooltip>
    );
  }

  return (
    <Tooltip content={tooltip} placement="end" disabled={!tooltip}>
      <NavLink
        to={moduleBasePath(module.key)}
        onClick={onNavigate}
        className={cn(navClasses(status === 'needs_setup' || status === 'unknown'), collapsed && 'justify-center px-0')}
      >
        <Icon aria-hidden />
        {!collapsed && <span className="truncate">{name}</span>}
        {!collapsed && trailing}
        {collapsed && status !== 'ready' && (
          <span aria-hidden className={cn('absolute end-1.5 top-1.5 size-1.5 rounded-full', status === 'degraded' ? 'bg-warning' : 'bg-fg-subtle')} />
        )}
        {srStatus}
      </NavLink>
    </Tooltip>
  );
}

function SectionLabel({ children, collapsed }: { children: ReactNode; collapsed: boolean }) {
  if (collapsed) return <div aria-hidden className="mx-3 my-3 h-px bg-line" />;
  return <p className="px-2.5 pt-5 pb-1.5 text-xs font-medium text-fg-subtle">{children}</p>;
}

export interface SidebarContentProps {
  collapsed: boolean;
  onToggleCollapsed?: () => void;
  onNavigate?: () => void;
}

/** Shared by the desktop rail and the mobile drawer. */
export function SidebarContent({ collapsed, onToggleCollapsed, onNavigate }: SidebarContentProps) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const { modules, isLoading } = useResolvedModules();
  const adminLinks = ADMIN_LINKS.filter((l) => can(l.permission));

  return (
    <div className="flex h-full flex-col">
      {/* The brand area: navy in both themes, with the teal mark. */}
      <div className={cn('flex h-16 shrink-0 items-center overflow-hidden bg-brand', collapsed ? 'justify-center px-2' : 'px-4')}>
        <Link to="/" onClick={onNavigate} className="min-w-0 rounded-md focus-visible:outline-brand-accent-fg" aria-label={t('nav.home')}>
          <Logo variant={collapsed ? 'mark' : 'full'} inverse descriptor />
        </Link>
      </div>

      <nav aria-label={t('nav.main')} className={cn('flex-1 overflow-y-auto py-3', collapsed ? 'px-2' : 'px-3')}>
        <SidebarLink to="/" end icon={<LayoutDashboard aria-hidden />} label={t('nav.dashboard')} collapsed={collapsed} onNavigate={onNavigate} />
        <SidebarLink to="/notes" icon={<MessageSquareText aria-hidden />} label={t('notes:nav.label')} collapsed={collapsed} onNavigate={onNavigate} />

        <SectionLabel collapsed={collapsed}>{t('nav.modules')}</SectionLabel>
        <div className="flex flex-col gap-0.5">
          {isLoading
            ? Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="mx-1 my-1 h-7" />)
            : modules.map((m) => <ModuleNavItem key={m.key} module={m} collapsed={collapsed} onNavigate={onNavigate} />)}
          {!isLoading && modules.length === 0 && !collapsed && <p className="px-2.5 py-1 text-sm text-fg-subtle">{t('nav.no_modules')}</p>}
        </div>

        {adminLinks.length > 0 && (
          <>
            <SectionLabel collapsed={collapsed}>{t('nav.admin')}</SectionLabel>
            <div className="flex flex-col gap-0.5">
              {adminLinks.map((l) => (
                <SidebarLink key={l.to} to={l.to} icon={l.icon} label={t(l.labelKey)} collapsed={collapsed} onNavigate={onNavigate} />
              ))}
            </div>
          </>
        )}
      </nav>

      {onToggleCollapsed && (
        <div className={cn('shrink-0 border-t border-line p-2', collapsed ? 'flex justify-center' : '')}>
          <button
            type="button"
            onClick={onToggleCollapsed}
            aria-expanded={!collapsed}
            aria-label={collapsed ? t('nav.expand') : t('nav.collapse')}
            className={cn(itemBase, 'w-full text-fg-muted hover:bg-surface-3 hover:text-fg', collapsed && 'justify-center px-0')}
          >
            {collapsed ? <PanelLeftOpen aria-hidden className="flip-rtl" /> : <PanelLeftClose aria-hidden className="flip-rtl" />}
            {!collapsed && <span>{t('nav.collapse')}</span>}
          </button>
        </div>
      )}
    </div>
  );
}
