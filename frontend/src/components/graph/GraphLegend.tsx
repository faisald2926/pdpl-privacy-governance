import type { ReactNode } from 'react';
import { cn } from '@/components/ui';

/*
 * Legend for graph canvases: titled sections of swatch + label rows. Swatches are visual only (aria-hidden);
 * the label carries the meaning, so colour is never the only signal.
 */

export interface LegendItem {
  key: string;
  swatch: ReactNode;
  label: ReactNode;
}

export interface LegendSection {
  key: string;
  title: ReactNode;
  items: LegendItem[];
}

export function GraphLegend({ sections, className }: { sections: LegendSection[]; className?: string }) {
  return (
    <div className={cn('grid gap-4 sm:grid-cols-2 xl:grid-cols-4', className)}>
      {sections.map((section) => (
        <div key={section.key}>
          <p className="mb-1.5 text-xs font-semibold text-fg-muted">{section.title}</p>
          <ul className="flex flex-col gap-1">
            {section.items.map((item) => (
              <li key={item.key} className="flex items-center gap-2 text-xs text-fg">
                <span aria-hidden className="inline-flex w-7 shrink-0 items-center justify-center">
                  {item.swatch}
                </span>
                <span>{item.label}</span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

/** A small filled box (use a token background class, e.g. `bg-info`). */
export function SwatchBox({ className }: { className?: string }) {
  return <span className={cn('inline-block size-3 rounded-xs', className)} />;
}

/** A short line: solid or dashed, in a token text colour class (e.g. `text-fg-subtle`). */
export function SwatchLine({ dashed, className }: { dashed?: boolean; className?: string }) {
  return (
    <svg width="28" height="8" viewBox="0 0 28 8" className={cn('text-fg-subtle', className)}>
      <line x1="1" y1="4" x2="27" y2="4" stroke="currentColor" strokeWidth="2" strokeDasharray={dashed ? '5 3' : undefined} />
    </svg>
  );
}
