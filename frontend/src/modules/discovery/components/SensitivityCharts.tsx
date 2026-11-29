import { Bar, BarChart, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { axisProps, chartColors } from '@/components/ui';

const PDPL_ORDER = ['non_personal', 'personal', 'sensitive'] as const;
const NDMO_ORDER = ['public', 'confidential', 'secret', 'top_secret'] as const;
const PDPL_COLORS = [chartColors.severity[0], 'var(--c-info)', chartColors.severity[3]];

const tooltipStyle = {
  backgroundColor: chartColors.surface,
  border: `1px solid ${chartColors.grid}`,
  borderRadius: 8,
  fontSize: 12,
  color: 'var(--c-fg)',
};

/** PDPL category share (donut) with a legend that carries the numbers (colour is never alone). */
export function PdplDonut({ counts }: { counts: Record<string, number> }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const data = PDPL_ORDER.map((key, i) => ({ key, name: t(`labels:pdpl.${key}`), value: counts[key] ?? 0, color: PDPL_COLORS[i] }));
  const total = data.reduce((s, d) => s + d.value, 0);
  return (
    <div className="flex flex-col items-center gap-4 sm:flex-row">
      <div className="relative h-44 w-44 shrink-0" role="img" aria-label={t('home.chart_pdpl')}>
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie data={data} dataKey="value" nameKey="name" innerRadius="62%" outerRadius="100%" stroke={chartColors.surface} strokeWidth={2} isAnimationActive={false}>
              {data.map((d) => (
                <Cell key={d.key} fill={d.color} />
              ))}
            </Pie>
            <Tooltip contentStyle={tooltipStyle} formatter={(v) => f.number(Number(v))} />
          </PieChart>
        </ResponsiveContainer>
        <div className="pointer-events-none absolute inset-0 grid place-items-center text-center">
          <div>
            <p className="num text-xl font-semibold text-fg">{f.number(total)}</p>
            <p className="text-xs text-fg-muted">{t('home.columns')}</p>
          </div>
        </div>
      </div>
      <ul className="flex w-full flex-col gap-2">
        {data.map((d) => (
          <li key={d.key} className="flex items-center gap-2 text-sm">
            <span aria-hidden className="size-2.5 rounded-xs" style={{ backgroundColor: d.color }} />
            <span className="text-fg">{d.name}</span>
            <span className="num ms-auto font-medium text-fg">{f.number(d.value)}</span>
            <span className="num w-12 text-end text-xs text-fg-muted">{total ? f.percent(d.value / total) : '—'}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Columns per NDMO level (ordered severity ramp). */
export function NdmoBars({ counts }: { counts: Record<string, number> }) {
  const { t, i18n } = useTranslation('discovery');
  const f = useFormat();
  // SVG text anchors break under an inherited RTL direction: draw in LTR, mirror the axes in Arabic.
  const rtl = i18n.dir() === 'rtl';
  const data = NDMO_ORDER.map((key, i) => ({ key, name: t(`labels:ndmo.${key}`), value: counts[key] ?? 0, color: chartColors.severity[i] }));
  return (
    <div dir="ltr" className="h-44 w-full" role="img" aria-label={t('home.chart_ndmo')}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: rtl ? 4 : 16, bottom: 4, left: rtl ? 16 : 4 }}>
          <XAxis type="number" {...axisProps} reversed={rtl} allowDecimals={false} tickFormatter={(v: number) => f.number(v)} />
          <YAxis type="category" dataKey="name" {...axisProps} orientation={rtl ? 'right' : 'left'} width={92} />
          <Tooltip contentStyle={tooltipStyle} cursor={{ fill: 'var(--c-surface-2)' }} formatter={(v) => f.number(Number(v))} />
          <Bar dataKey="value" name={t('home.columns')} radius={rtl ? [4, 0, 0, 4] : [0, 4, 4, 0]} isAnimationActive={false}>
            {data.map((d) => (
              <Cell key={d.key} fill={d.color} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
