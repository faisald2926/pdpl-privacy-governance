import { Link } from 'react-router-dom';
import { ArrowRight, Info, Workflow, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Badge, IconButton, Tooltip, cn } from '@/components/ui';
import type { HeatCell, Meta, RiskLevel } from '../api';
import { LevelBadge, WorkflowBadge } from './common';

const cellTone: Record<RiskLevel, { idle: string; filled: string }> = {
  low: { idle: 'bg-success-soft/60 border-success-line/60', filled: 'bg-success-soft border-success-line text-success-strong' },
  medium: { idle: 'bg-sev1-soft/60 border-sev1-line/60', filled: 'bg-sev1-soft border-sev1-line text-sev1-strong' },
  high: { idle: 'bg-sev2-soft/60 border-sev2-line/60', filled: 'bg-sev2-soft border-sev2-line text-sev2-strong' },
  very_high: { idle: 'bg-sev3-soft/60 border-sev3-line/60', filled: 'bg-sev3-soft border-sev3-line text-sev3-strong' },
};
const LEVELS: RiskLevel[] = ['low', 'medium', 'high', 'very_high'];

function cellKey(cell: Pick<HeatCell, 'severity' | 'likelihood'>): string {
  return `${cell.severity}-${cell.likelihood}`;
}

/**
 * Likelihood x severity matrix (risk-rules.yaml `matrix`). Rows: severity 4 → 1; columns:
 * likelihood 1 → 4 in reading direction. Each cell shows how many activities sit there; the
 * cell colour is the level the rules give that combination (colour is backed by the count and
 * the level name). Selecting a cell lists its activities, with where each sits on the other map.
 */
