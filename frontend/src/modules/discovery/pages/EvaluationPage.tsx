import { useMemo, useState } from 'react';
import { FlaskConical, Info, ShieldAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import {
  Badge,
  Banner,
  Card,
  CardBody,
  CardHeader,
  DataTable,
  EmptyState,
  PageHeader,
  PdplBadge,
  Select,
  Skeleton,
  StatTile,
  TabPanel,
  Tabs,
  Tooltip,
  cn,
  type Column,
} from '@/components/ui';
import { useEvaluation } from '../api';
import { AiStatusCard } from '../components/AiStatusCard';
import { ApproachSwatch, ConfusionMatrix, IntervalStrip, ReliabilityChart } from '../components/EvaluationCharts';
import { useApproachName } from '../lib/evaluation';
import { ModuleNav } from '../components/ModuleNav';
import { useReasonText, useTaxonomyNames } from '../lib/text';
import type { EvalApproach, EvalMetricKey, EvalMiss } from '../types';

const METRICS: EvalMetricKey[] = [
  'pdpl_accuracy',
  'sensitive_recall',
  'personal_or_sensitive_recall',
  'over_flag_rate',
  'under_flag_rate',
  'type_accuracy',
  'ndmo_accuracy',
  'review_share',
];
const LOWER_IS_BETTER = new Set<EvalMetricKey>(['over_flag_rate', 'under_flag_rate', 'review_share']);

function HowWeMeasure() {
  const { t } = useTranslation('discovery');
  return (
    <Card>
      <CardHeader icon={<Info />} title={t('evaluation.how_title')} />
      <CardBody>
        <ul className="flex flex-col gap-2 text-sm text-fg">
          {(['held_out', 'frozen', 'no_tuning', 'raise_only', 'ci', 'masking'] as const).map((k) => (
            <li key={k} className="flex gap-2">
              <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-primary" />
              <span>{t(`evaluation.how.${k}`)}</span>
            </li>
          ))}
        </ul>
      </CardBody>
    </Card>
  );
}

/** Rows = metrics; one column per approach (value, 95% interval, paired change vs rules). */
function MetricTable({ approaches, dataset }: { approaches: EvalApproach[]; dataset: string }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const name = useApproachName();
  const pct = (v: number | null | undefined) => (v == null ? '—' : f.percent(v, 1));
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[720px] text-sm">
        <caption className="sr-only">{t('evaluation.table_caption')}</caption>
        <thead>
          <tr className="border-b border-line text-xs text-fg-muted">
            <th scope="col" className="py-2 pe-3 text-start font-medium">
              {t('evaluation.metric')}
            </th>
            {approaches.map((a, i) => (
              <th key={a.approach} scope="col" className="px-3 py-2 text-start font-medium">
                <span className="inline-flex items-center gap-1.5">
                  <ApproachSwatch index={i} />
                  <span dir="auto">{name(a)}</span>
                </span>
              </th>
            ))}
            <th scope="col" className="w-48 ps-3 py-2 text-start font-medium">
              {t('evaluation.intervals')}
            </th>
          </tr>
        </thead>
        <tbody>
          {METRICS.map((metric) => (
            <tr key={metric} className="border-b border-line last:border-b-0">
              <th scope="row" className="py-2.5 pe-3 text-start align-top font-medium text-fg">
                <Tooltip content={t(`evaluation.metric_help.${metric}`)}>
                  <span tabIndex={0} className="cursor-help underline decoration-line-strong decoration-dotted underline-offset-4">
                    {t(`evaluation.metrics.${metric}`)}
                  </span>
                </Tooltip>
                {LOWER_IS_BETTER.has(metric) && <span className="block text-xs font-normal text-fg-subtle">{t('evaluation.lower_better')}</span>}
              </th>
              {approaches.map((a) => {
                const block = a.datasets[dataset];
                if (!block) {
                  return (
                    <td key={a.approach} className="px-3 py-2.5 align-top text-fg-subtle">
                      —
                    </td>
                  );
                }
                const ci = block.ci[metric];
                const count = block.counts[metric];
                const delta = block.delta_vs_rules?.[metric];
                return (
                  <td key={a.approach} className="px-3 py-2.5 align-top">
                    <div className="num font-semibold text-fg">{pct(block.metrics[metric])}</div>
                    <div className="num text-xs text-fg-muted">
                      {ci ? <span dir="ltr">{`[${f.percent(ci[0], 1)} – ${f.percent(ci[1], 1)}]`}</span> : ''}
                      {count ? <span className="ms-1 text-fg-subtle">({f.number(count[0])}/{f.number(count[1])})</span> : null}
                    </div>
                    {delta && (
                      <Tooltip content={delta.ci ? t('evaluation.delta_help', { low: f.percent(delta.ci[0], 1), high: f.percent(delta.ci[1], 1) }) : ''}>
                        <span
                          tabIndex={0}
                          className={cn(
                            'num mt-0.5 inline-block rounded-sm px-1 text-xs',
                            delta.delta === 0
                              ? 'text-fg-subtle'
                              : delta.better
                                ? 'bg-success-soft text-success-strong'
                                : 'bg-danger-soft text-danger-strong',
                          )}
                        >
                          {delta.delta > 0 ? '+' : delta.delta < 0 ? '−' : '±'}
                          {f.number(Math.abs(delta.delta) * 100, { maximumFractionDigits: 1 })} {t('evaluation.pts')}
                          {delta.significant ? ' *' : ''}
                        </span>
                      </Tooltip>
                    )}
                  </td>
                );
              })}
              <td className="ps-3 py-3 align-top">
                <IntervalStrip
                  items={approaches.map((a, index) => ({
                    index,
                    label: name(a),
                    value: a.datasets[dataset]?.metrics[metric] ?? null,
                    ci: a.datasets[dataset]?.ci[metric] ?? null,
                  }))}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-fg-subtle">{t('evaluation.table_note')}</p>
    </div>
  );
}

function MissesTable({ misses }: { misses: EvalMiss[] }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const names = useTaxonomyNames();
  const reasonText = useReasonText();
  const columns: Column<EvalMiss>[] = [
    {
      id: 'key',
      header: t('evaluation.miss_column'),
      cell: (m) => (
        <code dir="ltr" className="text-xs break-all">
          {m.key}
        </code>
      ),
      width: '26%',
    },
    {
      id: 'kind',
      header: t('evaluation.miss_kind'),
      cell: (m) => (
        <Badge size="sm" tone={m.kind === 'under_flag' ? 'danger' : m.kind === 'over_flag' ? 'warning' : 'neutral'}>
          {t(`evaluation.kinds.${m.kind}`)}
        </Badge>
      ),
    },
    {
      id: 'gold',
      header: t('evaluation.miss_gold'),
      cell: (m) => (
        <span className="flex flex-col items-start gap-1">
          <PdplBadge value={m.gold.pdpl} size="sm" />
          <span className="text-xs text-fg-muted">{names.typeName(m.gold.type)}</span>
        </span>
      ),
    },
    {
      id: 'pred',
      header: t('evaluation.miss_pred'),
      cell: (m) => (
        <span className="flex flex-col items-start gap-1">
          <PdplBadge value={m.pred.pdpl} size="sm" />
          <span className="text-xs text-fg-muted">
            {names.typeName(m.pred.type)} · <span className="num">{f.percent(m.certainty)}</span>
          </span>
        </span>
      ),
    },
    {
      id: 'why',
      header: t('evaluation.miss_why'),
      cell: (m) => (
        <div className="flex flex-col gap-1 text-xs text-fg-muted">
          {m.reasons.slice(0, 3).map((r, i) => {
            const reason = typeof r === 'string' ? { key: r, params: {} } : r;
            return <span key={`${reason.key}-${i}`}>{reasonText(reason)}</span>;
          })}
          {m.ai && (
            <span className="text-fg">
              {t('evaluation.ai_said', { type: names.typeName(m.ai.type), pdpl: t(`labels:pdpl.${m.ai.pdpl ?? 'personal'}`) })}
              {m.ai.rationale && (
                <span dir="ltr" className="block text-fg-muted italic">
                  “{m.ai.rationale}”
                </span>
              )}
            </span>
          )}
        </div>
      ),
      width: '34%',
    },
  ];
  return <DataTable columns={columns} rows={misses} getRowId={(m) => m.key} caption={t('evaluation.misses_caption')} empty={t('evaluation.no_misses')} />;
}

function DatasetPanel({ approaches, dataset }: { approaches: EvalApproach[]; dataset: string }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const name = useApproachName();
  const withData = approaches.filter((a) => a.datasets[dataset]);
  const [missApproach, setMissApproach] = useState(withData[withData.length - 1]?.approach ?? '');
  const missBlock = withData.find((a) => a.approach === missApproach)?.datasets[dataset];
  const first = withData[0]?.datasets[dataset];
  return (
    <div className="flex flex-col gap-5">
      <p className="text-sm text-fg-muted">{t(`evaluation.datasets.${dataset}.note`, { defaultValue: '' })}</p>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile label={t('evaluation.kpi_columns')} value={f.number(first?.columns ?? 0)} />
        {withData
          .filter((a) => a.model)
          .slice(0, 3)
          .map((a) => {
            const ai = a.datasets[dataset]?.ai;
            return (
              <StatTile
                key={a.approach}
                label={t('evaluation.kpi_ai', { model: a.model })}
                value={f.number(ai?.calls ?? 0)}
                unit={t('evaluation.calls')}
                hint={t('evaluation.kpi_ai_hint', {
                  sent: ai?.share_sent != null ? f.percent(ai.share_sent) : '—',
                  latency: ai?.latency_mean_s != null ? f.number(ai.latency_mean_s, { maximumFractionDigits: 1 }) : '—',
                  p95: ai?.latency_p95_s != null ? f.number(ai.latency_p95_s, { maximumFractionDigits: 1 }) : '—',
                  raised: f.number(ai?.columns_raised ?? 0),
                })}
              />
            );
          })}
      </div>

      <Card>
        <CardHeader title={t('evaluation.compare_title')} description={t('evaluation.compare_description')} />
        <CardBody>
          <MetricTable approaches={withData} dataset={dataset} />
        </CardBody>
      </Card>

      <div className="grid gap-5 xl:grid-cols-2">
        <Card>
          <CardHeader title={t('evaluation.confusion_title')} description={t('evaluation.confusion_description')} />
          <CardBody className="grid gap-5 md:grid-cols-2 xl:grid-cols-1 2xl:grid-cols-2">
            {withData.map((a, i) => {
              const block = a.datasets[dataset];
              return block ? (
                <section key={a.approach}>
                  <h4 className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-fg">
                    <ApproachSwatch index={approaches.indexOf(a) >= 0 ? approaches.indexOf(a) : i} />
                    <span dir="auto">{name(a)}</span>
                  </h4>
                  <ConfusionMatrix result={block} />
                </section>
              ) : null;
            })}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title={t('evaluation.reliability_title')} description={t('evaluation.reliability_description')} />
          <CardBody>
            <ReliabilityChart approaches={approaches} dataset={dataset} />
            <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-muted">
              {withData.map((a) => {
                const block = a.datasets[dataset];
                if (!block) return null;
                return (
                  <li key={a.approach}>
                    <span dir="auto">{name(a)}</span>: {t('evaluation.ece', { value: f.number(block.ece, { maximumFractionDigits: 3 }) })} ·{' '}
                    {block.calibrated_for
                      ? block.calibrated_for === 'rules'
                        ? t('ai.calibrated_rules')
                        : t('ai.calibrated_for', { model: block.calibrated_for })
                      : t('ai.uncalibrated')}
                  </li>
                );
              })}
            </ul>
          </CardBody>
        </Card>
      </div>

      <Card>
        <CardHeader
          icon={<ShieldAlert />}
          title={t('evaluation.misses_title')}
          description={
            missBlock
              ? t('evaluation.misses_description', {
                  under: f.number(missBlock.miss_counts.under_flag),
                  over: f.number(missBlock.miss_counts.over_flag),
                  type: f.number(missBlock.miss_counts.wrong_type),
                })
              : undefined
          }
          actions={
            <Select
              aria-label={t('evaluation.misses_for')}
              className="w-56"
              value={missApproach}
              onChange={(e) => setMissApproach(e.target.value)}
              options={withData.map((a) => ({ value: a.approach, label: name(a) }))}
            />
          }
        />
        <CardBody>{missBlock ? <MissesTable misses={missBlock.misses} /> : null}</CardBody>
      </Card>
    </div>
  );
}

/** Headline: PDPL accuracy, sensitive recall and over-flag per dataset and approach. */
function AtAGlance({ approaches, datasets }: { approaches: EvalApproach[]; datasets: string[] }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const name = useApproachName();
  const keys: EvalMetricKey[] = ['pdpl_accuracy', 'sensitive_recall', 'over_flag_rate'];
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <caption className="sr-only">{t('evaluation.glance_title')}</caption>
        <thead>
          <tr className="border-b border-line text-xs text-fg-muted">
            <th scope="col" className="py-2 pe-3 text-start font-medium">
              {t('evaluation.approach')}
            </th>
            {datasets.map((d) => (
              <th key={d} scope="col" colSpan={keys.length} className="border-s border-line px-3 py-2 text-start font-medium">
                {t(`evaluation.datasets.${d}.name`, { defaultValue: d })}
              </th>
            ))}
          </tr>
          <tr className="border-b border-line text-xs text-fg-subtle">
            <th scope="col" />
            {datasets.map((d) =>
              keys.map((k, i) => (
                <th key={`${d}-${k}`} scope="col" className={cn('px-3 py-1 text-start font-normal', i === 0 && 'border-s border-line')}>
                  {t(`evaluation.short.${k}`)}
                </th>
              )),
            )}
          </tr>
        </thead>
        <tbody>
          {approaches.map((a, index) => (
            <tr key={a.approach} className="border-b border-line last:border-b-0">
              <th scope="row" className="py-2 pe-3 text-start font-medium text-fg">
                <span className="inline-flex items-center gap-1.5">
                  <ApproachSwatch index={index} />
                  <span dir="auto">{name(a)}</span>
                </span>
              </th>
              {datasets.map((d) =>
                keys.map((k, i) => {
                  const v = a.datasets[d]?.metrics[k];
                  const delta = a.datasets[d]?.delta_vs_rules?.[k];
                  return (
                    <td key={`${d}-${k}`} className={cn('num px-3 py-2', i === 0 && 'border-s border-line')}>
                      {v == null ? '—' : f.percent(v, 1)}
                      {delta?.significant && (
                        <span className={cn('ms-1 text-xs', delta.better ? 'text-success-strong' : 'text-danger-strong')}>
                          {delta.better ? '▲' : '▼'}
                        </span>
                      )}
                    </td>
                  );
                }),
              )}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-fg-subtle">{t('evaluation.glance_note')}</p>
    </div>
  );
}

export default function EvaluationPage() {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const evaluation = useEvaluation();
  const data = evaluation.data;
  const datasets = useMemo(() => (data?.datasets ?? []).map((d) => d.key), [data]);
  const [tab, setTab] = useState<string | undefined>(undefined);
  const generated = data?.approaches.map((a) => a.generated_at).sort().at(-1);

  return (
    <div>
      <PageHeader icon={<FlaskConical />} title={t('evaluation.title')} description={t('evaluation.description')} />
      <ModuleNav />
      <div className="mb-5 grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <AiStatusCard />
        <HowWeMeasure />
      </div>
      {evaluation.isPending ? (
        <Skeleton className="h-96" />
      ) : !data?.available ? (
        <Card>
          <EmptyState icon={<FlaskConical />} title={t('evaluation.empty_title')} description={t('evaluation.empty_body')} />
        </Card>
      ) : (
        <div className="flex flex-col gap-5">
          <Banner tone="info" title={t('evaluation.finding_title')}>
            {t('evaluation.finding_body')}
          </Banner>
          <Card>
            <CardHeader
              title={t('evaluation.glance_title')}
              description={t('evaluation.glance_description', { date: generated ? f.dateTime(generated) : '—' })}
            />
            <CardBody>
              <AtAGlance approaches={data.approaches} datasets={datasets} />
            </CardBody>
          </Card>
          <Tabs
            label={t('evaluation.datasets_label')}
            value={tab ?? datasets[0]}
            onValueChange={setTab}
            items={(data.datasets ?? []).map((d) => ({
              value: d.key,
              label: t(`evaluation.datasets.${d.key}.name`, { defaultValue: d.key }),
              count: d.columns,
            }))}
          >
            {datasets.map((d) => (
              <TabPanel key={d} value={d}>
                <DatasetPanel approaches={data.approaches} dataset={d} />
              </TabPanel>
            ))}
          </Tabs>
        </div>
      )}
    </div>
  );
}
