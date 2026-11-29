import type { HTMLAttributes, ReactNode } from 'react';
import { cn } from './cn';

export type BadgeTone =
  | 'neutral'
  | 'primary'
  | 'accent'
  | 'ai'
  | 'success'
  | 'warning'
  | 'danger'
  | 'info'
  | 'sev1'
  | 'sev2'
  | 'sev3';

/**
 * soft = tinted fill; outline = border only; provisional = dashed border, no fill (AI-suggested, unconfirmed).
 * Tones: `ai` (purple) is the one colour for anything AI-suggested; `accent` (teal) is the specialist's decision.
 */
export type BadgeVariant = 'soft' | 'outline' | 'provisional';

const toneClasses: Record<BadgeTone, string> = {
  neutral: 'bg-neutral-soft text-neutral-strong border-neutral-line',
  primary: 'bg-primary-soft text-primary-strong border-primary-line',
  accent: 'bg-accent-soft text-accent-strong border-accent-line',
  ai: 'bg-ai-soft text-ai-strong border-ai-line',
  success: 'bg-success-soft text-success-strong border-success-line',
  warning: 'bg-warning-soft text-warning-strong border-warning-line',
  danger: 'bg-danger-soft text-danger-strong border-danger-line',
  info: 'bg-info-soft text-info-strong border-info-line',
  sev1: 'bg-sev1-soft text-sev1-strong border-sev1-line',
  sev2: 'bg-sev2-soft text-sev2-strong border-sev2-line',
  sev3: 'bg-sev3-soft text-sev3-strong border-sev3-line',
};

const dotClasses: Record<BadgeTone, string> = {
  neutral: 'bg-neutral',
  primary: 'bg-primary',
  accent: 'bg-accent',
  ai: 'bg-ai',
  success: 'bg-success',
  warning: 'bg-warning',
  danger: 'bg-danger',
  info: 'bg-info',
  sev1: 'bg-sev1',
  sev2: 'bg-sev2',
  sev3: 'bg-sev3',
};

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
  variant?: BadgeVariant;
  size?: 'sm' | 'md';
  icon?: ReactNode;
  /** Shows a small status dot before the label. */
  dot?: boolean;
}

export function Badge({ tone = 'neutral', variant = 'soft', size = 'md', icon, dot, className, children, ...rest }: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex max-w-full items-center gap-1.5 rounded-sm border font-medium whitespace-nowrap',
        size === 'md' ? 'h-6 px-2 text-xs' : 'h-5 px-1.5 text-2xs',
        toneClasses[tone],
        variant === 'outline' && 'bg-transparent',
        variant === 'provisional' && 'border-dashed bg-transparent',
        '[&_svg]:size-3.5 [&_svg]:shrink-0',
        className,
      )}
      {...rest}
    >
      {dot && <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', dotClasses[tone])} />}
      {icon}
      <span className="truncate">{children}</span>
    </span>
  );
}

/**
 * Ordinal level indicator (e.g. NDMO level 2 of 4). Encodes order by count, not only colour,
 * so the level reads correctly for colour-blind users and in print.
 */
export function LevelPips({ level, max, className }: { level: number; max: number; className?: string }) {
  return (
    <span aria-hidden className={cn('inline-flex items-end gap-[2px]', className)}>
      {Array.from({ length: max }, (_, i) => (
        <span
          key={i}
          className={cn('w-[3px] rounded-[1px] bg-current', i < level ? 'opacity-100' : 'opacity-25')}
          style={{ height: `${6 + i * 2}px` }}
        />
      ))}
    </span>
  );
}
