import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { KeyValueList, cn } from '@/components/ui';
import { useFindingText } from '../lib/text';
import type { ColumnProfileOut, QualityDimension, QualityOut } from '../types';

const DIMENSIONS: QualityDimension[] = ['completeness', 'validity', 'uniqueness', 'consistency', 'timeliness'];

function scoreTone(score: number): string {
  if (score >= 0.95) return 'bg-success';
  if (score >= 0.85) return 'bg-warning';
  return 'bg-danger';
}

/** One horizontal bar per data-quality dimension (score 0..1, or "not assessed"). */
export function QualityBars({ quality, compact = false }: { quality: QualityOut | null | undefined; compact?: boolean }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const scores = quality?.scores ?? {};
  return (
    <ul className={cn('flex flex-col', compact ? 'gap-1.5' : 'gap-2')}>
      {DIMENSIONS.map((dim) => {
        const score = scores[dim];
        return (
          <li key={dim} className="grid grid-cols-[7.5rem_1fr_3.5rem] items-center gap-3 text-sm">
            <span className="truncate text-fg-muted">{t(`dimensions.${dim}`)}</span>
            {score == null ? (
              <span className="col-span-2 text-xs text-fg-subtle">{t('quality.not_assessed')}</span>
            ) : (
              <>
                <span
                  role="meter"
                  aria-label={t(`dimensions.${dim}`)}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={Math.round(score * 100)}
                  className="h-2 overflow-hidden rounded-full bg-surface-3"
                >
                  <span className={cn('block h-full rounded-full', scoreTone(score))} style={{ width: `${Math.max(2, score * 100)}%` }} />
                </span>
                <span className="num text-end font-medium text-fg">{f.percent(score, score < 1 && score > 0.99 ? 1 : 0)}</span>
              </>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function IssueList({ quality, showColumn = false }: { quality: QualityOut | null | undefined; showColumn?: boolean }) {
  const { t } = useTranslation('discovery');
  const finding = useFindingText();
  const issues = quality?.issues ?? [];
  if (!issues.length) return <p className="text-sm text-fg-muted">{t('quality.no_issues')}</p>;
  return (
    <ul className="flex flex-col gap-1.5 text-sm">
      {issues.map((issue, i) => (
        <li key={`${issue.key}-${issue.column ?? ''}-${i}`} className="flex gap-2">
          <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-warning" />
          <span className="text-fg">
            {showColumn && issue.column && (
              <code dir="ltr" className="me-1.5 rounded-xs bg-surface-3 px-1 text-xs">
                {issue.column}
              </code>
            )}
            {finding('quality', issue.key, { ...(issue.params ?? {}), rate: issue.rate, count: issue.count, sample: issue.sample, column: issue.column })}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Column statistics and value shapes (never values). */
export function ProfilePanel({ profile }: { profile: ColumnProfileOut }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const num = (v: number | null | undefined) => (v == null ? '—' : f.number(v));
  const pct = (v: number | null | undefined) => (v == null ? '—' : f.percent(v, v > 0 && v < 0.1 ? 1 : 0));
  const shapes = profile.shapes ?? [];
  return (
    <div className="flex flex-col gap-4">
      <KeyValueList
        columns={2}
        items={[
          { key: 'rows', label: t('profile.rows'), value: <span className="num">{num(profile.rows)}</span> },
          { key: 'null_rate', label: t('profile.null_rate'), value: <span className="num">{pct(profile.null_rate)}</span> },
          { key: 'distinct', label: t('profile.distinct'), value: <span className="num">{num(profile.distinct)}</span> },
          { key: 'distinct_ratio', label: t('profile.distinct_ratio'), value: <span className="num">{pct(profile.distinct_ratio)}</span> },
          {
            key: 'length',
            label: t('profile.length'),
            value: (
              <span className="num">
                {profile.min_length == null ? '—' : `${num(profile.min_length)} – ${num(profile.max_length)}`}
                {profile.avg_length != null && <span className="ms-1 text-fg-muted">({t('profile.avg', { value: f.number(profile.avg_length, { maximumFractionDigits: 1 }) })})</span>}
              </span>
            ),
          },
          {
            key: 'sample',
            label: t('profile.sample'),
            value: (
              <span className="num">
                {num(profile.sample_size)} {profile.exact === false && <span className="text-xs text-fg-muted">{t('profile.sampled_stats')}</span>}
              </span>
            ),
          },
        ]}
      />
      {shapes.length > 0 && (
        <div>
          <h4 className="mb-2 text-sm font-medium text-fg">{t('profile.shapes')}</h4>
          <ul className="flex flex-col gap-1.5">
            {shapes.map((s) => (
              <li key={s.shape} className="grid grid-cols-[minmax(0,1fr)_6rem_3rem] items-center gap-3 text-sm">
                <code dir="ltr" className="truncate rounded-xs bg-surface-2 px-1.5 py-0.5 text-start font-mono text-xs text-fg">
                  {s.shape || '∅'}
                </code>
                <span aria-hidden className="h-1.5 overflow-hidden rounded-full bg-surface-3">
                  <span className="block h-full rounded-full bg-info" style={{ width: `${Math.max(3, s.share * 100)}%` }} />
                </span>
                <span className="num text-end text-xs text-fg-muted">{f.percent(s.share)}</span>
              </li>
            ))}
          </ul>
          <p className="mt-1.5 text-xs text-fg-subtle">{t('profile.shapes_help')}</p>
        </div>
      )}
    </div>
  );
}
