import type { ReactNode } from 'react';
import { CircleAlert, CircleCheck, Info, Plug, TriangleAlert, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { cn } from './cn';

export type BannerTone = 'info' | 'warning' | 'degraded' | 'danger' | 'success';

const styles: Record<BannerTone, { box: string; icon: ReactNode }> = {
  info: { box: 'border-info-line bg-info-soft text-info-strong', icon: <Info aria-hidden /> },
  warning: { box: 'border-warning-line bg-warning-soft text-warning-strong', icon: <TriangleAlert aria-hidden /> },
  // Degraded: usable, but an optional dependency is missing.
  degraded: { box: 'border-dashed border-warning-line bg-surface text-fg', icon: <Plug aria-hidden className="text-warning" /> },
  danger: { box: 'border-danger-line bg-danger-soft text-danger-strong', icon: <CircleAlert aria-hidden /> },
  success: { box: 'border-success-line bg-success-soft text-success-strong', icon: <CircleCheck aria-hidden /> },
};

export interface BannerProps {
  tone?: BannerTone;
  title?: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  onDismiss?: () => void;
  className?: string;
}

export function Banner({ tone = 'info', title, children, action, onDismiss, className }: BannerProps) {
  const { t } = useTranslation();
  const s = styles[tone];
  return (
    <div
      role={tone === 'danger' ? 'alert' : 'status'}
      className={cn('flex items-start gap-3 rounded-lg border px-4 py-3 text-base', s.box, className)}
    >
      <span className="mt-0.5 shrink-0 [&_svg]:size-[18px]">{s.icon}</span>
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={cn(title && 'mt-0.5', tone === 'degraded' ? 'text-fg-muted' : 'opacity-90')}>{children}</div>}
      </div>
      {action && <div className="shrink-0 self-center">{action}</div>}
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label={t('ui.dismiss')}
          className="-m-1 grid size-7 shrink-0 place-items-center rounded-md opacity-70 hover:opacity-100"
        >
          <X aria-hidden className="size-4" />
        </button>
      )}
    </div>
  );
}
