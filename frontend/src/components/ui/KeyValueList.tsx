import type { ReactNode } from 'react';
import { cn } from './cn';

export interface KeyValueItem {
  key: string;
  label: ReactNode;
  value: ReactNode;
}

export interface KeyValueListProps {
  items: KeyValueItem[];
  /** "rows" puts label and value side by side; "stacked" puts the label above. */
  layout?: 'rows' | 'stacked';
  columns?: 1 | 2;
  className?: string;
}

export function KeyValueList({ items, layout = 'rows', columns = 1, className }: KeyValueListProps) {
  if (layout === 'stacked') {
    return (
      <dl className={cn('grid gap-x-6 gap-y-4', columns === 2 && 'sm:grid-cols-2', className)}>
        {items.map((item) => (
          <div key={item.key} className="flex min-w-0 flex-col gap-0.5">
            <dt className="text-sm text-fg-muted">{item.label}</dt>
            <dd className="min-w-0 text-base break-words text-fg">{item.value}</dd>
          </div>
        ))}
      </dl>
    );
  }
  return (
    <dl className={cn('grid', columns === 2 && 'sm:grid-cols-2 sm:gap-x-8', className)}>
      {items.map((item) => (
        <div key={item.key} className="grid grid-cols-[minmax(8rem,40%)_1fr] gap-4 border-b border-line py-2.5 last:border-b-0">
          <dt className="text-sm text-fg-muted">{item.label}</dt>
          <dd className="min-w-0 text-base break-words text-fg">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
