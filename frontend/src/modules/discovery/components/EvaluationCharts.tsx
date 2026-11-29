import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { axisProps, chartColors, cn, gridProps } from '@/components/ui';
import { approachColor, useApproachName } from '../lib/evaluation';
import type { EvalApproach, EvalDatasetResult, PdplCategory } from '../types';

const PDPL: PdplCategory[] = ['non_personal', 'personal', 'sensitive'];

const tooltipStyle = {
  backgroundColor: chartColors.surface,
  border: `1px solid ${chartColors.grid}`,
  borderRadius: 8,
  fontSize: 12,
  color: 'var(--c-fg)',
};

export function ApproachSwatch({ index }: { index: number }) {
  return <span aria-hidden className="inline-block size-2.5 shrink-0 rounded-xs" style={{ backgroundColor: approachColor(index) }} />;
}

/**
 * A 0-100% track with one dot + whisker (95% interval) per approach: the intervals show whether
 * two approaches really differ on this dataset.
 */
export function IntervalStrip({
  items,
}: {
  items: { index: number; label: string; value: number | null; ci: [number, number] | null }[];
}) {
  const f = useFormat();
  return (
    <div className="flex flex-col gap-1" role="img" aria-label={items.map((i) => `${i.label}: ${i.value == null ? '—' : f.percent(i.value, 1)}`).join('; ')}>
      {items.map((item) => (
        <div key={item.index} className="relative h-2.5 w-full rounded-full bg-surface-3">
          {item.ci && (
            <span
              className="absolute top-1/2 h-1 -translate-y-1/2 rounded-full opacity-50"
              style={{
                insetInlineStart: `${item.ci[0] * 100}%`,
                width: `${Math.max(0.5, (item.ci[1] - item.ci[0]) * 100)}%`,
                backgroundColor: approachColor(item.index),
              }}
            />
          )}
          {item.value != null && (
            <span
              className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-surface rtl:translate-x-1/2"
              style={{ insetInlineStart: `${item.value * 100}%`, backgroundColor: approachColor(item.index) }}
            />
          )}
        </div>
      ))}
    </div>
  );
}

/** Gold (rows) x predicted (columns) PDPL counts; the cell shade follows the row share. */
export function ConfusionMatrix({ result }: { result: EvalDatasetResult }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  return (
    <table className="w-full table-fixed border-separate border-spacing-0.5 text-sm">
      <caption className="sr-only">{t('evaluation.confusion_caption')}</caption>
      <thead>
        <tr>
          <th scope="col" className="w-[34%] p-1 text-start text-xs font-medium text-fg-muted">
            {t('evaluation.gold_vs_pred')}
          </th>
          {PDPL.map((p) => (
            <th key={p} scope="col" className="p-1 text-center text-xs font-medium text-fg-muted">
              {t(`labels:pdpl.${p}`)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {PDPL.map((gold) => {
          const row = result.confusion[gold] ?? { non_personal: 0, personal: 0, sensitive: 0 };
          const total = PDPL.reduce((s, p) => s + (row[p] ?? 0), 0);
          return (
            <tr key={gold}>
              <th scope="row" className="p-1 text-start text-xs font-medium text-fg">
                {t(`labels:pdpl.${gold}`)}
              </th>
              {PDPL.map((pred) => {
                const n = row[pred] ?? 0;
                const share = total ? n / total : 0;
                const correct = gold === pred;
                const under = PDPL.indexOf(pred) < PDPL.indexOf(gold);
                return (
                  <td
                    key={pred}
                    className={cn(
                      'relative rounded-sm p-2 text-center',
                      correct ? 'text-fg' : under ? 'text-danger-strong' : 'text-fg',
                    )}
                  >
                    <span
                      aria-hidden
                      className={cn('absolute inset-0 rounded-sm', correct ? 'bg-success' : under ? 'bg-danger' : 'bg-warning')}
                      style={{ opacity: n ? 0.1 + 0.45 * share : 0.04 }}
                    />
                    <span className="num relative font-medium">{f.number(n)}</span>
                    {n > 0 && <span className="num relative ms-1 text-xs text-fg-muted">{f.percent(share)}</span>}
                  </td>
                );
              })}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** Mean certainty vs observed PDPL accuracy per certainty bin; the diagonal is perfect calibration. */
export function ReliabilityChart({ approaches, dataset }: { approaches: EvalApproach[]; dataset: string }) {
  const { t, i18n } = useTranslation('discovery');
  const f = useFormat();
  const name = useApproachName();
  const rtl = i18n.dir() === 'rtl';
  const series = approaches
    .map((a, index) => ({ a, index, bins: a.datasets[dataset]?.reliability ?? [] }))
    .filter((s) => s.bins.length > 0);
  return (
    <div className="h-72 w-full" role="img" aria-label={t('evaluation.reliability_aria')}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart margin={{ top: 8, right: 16, bottom: 20, left: 0 }}>
          <CartesianGrid {...gridProps} vertical />
          <XAxis
            type="number"
            dataKey="certainty"
            domain={[0, 1]}
            ticks={[0, 0.2, 0.4, 0.6, 0.8, 1]}
            reversed={rtl}
            tickFormatter={(v: number) => f.percent(v)}
            label={{ value: t('evaluation.axis_certainty'), position: 'insideBottom', offset: -12, fill: chartColors.text, fontSize: 12 }}
            {...axisProps}
          />
          <YAxis
            type="number"
            domain={[0, 1]}
            ticks={[0, 0.25, 0.5, 0.75, 1]}
            orientation={rtl ? 'right' : 'left'}
            tickFormatter={(v: number) => f.percent(v)}
            width={48}
            {...axisProps}
          />
          <ReferenceLine
            segment={[
              { x: 0, y: 0 },
              { x: 1, y: 1 },
            ]}
            stroke={chartColors.axis}
            strokeDasharray="4 4"
            ifOverflow="extendDomain"
          />
          <Tooltip
            contentStyle={tooltipStyle}
            formatter={(value, _name, item) => {
              const payload = (item as { payload?: { n?: number } }).payload;
              return [`${f.percent(Number(value))} (${t('evaluation.bin_n', { n: f.number(payload?.n ?? 0) })})`, _name];
            }}
            labelFormatter={(v) => t('evaluation.tooltip_certainty', { value: f.percent(Number(v)) })}
          />
          <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 12 }} />
          {series.map((s) => (
            <Line
              key={s.a.approach}
              data={s.bins}
              dataKey="accuracy"
              name={name(s.a)}
              stroke={approachColor(s.index)}
              strokeWidth={2}
              dot={{ r: 4, strokeWidth: 2, stroke: chartColors.surface, fill: approachColor(s.index) }}
              activeDot={{ r: 6 }}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
