import { useTranslation } from 'react-i18next';
import { cn } from '@/components/ui';
import { usePlatformInfo } from '../api/hooks';

/** Names used when the API's platform info is not loaded yet (product names, not translated). */
const FALLBACK_NAME = { en: 'Athar', ar: 'أثر' } as const;

/**
 * The Athar mark, on a 32-unit grid: a short trail of points rises along a fine line into a node,
 * and one arc of impact opens beyond it ("trace your data, weigh its impact").
 * `badge`: teal on a navy rounded square, for light surfaces and small sizes. Without it the mark is
 * teal on transparent, for navy brand surfaces and dark backgrounds.
 */
export function AtharMark({ className, badge = true, title }: { className?: string; badge?: boolean; title?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      className={cn('shrink-0', className)}
      role={title ? 'img' : undefined}
      aria-hidden={title ? undefined : true}
      data-slot="athar-mark"
    >
      {title && <title>{title}</title>}
      {badge && <rect width="32" height="32" rx="8" fill="var(--c-brand)" />}
      <g fill="var(--c-brand-accent)">
        <path d="M8 24 18 14" stroke="var(--c-brand-accent)" strokeWidth="1" strokeLinecap="round" opacity="0.6" />
        <circle cx="8" cy="24" r="1.7" />
        <circle cx="12.25" cy="19.75" r="2.1" />
        <circle cx="18" cy="14" r="3.3" />
        <path d="M18 7a7 7 0 0 1 7 7" fill="none" stroke="var(--c-brand-accent)" strokeWidth="2" strokeLinecap="round" />
      </g>
    </svg>
  );
}

/**
 * A short horizontal trace (points growing into a node), the mark's motif as an accent line.
 * It leads toward the text that follows, so it mirrors in RTL.
 */
export function TraceAccent({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 40 12" className={cn('h-3 w-10 shrink-0 flip-rtl', className)} aria-hidden>
      <g fill="var(--c-accent)">
        <path d="M3 6h30" stroke="var(--c-accent)" strokeWidth="1" strokeLinecap="round" opacity="0.6" />
        <circle cx="3" cy="6" r="1.5" />
        <circle cx="11" cy="6" r="1.9" />
        <circle cx="20.5" cy="6" r="2.3" />
        <circle cx="33" cy="6" r="3.6" />
      </g>
    </svg>
  );
}

/** The platform's display names (both languages), from the API's platform info. */
export function usePlatformNames(): { en: string; ar: string } {
  const info = usePlatformInfo();
  const name = info.data?.name;
  return { en: name?.en || FALLBACK_NAME.en, ar: name?.ar || FALLBACK_NAME.ar };
}

/**
 * The lockup: the mark, then both names side by side with a thin divider, the reading language's
 * name first (so it locks up correctly in RTL and LTR). The Latin name has slightly open tracking;
 * the Arabic name never gets letter-spacing (it would break the joins).
 * `inverse`: on a navy brand surface (sidebar brand area, sign-in panel).
 */
export function Logo({
  variant = 'full',
  inverse = false,
  descriptor = false,
  size = 'md',
  className,
}: {
  variant?: 'mark' | 'full';
  inverse?: boolean;
  descriptor?: boolean;
  size?: 'md' | 'lg';
  className?: string;
}) {
  const { t, i18n } = useTranslation();
  const names = usePlatformNames();
  const arFirst = i18n.language !== 'en';
  const mark = <AtharMark badge={!inverse} className={size === 'lg' ? 'size-10' : inverse ? 'size-8' : 'size-9'} />;
  if (variant === 'mark') return <span className={cn('inline-flex', className)}>{mark}</span>;

  const latin = (
    <span key="en" lang="en" dir="ltr" className="tracking-[0.03em]">
      {names.en}
    </span>
  );
  const arabic = (
    <span key="ar" lang="ar" dir="rtl" className="text-[1.08em]">
      {names.ar}
    </span>
  );
  return (
    <span className={cn('flex min-w-0 items-center', size === 'lg' ? 'gap-3' : 'gap-2.5', className)}>
      {mark}
      <span className="flex min-w-0 flex-col gap-1">
        <span
          className={cn(
            'flex items-center gap-2 leading-none font-medium whitespace-nowrap',
            size === 'lg' ? 'text-xl' : 'text-lg',
            inverse ? 'text-brand-fg' : 'text-fg',
          )}
        >
          {arFirst ? arabic : latin}
          <span aria-hidden className={cn('h-[0.9em] w-px', inverse ? 'bg-brand-line' : 'bg-line-strong')} />
          {arFirst ? latin : arabic}
        </span>
        {descriptor && (
          <span className={cn('truncate text-xs leading-tight', inverse ? 'text-brand-muted' : 'text-fg-subtle')}>{t('common:brand.descriptor')}</span>
        )}
      </span>
    </span>
  );
}
