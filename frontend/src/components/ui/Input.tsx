import { forwardRef, type InputHTMLAttributes, type ReactNode, type TextareaHTMLAttributes } from 'react';
import { cn } from './cn';
import { useFormField } from './FormField';

export const controlClasses =
  'w-full rounded-md border border-line-strong bg-surface text-base text-fg shadow-xs transition-colors ' +
  'placeholder:text-fg-subtle hover:border-fg-subtle focus-visible:border-primary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-focus/40 ' +
  'disabled:cursor-not-allowed disabled:bg-surface-2 disabled:text-fg-subtle read-only:bg-surface-2 ' +
  'aria-invalid:border-danger aria-invalid:focus-visible:outline-danger/40';

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  /** Icon or text inside the field at the logical start. */
  leading?: ReactNode;
  /** Icon, unit or button inside the field at the logical end. */
  trailing?: ReactNode;
  invalid?: boolean;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input({ leading, trailing, invalid, className, id, ...rest }, ref) {
  const field = useFormField();
  const input = (
    <input
      ref={ref}
      id={id ?? field?.id}
      aria-invalid={invalid || field?.invalid || undefined}
      aria-describedby={rest['aria-describedby'] ?? field?.describedBy}
      aria-required={field?.required || undefined}
      className={cn(controlClasses, 'h-9 px-3', leading ? 'ps-9' : undefined, trailing ? 'pe-10' : undefined, className)}
      {...rest}
    />
  );
  if (!leading && !trailing) return input;
  return (
    <div className="relative w-full">
      {leading && (
        <span className="pointer-events-none absolute inset-y-0 start-0 flex items-center ps-3 text-fg-subtle [&_svg]:size-4">
          {leading}
        </span>
      )}
      {input}
      {trailing && <span className="absolute inset-y-0 end-0 flex items-center pe-1 text-fg-subtle [&_svg]:size-4">{trailing}</span>}
    </div>
  );
});

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  invalid?: boolean;
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea({ invalid, className, id, rows = 4, ...rest }, ref) {
  const field = useFormField();
  return (
    <textarea
      ref={ref}
      id={id ?? field?.id}
      rows={rows}
      aria-invalid={invalid || field?.invalid || undefined}
      aria-describedby={rest['aria-describedby'] ?? field?.describedBy}
      aria-required={field?.required || undefined}
      className={cn(controlClasses, 'min-h-20 px-3 py-2 leading-relaxed', className)}
      {...rest}
    />
  );
});
