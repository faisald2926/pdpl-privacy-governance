import type { ReactNode } from 'react';
import { Breadcrumbs, type Crumb } from './Breadcrumbs';
import { cn } from './cn';

export interface PageHeaderProps {
  title: ReactNode;
  description?: ReactNode;
  breadcrumbs?: Crumb[];
  actions?: ReactNode;
  /** Badges or meta shown next to the title (status, version...). */
  meta?: ReactNode;
  icon?: ReactNode;
  /** A short line above the title (the home page shows the tagline here). */
  eyebrow?: ReactNode;
  className?: string;
}

export function PageHeader({ title, description, breadcrumbs, actions, meta, icon, eyebrow, className }: PageHeaderProps) {
  return (
    <header className={cn('flex flex-col gap-3 pb-6', className)}>
      {breadcrumbs && breadcrumbs.length > 0 && <Breadcrumbs items={breadcrumbs} />}
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="flex min-w-0 items-start gap-3">
          {icon && (
            <div className="mt-0.5 grid size-10 shrink-0 place-items-center rounded-lg border border-line bg-surface text-primary [&_svg]:size-5">
              {icon}
            </div>
          )}
          <div className="min-w-0">
            {eyebrow && <div className="mb-2">{eyebrow}</div>}
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <h1 className="text-2xl font-semibold text-fg">{title}</h1>
              {meta}
            </div>
            {description && <p className="mt-1 max-w-3xl text-md text-fg-muted">{description}</p>}
          </div>
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </header>
  );
}
