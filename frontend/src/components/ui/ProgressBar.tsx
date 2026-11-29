import type { ReactNode } from 'react';
import { useFormat } from '@/app/i18n/format';
import { cn } from './cn';

export interface ProgressBarProps {
  /** 0..1. Omit (or null) for an indeterminate bar. */
  value?: number | null;
  label?: ReactNode;
  showValue?: boolean;
  tone?: 'primary' | 'success' | 'warning' | 'danger';
  size?: 'sm' | 'md';
  className?: string;
  /** Accessible name when no visible label is given. */
  ariaLabel?: string;
}

const fills = { primary: 'bg-primary', success: 'bg-success', warning: 'bg-warning', danger: 'bg-danger' };
const tracks = { primary: 'bg-primary-soft', success: 'bg-success-soft', warning: 'bg-warning-soft', danger: 'bg-danger-soft' };

export function ProgressBar({ value, label, showValue = true, tone = 'primary', size = 'md', className, ariaLabel }: ProgressBarProps) {
  const f = useFormat();
  const indeterminate = value == null;
  const ratio = indeterminate ? 0 : Math.min(1, Math.max(0, value));
  return (
    <div className={cn('flex flex-col gap-1.5', className)}>
      {(label || (showValue && !indeterminate)) && (
        <div className="flex items-center justify-between gap-2 text-sm">
          {label && <span className="text-fg-muted">{label}</span>}
          {showValue && !indeterminate && <span className="num font-medium text-fg">{f.percent(ratio)}</span>}
        </div>
      )}
      <div
        role="progressbar"
        aria-label={ariaLabel}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={indeterminate ? undefined : Math.round(ratio * 100)}
        className={cn('relative w-full overflow-hidden rounded-full', tracks[tone], size === 'md' ? 'h-2' : 'h-1.5')}
      >
        {indeterminate ? (
          <div className={cn('absolute inset-y-0 start-0 w-2/5 rounded-full animate-indeterminate', fills[tone])} />
        ) : (
          <div className={cn('h-full rounded-full transition-[width] duration-300', fills[tone])} style={{ width: `${ratio * 100}%` }} />
        )}
      </div>
    </div>
  );
}
