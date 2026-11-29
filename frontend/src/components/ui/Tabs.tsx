import type { ReactNode } from 'react';
import * as TabsPrimitive from '@radix-ui/react-tabs';
import { cn } from './cn';

export interface TabItem {
  value: string;
  label: ReactNode;
  icon?: ReactNode;
  count?: number;
  disabled?: boolean;
}

export interface TabsProps {
  items: TabItem[];
  value?: string;
  defaultValue?: string;
  onValueChange?: (value: string) => void;
  children: ReactNode;
  className?: string;
  /** Accessible name for the tab list. */
  label?: string;
}

/** Underline tabs. Arrow keys follow reading direction (via the app DirectionProvider). */
export function Tabs({ items, value, defaultValue, onValueChange, children, className, label }: TabsProps) {
  return (
    <TabsPrimitive.Root
      value={value}
      defaultValue={defaultValue ?? items[0]?.value}
      onValueChange={onValueChange}
      className={cn('flex flex-col', className)}
    >
      <TabsPrimitive.List aria-label={label} className="flex flex-wrap gap-x-1 border-b border-line">
        {items.map((item) => (
          <TabsPrimitive.Trigger
            key={item.value}
            value={item.value}
            disabled={item.disabled}
            className={cn(
              'relative -mb-px inline-flex h-10 shrink-0 items-center gap-2 border-b-2 border-transparent px-3 text-base font-medium text-fg-muted transition-colors',
              'hover:text-fg data-[state=active]:border-primary data-[state=active]:text-fg disabled:opacity-50 [&_svg]:size-4',
            )}
          >
            {item.icon}
            {item.label}
            {item.count !== undefined && (
              <span className="num rounded-sm bg-surface-3 px-1.5 text-xs text-fg-muted">{item.count}</span>
            )}
          </TabsPrimitive.Trigger>
        ))}
      </TabsPrimitive.List>
      {children}
    </TabsPrimitive.Root>
  );
}

export function TabPanel({ value, children, className }: { value: string; children: ReactNode; className?: string }) {
  return (
    <TabsPrimitive.Content value={value} className={cn('pt-5 focus-visible:outline-none', className)}>
      {children}
    </TabsPrimitive.Content>
  );
}
