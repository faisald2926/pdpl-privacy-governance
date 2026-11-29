import { useEffect, useSyncExternalStore, type ReactNode } from 'react';
import { CircleAlert, CircleCheck, Info, TriangleAlert, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { cn } from './cn';

export type ToastTone = 'success' | 'error' | 'warning' | 'info';

export interface ToastItem {
  id: string;
  tone: ToastTone;
  title: ReactNode;
  description?: ReactNode;
  duration: number;
}

type Listener = () => void;

let items: ToastItem[] = [];
const listeners = new Set<Listener>();
let counter = 0;

function emit() {
  for (const l of listeners) l();
}

function push(tone: ToastTone, title: ReactNode, opts: { description?: ReactNode; id?: string; duration?: number } = {}): string {
  const id = opts.id ?? `t${++counter}`;
  const duration = opts.duration ?? (tone === 'error' ? 8000 : 5000);
  // Same id replaces the existing toast (de-duplicates repeated errors).
  items = [...items.filter((t) => t.id !== id), { id, tone, title, description: opts.description, duration }].slice(-4);
  emit();
  return id;
}

export function dismissToast(id: string): void {
  items = items.filter((t) => t.id !== id);
  emit();
}

/** Imperative toast API; usable outside React (e.g. from the query client). */
export const toast = {
  success: (title: ReactNode, opts?: { description?: ReactNode; id?: string; duration?: number }) => push('success', title, opts),
  error: (title: ReactNode, opts?: { description?: ReactNode; id?: string; duration?: number }) => push('error', title, opts),
  warning: (title: ReactNode, opts?: { description?: ReactNode; id?: string; duration?: number }) => push('warning', title, opts),
  info: (title: ReactNode, opts?: { description?: ReactNode; id?: string; duration?: number }) => push('info', title, opts),
  dismiss: dismissToast,
};

function subscribe(listener: Listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const icons: Record<ToastTone, ReactNode> = {
  success: <CircleCheck aria-hidden className="size-[18px] text-success" />,
  error: <CircleAlert aria-hidden className="size-[18px] text-danger" />,
  warning: <TriangleAlert aria-hidden className="size-[18px] text-warning" />,
  info: <Info aria-hidden className="size-[18px] text-info" />,
};

function ToastView({ item }: { item: ToastItem }) {
  const { t } = useTranslation();
  useEffect(() => {
    if (item.duration <= 0) return undefined;
    const timer = window.setTimeout(() => dismissToast(item.id), item.duration);
    return () => window.clearTimeout(timer);
  }, [item.id, item.duration]);

  return (
    <div
      role={item.tone === 'error' ? 'alert' : 'status'}
      className={cn(
        'pointer-events-auto flex w-full items-start gap-3 rounded-lg border border-line bg-surface p-3.5 shadow-pop animate-toast-in',
        'border-s-[3px]',
        item.tone === 'success' && 'border-s-success',
        item.tone === 'error' && 'border-s-danger',
        item.tone === 'warning' && 'border-s-warning',
        item.tone === 'info' && 'border-s-info',
      )}
    >
      <span className="mt-px shrink-0">{icons[item.tone]}</span>
      <div className="min-w-0 flex-1">
        <p className="text-base font-medium text-fg">{item.title}</p>
        {item.description && <p className="mt-0.5 text-sm text-fg-muted">{item.description}</p>}
      </div>
      <button
        type="button"
        onClick={() => dismissToast(item.id)}
        aria-label={t('ui.dismiss')}
        className="-m-1 grid size-7 shrink-0 place-items-center rounded-md text-fg-subtle hover:bg-surface-3 hover:text-fg"
      >
        <X aria-hidden className="size-4" />
      </button>
    </div>
  );
}

/** Mount once at the app root. Toasts stack at the bottom, logical end. */
export function Toaster() {
  const list = useSyncExternalStore(subscribe, () => items);
  return (
    <div aria-live="polite" className="pointer-events-none fixed bottom-4 end-4 z-[60] flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2">
      {list.map((item) => (
        <ToastView key={item.id} item={item} />
      ))}
    </div>
  );
}
