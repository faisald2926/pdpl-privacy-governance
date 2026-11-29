import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { cn } from './cn';
import { Tooltip } from './Tooltip';

export type CertaintyBand = 'high' | 'review' | 'safe_default';

export interface CertaintyMeterProps {
  /** 0..1 as returned by the referee. */
  value: number;
  /** The referee's band; when omitted it is derived from the thresholds. */
  band?: CertaintyBand;
  /** False until a calibrator is fitted for the model: the meter is drawn hatched and labelled. */
  calibrated?: boolean;
  /** Band boundaries, shown as ticks on the track. */
  thresholds?: { review: number; high: number };
  /** compact = inline for table cells. */
  variant?: 'full' | 'compact';
  className?: string;
}

const bandFill: Record<CertaintyBand, string> = {
  high: 'text-success bg-success',
  review: 'text-warning bg-warning',
  safe_default: 'text-danger bg-danger',
};
const bandText: Record<CertaintyBand, string> = {
  high: 'text-success-strong',
  review: 'text-warning-strong',
  safe_default: 'text-danger-strong',
};

function deriveBand(value: number, thresholds: { review: number; high: number }): CertaintyBand {
  if (value >= thresholds.high) return 'high';
  if (value >= thresholds.review) return 'review';
  return 'safe_default';
}

/**
 * Shows how sure the hybrid engine is, the band it falls in, and whether the number is calibrated.
 * A high band only makes an item eligible for bulk confirmation; a person still confirms it.
 */
export function CertaintyMeter({
  value,
  band,
  calibrated = false,
  thresholds = { review: 0.5, high: 0.85 },
  variant = 'full',
  className,
}: CertaintyMeterProps) {
  const { t } = useTranslation();
  const f = useFormat();
  const ratio = Math.min(1, Math.max(0, value));
  const b = band ?? deriveBand(ratio, thresholds);
  const pct = f.percent(ratio);
  const label = t('ui.certainty.aria', { value: pct, band: t(`labels:band.${b}`) });

  const fill = (
    <div
      className={cn('h-full rounded-full', calibrated ? bandFill[b] : cn('hatch bg-transparent', bandFill[b].split(' ')[0]))}
      style={{ width: `${Math.max(ratio * 100, 2)}%` }}
    />
  );

  const uncalibratedMark = !calibrated && (
    <Tooltip content={t('ui.certainty.uncalibrated_help')}>
      <span
        tabIndex={0}
        className="inline-flex h-5 items-center rounded-xs border border-dashed border-line-strong px-1.5 text-2xs text-fg-muted"
      >
        {t('ui.certainty.uncalibrated')}
      </span>
    </Tooltip>
  );

  if (variant === 'compact') {
    return (
      <div className={cn('inline-flex items-center gap-2', className)}>
        <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(ratio * 100)} className="h-1.5 w-16 overflow-hidden rounded-full bg-surface-3">
          {fill}
        </div>
        <span className={cn('num text-sm font-medium', bandText[b])}>{pct}</span>
        {!calibrated && (
          <Tooltip content={t('ui.certainty.uncalibrated_help')}>
            <span tabIndex={0} aria-label={t('ui.certainty.uncalibrated')} className="hatch inline-block size-3 rounded-xs border border-line-strong text-fg-subtle" />
          </Tooltip>
        )}
      </div>
    );
  }

  return (
    <div className={cn('flex flex-col gap-1.5', className)}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-fg-muted">{t('ui.certainty.label')}</span>
        <span className={cn('num font-semibold', bandText[b])}>{pct}</span>
        <span className={cn('text-xs', bandText[b])}>{t(`labels:band.${b}`)}</span>
        <span className="ms-auto">{uncalibratedMark}</span>
      </div>
      <div className="relative">
        <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(ratio * 100)} className="h-2 overflow-hidden rounded-full bg-surface-3">
          {fill}
        </div>
        {/* Band boundaries */}
        {[thresholds.review, thresholds.high].map((tick) => (
          <span key={tick} aria-hidden className="absolute -top-0.5 h-3 w-px bg-fg-subtle/60" style={{ insetInlineStart: `${tick * 100}%` }} />
        ))}
      </div>
    </div>
  );
}
