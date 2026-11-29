import { useState } from 'react';
import type { TFunction } from 'i18next';
import { ArrowDown, ArrowRight, CircleSlash, GitCompareArrows, Info, ShieldCheck, ShieldEllipsis } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Badge, Banner, Card, CardBody, CardHeader, EmptyState, Skeleton, cn } from '@/components/ui';
import { useAssessmentSteps, type AssessmentDetail, type AssessmentStep, type RiskLevel, type Version } from '../api';
import { BeforeAfter } from './AssessmentParts';
import { LevelBadge, MitigationStatusBadge } from './common';

/*
 * Before / after (scenario R3): a step chart from the inherent level through each
 * evidenced safeguard to the residual level, planned safeguards as projected (dashed) steps,
 * every step with its explanation; then the history of stored comparisons.
 */

const LEVELS: RiskLevel[] = ['low', 'medium', 'high', 'very_high'];
const BAND: Record<RiskLevel, string> = {
  low: 'var(--c-success-soft)',
  medium: 'var(--c-sev1-soft)',
  high: 'var(--c-sev2-soft)',
  very_high: 'var(--c-sev3-soft)',
};
const DOT: Record<RiskLevel, string> = {
  low: 'var(--c-success)',
  medium: 'var(--c-sev1-dot)',
  high: 'var(--c-sev2-dot)',
  very_high: 'var(--c-sev3-dot)',
};

function stepTitle(step: AssessmentStep, t: TFunction<'risk'>, l10n: (x: AssessmentStep['title']) => string): string {
  if (step.kind === 'inherent' || step.kind === 'residual' || step.kind === 'projected') return t(`steps.kind.${step.kind}`);
  return l10n(step.title) || step.rule_id || '';
}

/** Position inside a level band: steps that share a band are spread by their score. */
function yPositions(steps: AssessmentStep[], top: number, bandHeight: number): number[] {
  const score = (s: AssessmentStep) => s.severity * 100 + s.likelihood_points;
  return steps.map((s) => {
    const band = LEVELS.indexOf(s.level);
    const peers = [...new Set(steps.filter((p) => p.level === s.level).map(score))].sort((a, b) => b - a);
    const rank = peers.indexOf(score(s));
    const share = peers.length > 1 ? 0.25 + (0.5 * rank) / (peers.length - 1) : 0.5;
    const bandTop = top + (LEVELS.length - 1 - band) * bandHeight;
    return bandTop + share * bandHeight;
  });
}

