import type { ReactNode } from 'react';
import * as DialogPrimitive from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { cn } from './cn';

export interface DrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  /** Logical side: "end" is the right edge in LTR and the left edge in RTL. */
  side?: 'start' | 'end';
  size?: 'sm' | 'md' | 'lg';
  className?: string;
  /** No header bar or padding: the title is kept for screen readers only (e.g. the mobile nav). */
  bare?: boolean;
}

const widths = { sm: 'max-w-sm', md: 'max-w-lg', lg: 'max-w-2xl' };

/** Side panel for create/edit flows. Built on the dialog primitive (focus trap, Escape, aria-modal). */
export function Drawer({ open, onOpenChange, title, description, children, footer, side = 'end', size = 'md', className, bare = false }: DrawerProps) {
  const { t } = useTranslation();
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-scrim data-[state=closed]:animate-fade-out data-[state=open]:animate-fade-in" />
        <DialogPrimitive.Content
          className={cn(
            'fixed inset-y-0 z-50 flex w-full flex-col bg-surface shadow-pop',
            side === 'end'
              ? 'end-0 border-s border-line data-[state=closed]:animate-drawer-out-end data-[state=open]:animate-drawer-in-end'
              : 'start-0 border-e border-line data-[state=closed]:animate-drawer-out-start data-[state=open]:animate-drawer-in-start',
            widths[size],
            className,
          )}
        >
          {bare ? (
            <>
              <DialogPrimitive.Title className="sr-only">{title}</DialogPrimitive.Title>
              <DialogPrimitive.Description className="sr-only">{description ?? (typeof title === 'string' ? title : '')}</DialogPrimitive.Description>
              <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
            </>
          ) : (
          <>
          <div className="flex items-start gap-3 border-b border-line px-6 py-4">
            <div className="min-w-0 flex-1">
              <DialogPrimitive.Title className="text-lg font-semibold text-fg">{title}</DialogPrimitive.Title>
              {description ? (
                <DialogPrimitive.Description className="mt-0.5 text-sm text-fg-muted">{description}</DialogPrimitive.Description>
              ) : (
                <DialogPrimitive.Description className="sr-only">{typeof title === 'string' ? title : ''}</DialogPrimitive.Description>
              )}
            </div>
            <DialogPrimitive.Close
              aria-label={t('ui.close')}
              className="-me-2 grid size-8 place-items-center rounded-md text-fg-subtle hover:bg-surface-3 hover:text-fg"
            >
              <X aria-hidden className="size-4" />
            </DialogPrimitive.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">{children}</div>
          {footer && <div className="flex items-center justify-end gap-2 border-t border-line px-6 py-3.5">{footer}</div>}
          </>
          )}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
