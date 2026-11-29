import { forwardRef, type SelectHTMLAttributes } from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from './cn';
import { controlClasses } from './Input';
import { useFormField } from './FormField';

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'children' | 'size'> {
  options: SelectOption[];
  /** Adds a first, empty option with this label. */
  placeholder?: string;
  invalid?: boolean;
  size?: 'sm' | 'md';
}

/** Native select: the most robust choice for keyboard, screen readers and mobile pickers. */
export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { options, placeholder, invalid, className, id, size = 'md', ...rest },
  ref,
) {
  const field = useFormField();
  return (
    <div className={cn('relative', className)}>
      <select
        ref={ref}
        id={id ?? field?.id}
        aria-invalid={invalid || field?.invalid || undefined}
        aria-describedby={rest['aria-describedby'] ?? field?.describedBy}
        aria-required={field?.required || undefined}
        className={cn(controlClasses, 'appearance-none truncate ps-3 pe-9', size === 'md' ? 'h-9' : 'h-8 text-sm')}
        {...rest}
      >
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
      <ChevronDown aria-hidden className="pointer-events-none absolute end-3 top-1/2 size-4 -translate-y-1/2 text-fg-subtle" />
    </div>
  );
});
