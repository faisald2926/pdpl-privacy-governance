import type { ReactElement, ReactNode } from 'react';
import * as Menu from '@radix-ui/react-dropdown-menu';
import { Check } from 'lucide-react';
import { cn } from './cn';

export interface DropdownMenuProps {
  trigger: ReactElement;
  children: ReactNode;
  align?: 'start' | 'center' | 'end';
  side?: 'top' | 'bottom';
  className?: string;
  label?: ReactNode;
}

/** Keyboard-accessible menu (arrow keys, typeahead, Escape). Direction comes from the app's DirectionProvider. */
export function DropdownMenu({ trigger, children, align = 'end', side = 'bottom', className, label }: DropdownMenuProps) {
  return (
    <Menu.Root modal={false}>
      <Menu.Trigger asChild>{trigger}</Menu.Trigger>
      <Menu.Portal>
        <Menu.Content
          align={align}
          side={side}
          sideOffset={6}
          collisionPadding={8}
          className={cn(
            'z-50 min-w-48 overflow-hidden rounded-lg border border-line bg-surface p-1 text-base shadow-pop',
            'data-[state=closed]:animate-fade-out data-[state=open]:animate-pop-in',
            className,
          )}
        >
          {label && <Menu.Label className="px-2.5 pt-1.5 pb-1 text-xs text-fg-subtle">{label}</Menu.Label>}
          {children}
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  );
}

const itemClasses =
  'relative flex h-9 cursor-pointer items-center gap-2.5 rounded-md px-2.5 text-fg outline-none select-none ' +
  'data-[highlighted]:bg-surface-3 data-[disabled]:pointer-events-none data-[disabled]:opacity-50 [&_svg]:size-4 [&_svg]:text-fg-muted';

export interface DropdownItemProps {
  children: ReactNode;
  icon?: ReactNode;
  onSelect?: () => void;
  disabled?: boolean;
  tone?: 'default' | 'danger';
  shortcut?: ReactNode;
}

export function DropdownItem({ children, icon, onSelect, disabled, tone = 'default', shortcut }: DropdownItemProps) {
  return (
    <Menu.Item
      disabled={disabled}
      onSelect={onSelect}
      className={cn(itemClasses, tone === 'danger' && 'text-danger-strong [&_svg]:text-danger')}
    >
      {icon}
      <span className="flex-1 truncate">{children}</span>
      {shortcut && <span className="text-xs text-fg-subtle">{shortcut}</span>}
    </Menu.Item>
  );
}

export interface DropdownRadioProps<V extends string> {
  value: V;
  onValueChange: (value: V) => void;
  options: { value: V; label: ReactNode; icon?: ReactNode }[];
}

export function DropdownRadioGroup<V extends string>({ value, onValueChange, options }: DropdownRadioProps<V>) {
  return (
    <Menu.RadioGroup value={value} onValueChange={(v) => onValueChange(v as V)}>
      {options.map((o) => (
        <Menu.RadioItem key={o.value} value={o.value} className={itemClasses}>
          {o.icon}
          <span className="flex-1">{o.label}</span>
          <Menu.ItemIndicator>
            <Check aria-hidden className="!text-primary" />
          </Menu.ItemIndicator>
        </Menu.RadioItem>
      ))}
    </Menu.RadioGroup>
  );
}

export function DropdownSeparator() {
  return <Menu.Separator className="my-1 h-px bg-line" />;
}

export function DropdownLabel({ children }: { children: ReactNode }) {
  return <Menu.Label className="px-2.5 pt-1.5 pb-1 text-xs text-fg-subtle">{children}</Menu.Label>;
}
