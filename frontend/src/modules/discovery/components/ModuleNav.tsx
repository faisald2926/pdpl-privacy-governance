import { NavLink } from 'react-router-dom';
import { ClipboardCheck, Database, Download, FlaskConical, Gauge, LayoutDashboard, Network, TableProperties, Waypoints } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { cn } from '@/components/ui';

const ITEMS = [
  { to: '', key: 'overview', icon: LayoutDashboard, end: true },
  { to: 'sources', key: 'sources', icon: Database, end: false },
  { to: 'catalog', key: 'catalog', icon: TableProperties, end: false },
  { to: 'map', key: 'map', icon: Waypoints, end: false },
  { to: 'review', key: 'review', icon: ClipboardCheck, end: false },
  { to: 'domains', key: 'domains', icon: Network, end: false },
  { to: 'value', key: 'value', icon: Gauge, end: false },
  { to: 'export', key: 'export', icon: Download, end: false },
  { to: 'evaluation', key: 'evaluation', icon: FlaskConical, end: false },
] as const;

/** The module's own sub-navigation, shared by every Discovery page. */
export function ModuleNav({ badge }: { badge?: { review?: number } }) {
  const { t } = useTranslation('discovery');
  return (
    <nav aria-label={t('subnav.label')} className="no-print mb-6 flex gap-1 overflow-x-auto border-b border-line">
      {ITEMS.map((item) => {
        const Icon = item.icon;
        return (
          <NavLink
            key={item.key}
            to={item.to ? `/m/discovery/${item.to}` : '/m/discovery'}
            end={item.end}
            className={({ isActive }) =>
              cn(
                '-mb-px inline-flex h-10 shrink-0 items-center gap-2 border-b-2 px-3 text-sm font-medium transition-colors [&_svg]:size-4',
                isActive ? 'border-primary text-fg' : 'border-transparent text-fg-muted hover:text-fg',
              )
            }
          >
            <Icon aria-hidden />
            {t(`subnav.${item.key}`)}
            {item.key === 'review' && badge?.review ? (
              <span className="num rounded-sm bg-warning-soft px-1.5 text-xs text-warning-strong">{badge.review}</span>
            ) : null}
          </NavLink>
        );
      })}
    </nav>
  );
}
