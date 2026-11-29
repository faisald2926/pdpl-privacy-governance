import { createContext, useContext, useId, type ReactNode } from 'react';
import { CircleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { cn } from './cn';

interface FieldContextValue {
  id: string;
  describedBy: string | undefined;
  invalid: boolean;
  required: boolean;
}

const FieldContext = createContext<FieldContextValue | null>(null);

/** Controls (Input, Select, Textarea...) read their id and aria wiring from the nearest FormField. */
export function useFormField(): FieldContextValue | null {
  return useContext(FieldContext);
}

export interface FormFieldProps {
  label: ReactNode;
  children: ReactNode;
  help?: ReactNode;
  error?: ReactNode;
  required?: boolean;
  optional?: boolean;
  className?: string;
  /** Put label and control on one row (for switches and checkboxes). */
  inline?: boolean;
  id?: string;
}

export function FormField({ label, children, help, error, required = false, optional = false, className, inline = false, id }: FormFieldProps) {
  const { t } = useTranslation();
  const autoId = useId();
  const controlId = id ?? `f${autoId}`;
  const helpId = help ? `${controlId}-help` : undefined;
  const errorId = error ? `${controlId}-error` : undefined;
  const describedBy = [errorId, helpId].filter(Boolean).join(' ') || undefined;

  const labelNode = (
    <label htmlFor={controlId} className="text-sm font-medium text-fg">
      {label}
      {required && (
        <span aria-hidden className="ms-0.5 text-danger">
          *
        </span>
      )}
      {optional && <span className="ms-1.5 text-xs font-normal text-fg-subtle">{t('ui.optional')}</span>}
    </label>
  );

  return (
    <FieldContext.Provider value={{ id: controlId, describedBy, invalid: !!error, required }}>
      <div className={cn(inline ? 'flex items-start justify-between gap-4' : 'flex flex-col gap-1.5', className)}>
        {inline ? (
          <div className="flex min-w-0 flex-col gap-0.5">
            {labelNode}
            {help && (
              <p id={helpId} className="text-xs text-fg-muted">
                {help}
              </p>
            )}
          </div>
        ) : (
          labelNode
        )}
        {children}
        {!inline && help && !error && (
          <p id={helpId} className="text-xs text-fg-muted">
            {help}
          </p>
        )}
        {error && (
          <p id={errorId} className="flex items-center gap-1.5 text-xs font-medium text-danger-strong">
            <CircleAlert aria-hidden className="size-3.5 shrink-0" />
            {error}
          </p>
        )}
      </div>
    </FieldContext.Provider>
  );
}
