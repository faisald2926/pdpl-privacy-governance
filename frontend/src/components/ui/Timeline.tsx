import type { ReactNode } from 'react';
import { cn } from './cn';

export interface TimelineItem {
  id: string;
  title: ReactNode;
  description?: ReactNode;
  /** Time or actor line, already formatted. */
  meta?: ReactNode;
  icon?: ReactNode;
  tone?: 'neutral' | 'primary' | 'success' | 'warning' | 'danger' | 'accent' | 'ai';
}

const tones = {
  neutral: 'border-line-strong bg-surface text-fg-muted',
  primary: 'border-primary-line bg-primary-soft text-primary',
  success: 'border-success-line bg-success-soft text-success',
  warning: 'border-warning-line bg-warning-soft text-warning',
  danger: 'border-danger-line bg-danger-soft text-danger',
  accent: 'border-accent-line bg-accent-soft text-accent-strong',
  ai: 'border-ai-line bg-ai-soft text-ai',
};

/** Vertical event list; the rail sits on the logical start side. */
export function Timeline({ items, className }: { items: TimelineItem[]; className?: string }) {
  return (
    <ol className={cn('flex flex-col', className)}>
      {items.map((item, i) => (
        <li key={item.id} className="relative flex gap-3 pb-5 last:pb-0">
          {i < items.length - 1 && <span aria-hidden className="absolute start-[13px] top-8 bottom-0 w-px bg-line" />}
          <span
            className={cn(
              'relative z-[1] grid size-7 shrink-0 place-items-center rounded-full border [&_svg]:size-3.5',
              tones[item.tone ?? 'neutral'],
            )}
          >
            {item.icon ?? <span className="size-1.5 rounded-full bg-current" />}
          </span>
          <div className="min-w-0 flex-1 pt-0.5">
            <p className="text-base text-fg">{item.title}</p>
            {item.description && <p className="mt-0.5 text-sm text-fg-muted">{item.description}</p>}
            {item.meta && <p className="num mt-0.5 text-xs text-fg-subtle">{item.meta}</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}
