import { forwardRef, type ComponentPropsWithoutRef, type ElementRef, type ReactNode } from 'react';
import * as CheckboxPrimitive from '@radix-ui/react-checkbox';
import { Check, Minus } from 'lucide-react';
import { cn } from './cn';
import { useFormField } from './FormField';

export interface CheckboxProps extends ComponentPropsWithoutRef<typeof CheckboxPrimitive.Root> {
  /** Optional visible label rendered next to the box. */
  label?: ReactNode;
  description?: ReactNode;
}

export const Checkbox = forwardRef<ElementRef<typeof CheckboxPrimitive.Root>, CheckboxProps>(function Checkbox(
  { label, description, className, id, ...rest },
  ref,
) {
  const field = useFormField();
  const controlId = id ?? field?.id;
  const box = (
    <CheckboxPrimitive.Root
      ref={ref}
      id={controlId}
      aria-describedby={rest['aria-describedby'] ?? field?.describedBy}
      className={cn(
        'peer grid size-4 shrink-0 place-items-center rounded-xs border border-line-strong bg-surface shadow-xs transition-colors',
        'hover:border-fg-subtle data-[state=checked]:border-primary data-[state=checked]:bg-primary data-[state=checked]:text-on-primary',
        'data-[state=indeterminate]:border-primary data-[state=indeterminate]:bg-primary data-[state=indeterminate]:text-on-primary',
        'disabled:cursor-not-allowed disabled:opacity-50',
        className,
      )}
      {...rest}
    >
      <CheckboxPrimitive.Indicator>
        {rest.checked === 'indeterminate' ? (
          <Minus aria-hidden className="size-3" strokeWidth={3} />
        ) : (
          <Check aria-hidden className="size-3" strokeWidth={3} />
        )}
      </CheckboxPrimitive.Indicator>
    </CheckboxPrimitive.Root>
  );
  if (!label) return box;
  return (
    <div className="flex items-start gap-2.5">
      <div className="pt-[3px]">{box}</div>
      <div className="flex min-w-0 flex-col">
        <label htmlFor={controlId} className="text-base text-fg">
          {label}
        </label>
        {description && <span className="text-xs text-fg-muted">{description}</span>}
      </div>
    </div>
  );
});
