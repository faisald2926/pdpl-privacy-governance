import { forwardRef, type ComponentPropsWithoutRef, type ElementRef } from 'react';
import * as SwitchPrimitive from '@radix-ui/react-switch';
import { cn } from './cn';
import { useFormField } from './FormField';

export type SwitchProps = ComponentPropsWithoutRef<typeof SwitchPrimitive.Root>;

export const Switch = forwardRef<ElementRef<typeof SwitchPrimitive.Root>, SwitchProps>(function Switch({ className, id, ...rest }, ref) {
  const field = useFormField();
  return (
    <SwitchPrimitive.Root
      ref={ref}
      id={id ?? field?.id}
      aria-describedby={rest['aria-describedby'] ?? field?.describedBy}
      className={cn(
        'relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors',
        'bg-line-strong data-[state=checked]:bg-primary disabled:cursor-not-allowed disabled:opacity-50',
        className,
      )}
      {...rest}
    >
      {/* Thumb travels toward the logical end: positive X in LTR, negative in RTL. */}
      <SwitchPrimitive.Thumb
        className={cn(
          'block size-4 rounded-full bg-white shadow-sm transition-transform duration-150',
          'translate-x-0.5 data-[state=checked]:translate-x-[18px]',
          'rtl:-translate-x-0.5 rtl:data-[state=checked]:-translate-x-[18px]',
        )}
      />
    </SwitchPrimitive.Root>
  );
});