export function HeatMap({
  cells,
  meta,
  residual,
  selected,
  onSelect,
}: {
  cells: HeatCell[];
  meta: Meta | undefined;
  residual: boolean;
  selected: string | null;
  onSelect: (key: string | null) => void;
}) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const severityName = (n: number) => f.l10n(meta?.severity_levels.find((l) => l.level === n)) || String(n);
  const likelihoodName = (n: number) => f.l10n(meta?.likelihood_levels.find((l) => l.level === n)) || String(n);
  const levelName = (key: RiskLevel) => t(`level.${key}`);
  const current = cells.find((c) => cellKey(c) === selected && c.count > 0);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex gap-2">
        <div className="flex w-6 shrink-0 items-center justify-center">
          <span className="-rotate-90 text-xs font-medium whitespace-nowrap text-fg-muted">{t('heatmap.severity')}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div role="grid" aria-label={t('heatmap.aria')} className="grid grid-cols-[minmax(4.5rem,auto)_repeat(4,minmax(0,1fr))] gap-1.5">
            {[4, 3, 2, 1].map((sev) => (
              <div role="row" key={sev} className="contents">
                <div role="rowheader" className="flex items-center justify-end pe-1 text-end text-xs text-fg-muted">
                  <span className="num me-1 font-semibold text-fg">{sev}</span>
                  <span className="truncate">{severityName(sev)}</span>
                </div>
                {[1, 2, 3, 4].map((lik) => {
                  const cell = cells.find((c) => c.severity === sev && c.likelihood === lik);
                  if (!cell) return <div key={lik} />;
                  const id = cellKey(cell);
                  const filled = cell.count > 0;
                  const names = f.list(cell.activities.map((a) => f.l10n(a.name)));
                  const button = (
                    <button
                      type="button"
                      role="gridcell"
                      disabled={!filled}
                      aria-pressed={selected === id}
                      aria-label={t('heatmap.cell_label', {
                        count: cell.count,
                        level: levelName(cell.level),
                        severity: sev,
                        likelihood: lik,
                      })}
                      onClick={() => onSelect(selected === id ? null : id)}
                      className={cn(
                        'flex h-14 w-full flex-col items-center justify-center rounded-md border text-center transition-colors',
                        filled ? cellTone[cell.level].filled : cellTone[cell.level].idle,
                        filled && 'cursor-pointer hover:brightness-95',
                        selected === id && 'ring-2 ring-primary ring-offset-1 ring-offset-surface',
                      )}
                    >
                      <span className={cn('num text-lg leading-none font-semibold', !filled && 'text-fg-subtle')}>{filled ? f.number(cell.count) : '·'}</span>
                      <span className={cn('mt-1 text-2xs', filled ? 'opacity-90' : 'text-fg-subtle')}>{levelName(cell.level)}</span>
                    </button>
                  );
                  return filled ? (
                    <Tooltip key={lik} content={names}>
                      {button}
                    </Tooltip>
                  ) : (
                    <div key={lik}>{button}</div>
                  );
                })}
              </div>
            ))}
            <div />
            {[1, 2, 3, 4].map((lik) => (
              <div key={lik} className="pt-1 text-center text-xs text-fg-muted">
                <span className="num me-1 font-semibold text-fg">{lik}</span>
                <span>{likelihoodName(lik)}</span>
              </div>
            ))}
          </div>
          <p className="mt-1 text-center text-xs font-medium text-fg-muted">{t('heatmap.likelihood')}</p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-fg-muted">
        {LEVELS.map((level) => (
          <span key={level} className="inline-flex items-center gap-1.5">
            <span aria-hidden className={cn('size-3 rounded-sm border', cellTone[level].filled)} />
            {levelName(level)}
          </span>
        ))}
        <span className="inline-flex items-center gap-1.5">
          <Info aria-hidden className="size-3.5" />
          {residual ? t('heatmap.how_residual') : t('heatmap.how_inherent')}
        </span>
      </div>

      {current && (
        <div className="rounded-md border border-line bg-surface-2 p-3" aria-live="polite">
          <div className="mb-2 flex items-center gap-2">
            <p className="text-xs font-medium text-fg-muted">
              {t('heatmap.selected', { level: levelName(current.level), severity: current.severity, likelihood: current.likelihood })}
            </p>
            <IconButton className="ms-auto" size="sm" variant="ghost" label={t('heatmap.clear')} icon={<X />} onClick={() => onSelect(null)} />
          </div>
          <ul className="flex flex-col divide-y divide-line">
            {current.activities.map((a) => {
              const other = residual ? a.inherent_level : a.residual_level;
              return (
                <li key={a.assessment_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                  <div className="min-w-0 flex-1">
                    <Link className="text-sm font-medium text-primary hover:underline" to={`/m/risk/assessments/${a.assessment_id}`}>
                      {f.l10n(a.name)}
                    </Link>
                    {a.owner && <p className="text-xs text-fg-muted">{t('heatmap.owner', { owner: a.owner })}</p>}
                  </div>
                  {other && (
                    <span className="flex items-center gap-1 text-xs text-fg-muted">
                      {residual ? (
                        <>
                          <LevelBadge level={other} size="sm" />
                          <ArrowRight aria-hidden className="flip-rtl size-3" />
                          <LevelBadge level={a.residual_level} size="sm" />
                        </>
                      ) : (
                        <>
                          <LevelBadge level={a.inherent_level} size="sm" />
                          <ArrowRight aria-hidden className="flip-rtl size-3" />
                          <LevelBadge level={other} size="sm" />
                        </>
                      )}
                    </span>
                  )}
                  {a.status && <WorkflowBadge status={a.status} stale={a.stale} />}
                  {(a.missing_count ?? 0) > 0 && (
                    <Badge size="sm" tone="warning" variant="outline">
                      {t('heatmap.missing', { count: a.missing_count ?? 0 })}
                    </Badge>
                  )}
                  <Link
                    to={`/m/risk/activities/${a.activity_id}?tab=flow`}
                    className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                  >
                    <Workflow aria-hidden className="size-3.5" />
                    {t('heatmap.open_flow')}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
