import type { ReactNode } from 'react';
import { cn } from './cn';

export interface EmptyStateProps {
  icon?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  compact?: boolean;
  className?: string;
}

/** An empty screen is an invitation to act: say what is missing and offer the next step. */
export function EmptyState({ icon, title, description, action, compact = false, className }: EmptyStateProps) {
  return (
    <div className={cn('flex flex-col items-center text-center', compact ? 'gap-2 px-6 py-10' : 'gap-3 px-6 py-16', className)}>
      {icon && (
        <div className="grid size-11 place-items-center rounded-full border border-line bg-surface-2 text-fg-subtle [&_svg]:size-5">
          {icon}
        </div>
      )}
      <div className="max-w-md">
        <p className="text-md font-semibold text-fg">{title}</p>
        {description && <p className="mt-1 text-base text-fg-muted">{description}</p>}
      </div>
      {action && <div className="mt-1 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}