function StepChart({ steps, active, onActive }: { steps: AssessmentStep[]; active: number | null; onActive: (i: number | null) => void }) {
  const { t, i18n } = useTranslation('risk');
  const f = useFormat();
  const rtl = i18n.dir() === 'rtl';
  const width = 720;
  const height = 250;
  const left = 92;
  const right = 24;
  const top = 12;
  const bandHeight = 52;
  const plotWidth = width - left - right;
  const xs = steps.map((_, i) => left + (steps.length === 1 ? plotWidth / 2 : (plotWidth * i) / (steps.length - 1)));
  const x = (v: number) => (rtl ? width - v : v);
  const ys = yPositions(steps, top, bandHeight);
  const summary = steps.map((s) => `${stepTitle(s, t, f.l10n)}: ${t(`level.${s.level}`)}`).join('; ');
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-auto w-full" role="img" aria-label={t('steps.chart_label', { summary })}>
      {LEVELS.map((level, i) => {
        const y = top + (LEVELS.length - 1 - i) * bandHeight;
        return (
          <g key={level}>
            <rect x={rtl ? right : left - 8} y={y} width={plotWidth + 8} height={bandHeight} fill={BAND[level]} opacity={0.7} />
            <text x={x(left - 14)} y={y + bandHeight / 2} dominantBaseline="middle" textAnchor="end" direction={rtl ? 'rtl' : 'ltr'} fontSize={11} fill="var(--c-fg-muted)">
              {t(`level.${level}`)}
            </text>
          </g>
        );
      })}
      {steps.slice(1).map((s, i) => {
        const x1 = x(xs[i] ?? 0);
        const x2 = x(xs[i + 1] ?? 0);
        const y1 = ys[i] ?? 0;
        const y2 = ys[i + 1] ?? 0;
        const projected = s.kind === 'planned' || s.kind === 'projected';
        return (
          <path
            key={i}
            d={`M ${x1} ${y1} H ${(x1 + x2) / 2} V ${y2} H ${x2}`}
            fill="none"
            stroke={projected ? 'var(--c-fg-subtle)' : 'var(--c-primary)'}
            strokeWidth={projected ? 1.75 : 2.5}
            strokeDasharray={projected ? '6 4' : undefined}
          />
        );
      })}
      {steps.map((s, i) => {
        const cx = x(xs[i] ?? 0);
        const cy = ys[i] ?? 0;
        const projected = s.kind === 'planned' || s.kind === 'projected';
        const end = s.kind === 'inherent' || s.kind === 'residual' || s.kind === 'projected';
        return (
          <g
            key={i}
            tabIndex={0}
            role="img"
            aria-label={`${i + 1}. ${stepTitle(s, t, f.l10n)}: ${t(`level.${s.level}`)}`}
            onMouseEnter={() => onActive(i)}
            onMouseLeave={() => onActive(null)}
            onFocus={() => onActive(i)}
            onBlur={() => onActive(null)}
            className="cursor-default outline-none"
          >
            {active === i && <circle cx={cx} cy={cy} r={15} fill="none" stroke="var(--c-focus)" strokeWidth={2} />}
            <circle cx={cx} cy={cy} r={active === i ? 11 : end ? 9 : 7} fill={projected ? 'var(--c-surface)' : DOT[s.level]} stroke={projected ? 'var(--c-fg-subtle)' : 'var(--c-surface)'} strokeWidth={2} strokeDasharray={projected ? '3 2' : undefined} />
            <text x={cx} y={cy + 0.5} dominantBaseline="middle" textAnchor="middle" fontSize={9} fontWeight={600} fill={projected ? 'var(--c-fg-muted)' : 'var(--c-surface)'}>
              {i + 1}
            </text>
            <text x={cx} y={height - 14} textAnchor="middle" fontSize={10} fill="var(--c-fg-subtle)" className="num">
              {`S${s.severity}·L${s.likelihood}`}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function StepRow({ step, index, active, onActive }: { step: AssessmentStep; index: number; active: boolean; onActive: (i: number | null) => void }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const projected = step.kind === 'planned' || step.kind === 'projected';
  const delta =
    step.kind === 'evidenced' || step.kind === 'planned'
      ? step.capped
        ? t('steps.capped')
        : step.delta_severity
          ? t('steps.delta_severity', { count: -step.delta_severity })
          : step.delta_points
            ? t('steps.delta_points', { count: -step.delta_points })
            : t('steps.no_change')
      : null;
  return (
    <li
      className={cn('flex gap-3 rounded-md border p-3 transition-colors', active ? 'border-primary-line bg-primary-soft/40' : 'border-line', projected && 'border-dashed')}
      onMouseEnter={() => onActive(index)}
      onMouseLeave={() => onActive(null)}
    >
      <span
        aria-hidden
        className={cn(
          'num grid size-6 shrink-0 place-items-center rounded-full text-2xs font-semibold',
          projected ? 'border border-dashed border-line-strong text-fg-muted' : 'bg-primary text-on-primary',
        )}
      >
        {index + 1}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <p className="flex items-center gap-1.5 font-medium text-fg">
            {step.kind === 'evidenced' && <ShieldCheck aria-hidden className="size-4 shrink-0 text-success" />}
            {step.kind === 'planned' && <ShieldEllipsis aria-hidden className="size-4 shrink-0 text-fg-subtle" />}
            {stepTitle(step, t, f.l10n)}
          </p>
          <LevelBadge level={step.level} size="sm" />
          <span className="num text-xs text-fg-muted">{t('score.formula_points', { severity: step.severity, likelihood: step.likelihood, points: step.likelihood_points })}</span>
          {delta && (
            <Badge size="sm" tone={step.capped ? 'neutral' : 'success'} variant={projected ? 'provisional' : 'soft'} icon={step.capped ? <CircleSlash aria-hidden /> : <ArrowDown aria-hidden />}>
              {delta}
            </Badge>
          )}
          {step.kind === 'planned' && step.status && <MitigationStatusBadge status={step.status} />}
        </div>
        <p className="mt-1 text-sm text-fg-muted">{f.l10n(step.explanation)}</p>
        {(step.owner || step.comparison) && (
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-subtle">
            {step.owner && (
              <span>
                {t('steps.owner', { owner: step.owner })}
                {step.due_date && ` · ${t('steps.due', { date: f.date(step.due_date) })}`}
                {step.overdue && <span className="ms-1 font-medium text-danger-strong">({t('mitigations.overdue')})</span>}
              </span>
            )}
            {step.comparison && (
              <span className="inline-flex items-center gap-1">
                <GitCompareArrows aria-hidden className="size-3.5" />
                {t('compare.meta', { from: step.comparison.from_version, to: step.comparison.to_version, when: f.dateTime(step.comparison.created_at), who: step.comparison.actor ?? '' })}
              </span>
            )}
          </p>
        )}
      </div>
    </li>
  );
}

/** Inherent and residual level of every version, as two step lines. */
function LevelHistory({ versions }: { versions: Version[] }) {
  const { t, i18n } = useTranslation('risk');
  const f = useFormat();
  const ordered = [...versions].sort((a, b) => a.version - b.version);
  if (ordered.length < 2) return null;
  const rtl = i18n.dir() === 'rtl';
  const width = 720;
  const height = 150;
  const left = 92;
  const right = 24;
  const top = 8;
  const bandHeight = 28;
  const plot = width - left - right;
  const xOf = (i: number) => {
    const v = left + (ordered.length === 1 ? plot / 2 : (plot * i) / (ordered.length - 1));
    return rtl ? width - v : v;
  };
  const yOf = (level: RiskLevel, offset: number) => top + (LEVELS.length - 1 - LEVELS.indexOf(level)) * bandHeight + bandHeight / 2 + offset;
  const line = (key: 'inherent_level' | 'residual_level', offset: number) =>
    ordered.map((v, i) => `${i === 0 ? 'M' : 'H'} ${xOf(i)}${i === 0 ? ` ${yOf(v[key], offset)}` : ` V ${yOf(v[key], offset)}`}`).join(' ');
  return (
    <figure className="flex flex-col gap-2">
      <svg viewBox={`0 0 ${width} ${height}`} className="h-auto w-full" role="img" aria-label={t('steps.history_label')}>
        {LEVELS.map((level, i) => (
          <g key={level}>
            <rect x={rtl ? right : left - 8} y={top + (LEVELS.length - 1 - i) * bandHeight} width={plot + 8} height={bandHeight} fill={BAND[level]} opacity={0.6} />
            <text x={rtl ? width - (left - 14) : left - 14} y={top + (LEVELS.length - 1 - i) * bandHeight + bandHeight / 2} dominantBaseline="middle" textAnchor="end" direction={rtl ? 'rtl' : 'ltr'} fontSize={10} fill="var(--c-fg-muted)">
              {t(`level.${level}`)}
            </text>
          </g>
        ))}
        <path d={line('inherent_level', -4)} fill="none" stroke="var(--c-fg-subtle)" strokeWidth={1.5} strokeDasharray="4 3" />
        <path d={line('residual_level', 4)} fill="none" stroke="var(--c-primary)" strokeWidth={2.25} />
        {ordered.map((v, i) => (
          <g key={v.version}>
            <circle cx={xOf(i)} cy={yOf(v.residual_level, 4)} r={3.5} fill="var(--c-primary)">
              <title>{`v${v.version} · ${t(`trigger.${v.trigger}`, { defaultValue: v.trigger })} · ${f.dateTime(v.created_at)}`}</title>
            </circle>
            <text x={xOf(i)} y={height - 6} textAnchor="middle" fontSize={10} fill="var(--c-fg-subtle)">{`v${v.version}`}</text>
          </g>
        ))}
      </svg>
      <figcaption className="flex flex-wrap gap-4 text-xs text-fg-muted">
        <span className="inline-flex items-center gap-1.5">
          <svg aria-hidden width="20" height="6">
            <line x1="0" y1="3" x2="20" y2="3" stroke="var(--c-primary)" strokeWidth="2.25" />
          </svg>
          {t('steps.history_residual')}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg aria-hidden width="20" height="6">
            <line x1="0" y1="3" x2="20" y2="3" stroke="var(--c-fg-subtle)" strokeWidth="1.5" strokeDasharray="4 3" />
          </svg>
          {t('steps.history_inherent')}
        </span>
      </figcaption>
    </figure>
  );
}

export function BeforeAfterView({ detail }: { detail: AssessmentDetail }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const steps = useAssessmentSteps(detail.summary.id);
  const [active, setActive] = useState<number | null>(null);
  const data = steps.data;
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader
          icon={<GitCompareArrows />}
          title={t('steps.title')}
          description={t('steps.description')}
          actions={
            data ? (
              <span className="flex items-center gap-1.5">
                <LevelBadge level={data.inherent_level} size="sm" />
                <ArrowRight aria-hidden className="flip-rtl size-3.5 text-fg-subtle" />
                <LevelBadge level={data.residual_level} size="sm" />
                {data.projected_level && data.projected_level !== data.residual_level && (
                  <>
                    <ArrowRight aria-hidden className="flip-rtl size-3.5 text-fg-subtle" />
                    <Badge size="sm" variant="provisional" tone="neutral">
                      {t('steps.projected_short', { level: t(`level.${data.projected_level}`) })}
                    </Badge>
                  </>
                )}
              </span>
            ) : undefined
          }
        />
        <CardBody className="flex flex-col gap-4">
          {steps.isLoading || !data ? (
            <Skeleton className="h-64 w-full" />
          ) : (
            <>
              {!data.consistent && <Banner tone="danger">{t('steps.inconsistent')}</Banner>}
              <StepChart steps={data.steps} active={active} onActive={setActive} />
              <div className="flex flex-wrap gap-4 text-xs text-fg-muted">
                <span className="inline-flex items-center gap-1.5">
                  <svg aria-hidden width="20" height="6">
                    <line x1="0" y1="3" x2="20" y2="3" stroke="var(--c-primary)" strokeWidth="2.5" />
                  </svg>
                  {t('steps.legend_evidenced')}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <svg aria-hidden width="20" height="6">
                    <line x1="0" y1="3" x2="20" y2="3" stroke="var(--c-fg-subtle)" strokeWidth="1.75" strokeDasharray="6 4" />
                  </svg>
                  {t('steps.legend_planned')}
                </span>
                <span className="num">{t('steps.legend_axis')}</span>
              </div>
              <details className="rounded-md border border-line bg-surface-2 px-3 py-2 text-sm">
                <summary className="flex cursor-pointer items-center gap-2 font-medium text-fg">
                  <Info aria-hidden className="size-4 text-primary" />
                  {t('steps.how.title')}
                </summary>
                <p className="mt-2 text-fg-muted">{t('steps.how.body')}</p>
              </details>
              <ol className="flex flex-col gap-2">
                {data.steps.map((s, i) => (
                  <StepRow key={`${s.kind}-${s.mitigation_id ?? i}`} step={s} index={i} active={active === i} onActive={setActive} />
                ))}
              </ol>
              {data.not_counted.length > 0 && (
                <div className="rounded-md border border-dashed border-line-strong p-3">
                  <p className="text-sm font-medium text-fg">{t('steps.not_counted')}</p>
                  <ul className="mt-1 flex flex-col gap-1 text-sm text-fg-muted">
                    {data.not_counted.map((n) => (
                      <li key={n.mitigation_id}>
                        {f.l10n(n.title)} · {f.l10n(n.reason_text)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title={t('steps.history_title')} description={t('steps.history_description')} />
        <CardBody className="flex flex-col gap-4">
          <LevelHistory versions={detail.versions} />
          {detail.comparisons.length === 0 ? (
            <EmptyState compact icon={<GitCompareArrows />} title={t('compare.empty.title')} description={t('compare.empty.body')} />
          ) : (
            <ol className="relative flex flex-col gap-3 border-s border-line ps-5">
              {detail.comparisons.map((c) => (
                <li key={c.id} className="relative">
                  <span
                    aria-hidden
                    className={cn(
                      'absolute -start-[1.6rem] top-4 size-2.5 rounded-full ring-4 ring-surface',
                      c.change === 'lowered' ? 'bg-success' : c.change === 'raised' ? 'bg-danger' : 'bg-neutral',
                    )}
                  />
                  <BeforeAfter comparison={c} />
                </li>
              ))}
            </ol>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
