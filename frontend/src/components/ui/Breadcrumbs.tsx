import { Fragment } from 'react';
import { Link } from 'react-router-dom';
import { ChevronRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { cn } from './cn';

export interface Crumb {
  label: string;
  to?: string;
}

export function Breadcrumbs({ items, className }: { items: Crumb[]; className?: string }) {
  const { t } = useTranslation();
  return (
    <nav aria-label={t('ui.breadcrumbs')} className={cn('min-w-0', className)}>
      <ol className="flex min-w-0 items-center gap-1.5 text-sm text-fg-muted">
        {items.map((item, i) => {
          const last = i === items.length - 1;
          return (
            <Fragment key={`${item.label}-${i}`}>
              <li className={cn('min-w-0', !last && 'max-sm:hidden', last ? 'truncate' : 'shrink-0')}>
                {item.to && !last ? (
                  <Link to={item.to} className="rounded-sm hover:text-fg hover:underline underline-offset-4">
                    {item.label}
                  </Link>
                ) : (
                  <span aria-current={last ? 'page' : undefined} className={cn(last && 'font-medium text-fg')}>
                    {item.label}
                  </span>
                )}
              </li>
              {!last && (
                <li aria-hidden className="shrink-0 text-fg-subtle max-sm:hidden">
                  <ChevronRight className="flip-rtl size-3.5" />
                </li>
              )}
            </Fragment>
          );
        })}
      </ol>
    </nav>
  );
}
