import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, Waypoints } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Tooltip, cn } from '@/components/ui';
import type { CatalogLinks } from '../catalogLinks';

/** A catalog element: a link to its catalog entry, or a greyed label that says why not. */
export function CatalogElementLink({
  links,
  elementId,
  children,
  className,
}: {
  links: CatalogLinks;
  elementId: string | null;
  children: ReactNode;
  className?: string;
}) {
  const { t } = useTranslation('risk');
  if (!elementId) return <span className={cn('truncate', className)}>{children}</span>;
  if (!links.enabled) {
    return (
      <Tooltip content={links.reason}>
        <span tabIndex={0} aria-disabled className={cn('nodrag nopan cursor-not-allowed truncate text-fg-subtle', className)}>
          {children}
        </span>
      </Tooltip>
    );
  }
  return (
    <Tooltip content={t('catalog_link.open')}>
      <Link
        to={links.columnUrl(elementId)}
        className={cn('nodrag nopan inline-flex min-w-0 items-center gap-1 text-primary hover:underline', className)}
      >
        <span className="truncate">{children}</span>
        <ArrowUpRight aria-hidden className="flip-rtl size-3 shrink-0" />
      </Link>
    </Tooltip>
  );
}

/** "Show on data map" for a catalog element: an icon link, greyed with the reason when Discovery is unavailable. */
export function DataMapLink({ links, elementId, className }: { links: CatalogLinks; elementId: string | null; className?: string }) {
  const { t } = useTranslation('risk');
  if (!elementId) return null;
  const label = t('catalog_link.show_on_map');
  if (!links.enabled) {
    return (
      <Tooltip content={`${label}: ${links.reason}`}>
        <span tabIndex={0} aria-disabled aria-label={`${label}: ${links.reason}`} className={cn('nodrag nopan inline-grid size-5 cursor-not-allowed place-items-center rounded-sm text-fg-subtle', className)}>
          <Waypoints aria-hidden className="size-3.5" />
        </span>
      </Tooltip>
    );
  }
  return (
    <Tooltip content={label}>
      <Link
        to={links.mapUrl(elementId)}
        aria-label={label}
        className={cn('nodrag nopan inline-grid size-5 place-items-center rounded-sm text-primary hover:bg-primary-soft', className)}
      >
        <Waypoints aria-hidden className="size-3.5" />
      </Link>
    </Tooltip>
  );
}
