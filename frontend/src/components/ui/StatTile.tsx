import type { ReactNode } from 'react';
import { ArrowDownRight, ArrowUpRight } from 'lucide-react';
import { cn } from './cn';
import { Skeleton } from './Skeleton';

export type StatTone = 'neutral' | 'good' | 'warning' | 'danger';

export interface StatTileProps {
  label: ReactNode;
  value: ReactNode;
  unit?: ReactNode;
  tone?: StatTone;
  hint?: ReactNode;
  icon?: ReactNode;
  /** Signed change vs a named period, already formatted (e.g. "+12"). */
  delta?: { value: ReactNode; direction: 'up' | 'down'; good: boolean; label?: ReactNode };
  loading?: boolean;
  /** "plain" has no border: for use inside another card. */
  variant?: 'card' | 'plain';
  className?: string;
}

const toneBar: Record<StatTone, string> = {
  neutral: 'bg-line-strong',
  good: 'bg-success',
  warning: 'bg-warning',
  danger: 'bg-danger',
};

/** KPI tile: label, value, optional unit/delta. Tone is shown by a short bar, never by colouring the number. */
export function StatTile({ label, value, unit, tone = 'neutral', hint, icon, delta, loading, variant = 'card', className }: StatTileProps) {
  return (
    <div
      className={cn(
        'relative flex min-w-0 flex-col gap-1',
        variant === 'card' && 'rounded-xl border border-line bg-surface p-4 shadow-xs',
        className,
      )}
    >
      <div className="flex items-center gap-2 text-sm text-fg-muted">
        <span aria-hidden className={cn('h-3 w-[3px] shrink-0 rounded-full', toneBar[tone])} />
        <span className="truncate">{label}</span>
        {icon && <span className="ms-auto text-fg-subtle [&_svg]:size-4">{icon}</span>}
      </div>
      {loading ? (
        <Skeleton className="mt-1 h-7 w-20" />
      ) : (
        <div className="flex items-baseline gap-1.5">
          <span className="num text-2xl font-semibold text-fg">{value}</span>
          {unit && <span className="text-sm text-fg-muted">{unit}</span>}
        </div>
      )}
      {(delta || hint) && (
        <div className="flex items-center gap-2 text-xs text-fg-muted">
          {delta && (
            <span className={cn('num inline-flex items-center gap-0.5 font-medium', delta.good ? 'text-success-strong' : 'text-danger-strong')}>
              {delta.direction === 'up' ? (
                <ArrowUpRight aria-hidden className="flip-rtl size-3.5" />
              ) : (
                <ArrowDownRight aria-hidden className="flip-rtl size-3.5" />
              )}
              {delta.value}
              {delta.label && <span className="font-normal text-fg-muted">{delta.label}</span>}
            </span>
          )}
          {hint && <span className="truncate">{hint}</span>}
        </div>
      )}
    </div>
  );
}
