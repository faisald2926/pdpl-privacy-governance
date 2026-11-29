import { useRef, type KeyboardEvent, type ReactNode } from 'react';
import { useDirection } from '@radix-ui/react-direction';
import { ChevronRight } from 'lucide-react';
import { cn } from '@/components/ui';

/*
 * A linear pipeline of stages (data flowing from one system to the next), each one selectable to show its
 * explanation in a panel the caller renders. It follows the page direction (in Arabic the flow reads right
 * to left), is a tab list for assistive technology (arrow keys move between stages), wraps on narrow screens
 * and shows each stage's state with an icon and a word, not colour alone.
 */

export type StageState = 'ok' | 'warning' | 'off' | 'disabled' | 'neutral';

export interface PipelineStage {
  key: string;
  title: ReactNode;
  caption?: ReactNode;
  icon: ReactNode;
  state: StageState;
  /** Short state text (e.g. "verified read-only", "off"). */
  status?: ReactNode;
}

const STATE: Record<StageState, { ring: string; chip: string; dot: string }> = {
  ok: { ring: 'border-success-line', chip: 'bg-success-soft text-success-strong', dot: 'bg-success' },
  warning: { ring: 'border-warning-line', chip: 'bg-warning-soft text-warning-strong', dot: 'bg-warning' },
  off: { ring: 'border-line', chip: 'bg-surface-3 text-fg-muted', dot: 'bg-neutral' },
  disabled: { ring: 'border-dashed border-line', chip: 'bg-surface-3 text-fg-subtle', dot: 'bg-neutral' },
  neutral: { ring: 'border-line', chip: 'bg-primary-soft text-primary-strong', dot: 'bg-primary' },
};

export interface PipelineDiagramProps {
  stages: PipelineStage[];
  selected: string;
  onSelect: (key: string) => void;
  label: string;
  /** id prefix for the tab / panel wiring; the caller's panel uses `${idPrefix}-panel`. */
  idPrefix: string;
  /** "tabs" (default) drives a panel the caller renders; "buttons" only reports the picked stage. */
  variant?: 'tabs' | 'buttons';
}

export function PipelineDiagram({ stages, selected, onSelect, label, idPrefix, variant = 'tabs' }: PipelineDiagramProps) {
  const tabs = variant === 'tabs';
  const anySelected = stages.some((s) => s.key === selected);
  const dir = useDirection();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const move = (index: number) => {
    const next = (index + stages.length) % stages.length;
    refs.current[next]?.focus();
    const stage = stages[next];
    if (stage) onSelect(stage.key);
  };
  const onKey = (event: KeyboardEvent, index: number) => {
    const forward = dir === 'rtl' ? 'ArrowLeft' : 'ArrowRight';
    const back = dir === 'rtl' ? 'ArrowRight' : 'ArrowLeft';
    if (event.key === forward || event.key === 'ArrowDown') move(index + 1);
    else if (event.key === back || event.key === 'ArrowUp') move(index - 1);
    else if (event.key === 'Home') move(0);
    else if (event.key === 'End') move(stages.length - 1);
    else return;
    event.preventDefault();
  };

  return (
    <div
      role={tabs ? 'tablist' : 'group'}
      aria-label={label}
      aria-orientation={tabs ? 'horizontal' : undefined}
      className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6"
    >
      {stages.map((stage, i) => {
        const active = stage.key === selected;
        const style = STATE[stage.state];
        return (
          <div key={stage.key} className="relative flex min-w-0">
            <button
              ref={(el) => {
                refs.current[i] = el;
              }}
              type="button"
              role={tabs ? 'tab' : undefined}
              id={`${idPrefix}-tab-${stage.key}`}
              aria-selected={tabs ? active : undefined}
              aria-controls={tabs ? `${idPrefix}-panel` : undefined}
              tabIndex={!tabs || active || (!anySelected && i === 0) ? 0 : -1}
              onClick={() => onSelect(stage.key)}
              onKeyDown={tabs ? (e) => onKey(e, i) : undefined}
              className={cn(
                'group flex w-full min-w-0 flex-col gap-2 rounded-lg border bg-surface p-3 text-start transition-colors',
                style.ring,
                active ? 'bg-primary-soft ring-2 ring-primary' : 'hover:bg-surface-2',
                stage.state === 'disabled' && 'opacity-70',
              )}
            >
              <span className="flex items-center gap-2">
                <span className="num grid size-6 shrink-0 place-items-center rounded-full bg-surface-3 text-xs font-semibold text-fg-muted">{i + 1}</span>
                <span className="grid size-8 shrink-0 place-items-center rounded-md bg-surface-2 text-fg-muted [&_svg]:size-4">{stage.icon}</span>
              </span>
              <span className="text-sm leading-snug font-semibold text-fg">{stage.title}</span>
              {stage.caption && <span className="line-clamp-2 text-xs text-fg-muted">{stage.caption}</span>}
              {stage.status && (
                <span className={cn('mt-auto inline-flex w-fit max-w-full items-center gap-1.5 rounded-sm px-1.5 py-0.5 text-2xs font-medium', style.chip)}>
                  <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', style.dot)} />
                  <span className="truncate">{stage.status}</span>
                </span>
              )}
            </button>
            {i < stages.length - 1 && (
              <span aria-hidden className="pointer-events-none absolute -end-3 top-1/2 z-10 hidden -translate-y-1/2 text-fg-subtle xl:block">
                <ChevronRight className="flip-rtl size-4" />
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}
