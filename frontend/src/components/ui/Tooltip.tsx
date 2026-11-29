import type { ReactElement, ReactNode } from 'react';
import * as TooltipPrimitive from '@radix-ui/react-tooltip';
import { cn } from './cn';

export const TooltipProvider = TooltipPrimitive.Provider;

export interface TooltipProps {
  content: ReactNode;
  children: ReactElement;
  side?: 'top' | 'bottom' | 'left' | 'right';
  /** Logical alias for side; resolved against the document direction. */
  placement?: 'top' | 'bottom' | 'start' | 'end';
  className?: string;
  disabled?: boolean;
}

function resolveSide(placement: TooltipProps['placement'], side: TooltipProps['side']): TooltipProps['side'] {
  if (side) return side;
  if (placement === 'start' || placement === 'end') {
    const rtl = typeof document !== 'undefined' && document.documentElement.dir === 'rtl';
    if (placement === 'start') return rtl ? 'right' : 'left';
    return rtl ? 'left' : 'right';
  }
  return placement ?? 'top';
}

/** Accessible tooltip. The trigger must be focusable (buttons, links, or tabIndex=0). */
export function Tooltip({ content, children, side, placement, className, disabled }: TooltipProps) {
  if (disabled || content == null || content === '') return children;
  return (
    <TooltipPrimitive.Root>
      <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content
          side={resolveSide(placement, side)}
          sideOffset={6}
          collisionPadding={8}
          className={cn(
            'z-50 max-w-72 rounded-md bg-fg px-2.5 py-1.5 text-xs text-surface shadow-pop',
            'data-[state=closed]:animate-fade-out data-[state=delayed-open]:animate-fade-in data-[state=instant-open]:animate-fade-in',
            className,
          )}
        >
          {content}
        </TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  );
}
