import type { ReactNode } from 'react';
import { Check } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { cn } from './cn';

export interface Step {
  id: string;
  label: ReactNode;
  description?: ReactNode;
}

export interface StepperProps {
  steps: Step[];
  /** Index of the current step (0-based). Steps before it are complete. */
  current: number;
  orientation?: 'horizontal' | 'vertical';
  onStepClick?: (index: number) => void;
  className?: string;
}

/** Ordered progress through a real sequence (numbered on purpose). */
export function Stepper({ steps, current, orientation = 'horizontal', onStepClick, className }: StepperProps) {
  const { t } = useTranslation();
  const f = useFormat();
  const vertical = orientation === 'vertical';
  return (
    <ol className={cn(vertical ? 'flex flex-col' : 'flex items-start', className)}>
      {steps.map((step, i) => {
        const state = i < current ? 'complete' : i === current ? 'current' : 'upcoming';
        const last = i === steps.length - 1;
        const marker = (
          <span
            className={cn(
              'num grid size-7 shrink-0 place-items-center rounded-full border text-sm font-semibold transition-colors',
              state === 'complete' && 'border-primary bg-primary text-on-primary',
              state === 'current' && 'border-primary bg-surface text-primary ring-4 ring-primary-soft',
              state === 'upcoming' && 'border-line-strong bg-surface text-fg-subtle',
            )}
          >
            {state === 'complete' ? <Check aria-hidden className="size-3.5" strokeWidth={3} /> : f.number(i + 1)}
          </span>
        );
        const text = (
          <span className="flex min-w-0 flex-col">
            <span className={cn('text-sm font-medium', state === 'upcoming' ? 'text-fg-muted' : 'text-fg')}>{step.label}</span>
            {step.description && <span className="text-xs text-fg-muted">{step.description}</span>}
            <span className="sr-only">{t(`ui.step_state.${state}`)}</span>
          </span>
        );
        const content = (
          <span className={cn('flex gap-3', vertical ? 'items-start' : 'flex-col items-start sm:flex-row sm:items-center')}>
            {marker}
            {text}
          </span>
        );
        return (
          <li
            key={step.id}
            aria-current={state === 'current' ? 'step' : undefined}
            className={cn('relative', vertical ? 'pb-6 last:pb-0' : 'flex flex-1 items-center gap-3 last:flex-none')}
          >
            {onStepClick && state !== 'upcoming' ? (
              <button type="button" onClick={() => onStepClick(i)} className="rounded-md text-start">
                {content}
              </button>
            ) : (
              content
            )}
            {!last &&
              (vertical ? (
                <span aria-hidden className={cn('absolute start-[13px] top-8 bottom-1 w-px', i < current ? 'bg-primary' : 'bg-line-strong')} />
              ) : (
                <span aria-hidden className={cn('h-px min-w-6 flex-1', i < current ? 'bg-primary' : 'bg-line-strong')} />
              ))}
          </li>
        );
      })}
    </ol>
  );
}
