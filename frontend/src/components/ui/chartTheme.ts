/**
 * Shared Recharts styling. Values are CSS variables, so charts follow light/dark automatically
 * (SVG presentation attributes accept var()). Assign series slots in fixed order; never cycle them.
 */
export const chartColors = {
  series: [
    'var(--c-chart-1)',
    'var(--c-chart-2)',
    'var(--c-chart-3)',
    'var(--c-chart-4)',
    'var(--c-chart-5)',
    'var(--c-chart-6)',
    'var(--c-chart-7)',
    'var(--c-chart-8)',
  ],
  /** Ordered severity ramp for classification / risk levels (matches the badges). */
  severity: ['var(--c-sev0-dot)', 'var(--c-sev1-dot)', 'var(--c-sev2-dot)', 'var(--c-sev3-dot)'],
  status: {
    good: 'var(--c-success)',
    warning: 'var(--c-warning)',
    danger: 'var(--c-danger)',
    info: 'var(--c-info)',
  },
  grid: 'var(--c-line)',
  axis: 'var(--c-fg-subtle)',
  text: 'var(--c-fg-muted)',
  surface: 'var(--c-surface)',
} as const;

/** Props to spread on Recharts axes for recessive, token-based styling. */
export const axisProps = {
  stroke: chartColors.grid,
  tick: { fill: chartColors.text, fontSize: 12 },
  tickLine: false,
  axisLine: { stroke: chartColors.grid },
} as const;

export const gridProps = {
  stroke: chartColors.grid,
  strokeDasharray: '0',
  vertical: false,
} as const;
