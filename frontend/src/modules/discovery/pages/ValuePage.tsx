import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Gauge, TrendingDown } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Button, Card, CardBody, EmptyState, PageHeader, PdplBadge, Select, Skeleton, cn } from '@/components/ui';
import { useQuality, useSources } from '../api';
import { ValueLevelBadge } from '../components/Badges';
import { ModuleNav } from '../components/ModuleNav';
import { IssueList, QualityBars } from '../components/ProfilePanel';
import { RestrictionList } from '../components/Restrictions';
import { useFindingText } from '../lib/text';
import type { TableQuality } from '../types';

function ValueCard({ row, highlighted }: { row: TableQuality; highlighted: boolean }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const finding = useFindingText();
  const value = row.value;
  const reasons = [...(value.reasons ?? [])].sort((a, b) => (b.impact ?? 0) - (a.impact ?? 0));
  const statement = value.statement ? f.l10n(value.statement) : '';
  return (
    <Card id={`table-${row.table_id}`} className={cn(highlighted && 'ring-2 ring-primary')}>
      <CardBody className="flex flex-col gap-4 pt-4">
        <div className="flex flex-wrap items-center gap-2">
          <Link to={`/m/discovery/catalog?source_id=${row.source_id}&table_id=${row.table_id}`} dir="ltr" className="font-mono text-md font-semibold text-fg hover:text-primary hover:underline">
            {row.schema_name ? `${row.schema_name}.` : ''}
            {row.table_name}
          </Link>
          <PdplBadge value={row.pdpl_max} />
          <span className="text-xs text-fg-muted">{row.source_name}</span>
          <span className="ms-auto flex items-center gap-3">
            {row.row_estimate != null && <span className="num text-xs text-fg-muted">{t('value.rows', { value: f.number(row.row_estimate) })}</span>}
            <ValueLevelBadge level={value.level} score={value.score} />
          </span>
        </div>
        {statement && <p className="rounded-md border-s-4 border-warning bg-surface-2 px-3 py-2 text-sm text-fg">{statement}</p>}
        <div className="grid gap-6 lg:grid-cols-3">
          <section>
            <h3 className="mb-2 text-sm font-semibold text-fg">{t('value.quality_title')}</h3>
            <QualityBars quality={row.quality} compact />
          </section>
          <section>
            <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-fg">
              <TrendingDown aria-hidden className="size-4 text-warning" />
              {t('value.why_title')}
            </h3>
            {reasons.length ? (
              <ul className="flex flex-col gap-1.5 text-sm">
                {reasons.map((r, i) => (
                  <li key={`${r.key}-${i}`} className="grid grid-cols-[minmax(0,1fr)_3rem] gap-2">
                    <span className="text-fg">{finding('value_reasons', r.key, r.params ?? {})}</span>
                    {r.impact != null && <span className="num text-end font-medium text-danger-strong"><bdi dir="ltr">−{f.number(r.impact)}</bdi></span>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-fg-muted">{t('value.no_reasons')}</p>
            )}
          </section>
          <section>
            <h3 className="mb-2 text-sm font-semibold text-fg">{t('value.restrictions_title')}</h3>
            <RestrictionList restrictions={row.restrictions} />
          </section>
        </div>
        {(row.quality.issues ?? []).length > 0 && (
          <details className="rounded-md border border-line px-3 py-2">
            <summary className="cursor-pointer text-sm font-medium text-fg">{t('value.issues_title', { value: f.number(row.quality.issues?.length ?? 0) })}</summary>
            <div className="mt-2">
              <IssueList quality={row.quality} showColumn />
            </div>
          </details>
        )}
      </CardBody>
    </Card>
  );
}

export default function ValuePage() {
  const { t } = useTranslation('discovery');
  const sources = useSources();
  const [params] = useSearchParams();
  const focusTable = params.get('table_id');
  const [sourceId, setSourceId] = useState(params.get('source_id') ?? '');
  const [onlyReduced, setOnlyReduced] = useState(false);
  const quality = useQuality(sourceId || undefined);

  const rows = useMemo(() => {
    const list = [...(quality.data ?? [])].sort((a, b) => (a.value.score ?? 100) - (b.value.score ?? 100));
    const filtered = onlyReduced ? list.filter((r) => (r.value.score ?? 100) < 80) : list;
    if (!focusTable) return filtered;
    const focus = filtered.find((r) => r.table_id === focusTable);
    return focus ? [focus, ...filtered.filter((r) => r !== focus)] : filtered;
  }, [quality.data, onlyReduced, focusTable]);

  return (
    <div>
      <PageHeader
        icon={<Gauge />}
        title={t('value.title')}
        description={t('value.description')}
        actions={
          <>
            <Button variant={onlyReduced ? 'subtle' : 'secondary'} onClick={() => setOnlyReduced((v) => !v)} aria-pressed={onlyReduced}>
              {t('value.only_reduced')}
            </Button>
            <Select
              aria-label={t('filters.source')}
              className="w-56"
              value={sourceId}
              onChange={(e) => setSourceId(e.target.value)}
              placeholder={t('catalog.all_sources')}
              options={(sources.data ?? []).map((x) => ({ value: x.id, label: x.name }))}
            />
          </>
        }
      />
      <ModuleNav />
      {quality.isPending ? (
        <div className="flex flex-col gap-4">
          <Skeleton className="h-48" />
          <Skeleton className="h-48" />
        </div>
      ) : rows.length === 0 ? (
        <Card>
          <EmptyState icon={<Gauge />} title={t('value.empty_title')} description={t('value.empty_body')} />
        </Card>
      ) : (
        <div className="flex flex-col gap-4">
          {rows.map((row) => (
            <ValueCard key={row.table_id} row={row} highlighted={row.table_id === focusTable} />
          ))}
        </div>
      )}
    </div>
  );
}
