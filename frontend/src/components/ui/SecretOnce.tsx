import { useEffect, useState } from 'react';
import { Check, Copy, ShieldAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from './Button';
import { cn } from './cn';

export function useCopy(timeout = 2000): [boolean, (text: string) => Promise<void>] {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return undefined;
    const id = window.setTimeout(() => setCopied(false), timeout);
    return () => window.clearTimeout(id);
  }, [copied, timeout]);
  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  return [copied, copy];
}

export function CopyButton({ value, className, size = 'sm' }: { value: string; className?: string; size?: 'sm' | 'md' }) {
  const { t } = useTranslation();
  const [copied, copy] = useCopy();
  return (
    <Button
      variant="secondary"
      size={size}
      className={className}
      onClick={() => void copy(value)}
      icon={copied ? <Check aria-hidden className="size-4 text-success" /> : <Copy aria-hidden className="size-4" />}
    >
      <span aria-live="polite">{copied ? t('ui.copied') : t('ui.copy')}</span>
    </Button>
  );
}

/**
 * Displays a secret (API key, temporary password) that the server will never show again.
 * Monospace on purpose: it disambiguates characters such as l/1 and O/0.
 */
export function SecretOnce({ value, warning, className }: { value: string; warning?: string; className?: string }) {
  const { t } = useTranslation();
  return (
    <div className={cn('flex flex-col gap-3', className)}>
      <div className="flex items-start gap-2.5 rounded-lg border border-warning-line bg-warning-soft px-3.5 py-2.5 text-sm text-warning-strong">
        <ShieldAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
        <p>{warning ?? t('ui.secret_once_warning')}</p>
      </div>
      <div className="flex items-center gap-2 rounded-lg border border-line bg-surface-2 p-1.5 ps-3">
        <code dir="ltr" className="min-w-0 flex-1 font-mono text-md break-all text-fg select-all">
          {value}
        </code>
        <CopyButton value={value} />
      </div>
    </div>
  );
}
