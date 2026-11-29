import { Link } from 'react-router-dom';
import { ArrowLeftRight, Table2, Waypoints } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { NotesBadge, noteRef } from '@/components/notes';
import { Badge, Card, CardBody, NdmoBadge, PdplBadge, Skeleton, Tooltip, buttonClasses } from '@/components/ui';
import { useTable } from '../api';
import { useTaxonomyNames } from '../lib/text';
import { ValueLevelBadge } from './Badges';
import { RestrictionChips } from './Restrictions';

/** Summary of the selected table: sensitivity, value, restrictions and relationships. */
export function TableHeaderCard({ tableId }: { tableId: string }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const names = useTaxonomyNames();
  const table = useTable(tableId);
  const data = table.data;
  if (table.isPending) return <Skeleton className="mb-4 h-28 w-full" />;
  if (!data) return null;
  const statement = data.value.statement ? f.l10n(data.value.statement) : '';
  return (
    <Card className="mb-4">
      <CardBody className="flex flex-col gap-3 pt-4">
        <div className="flex flex-wrap items-center gap-2">
          <Table2 aria-hidden className="size-4 text-fg-muted" />
          <h2 dir="ltr" className="font-mono text-md font-semibold text-fg">
            {data.schema_name ? `${data.schema_name}.` : ''}
            {data.table_name}
          </h2>
          <PdplBadge value={data.pdpl_max} />
          <NdmoBadge value={data.ndmo_max} />
          {data.domain_key && <Badge tone="neutral" variant="outline">{names.domainName(data.domain_key)}</Badge>}
          <NotesBadge
            objectRef={noteRef('discovery', 'table', data.id)}
            onClick={() => document.getElementById('table-notes')?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
          />
          <span className="ms-auto">
            <ValueLevelBadge level={data.value.level ?? data.value_level} score={data.value.score ?? data.value_score} />
          </span>
        </div>
        <p className="num text-sm text-fg-muted">
          {t('catalog.table_meta', {
            rows: data.row_estimate == null ? '—' : f.number(data.row_estimate),
            columns: f.number(data.column_count),
            personal: f.number(data.personal_columns),
            sensitive: f.number(data.sensitive_columns),
          })}
        </p>
        {data.comment && <p className="text-sm text-fg">{data.comment}</p>}
        {statement && <p className="rounded-md bg-surface-2 px-3 py-2 text-sm text-fg">{statement}</p>}
        <div className="flex flex-wrap items-center gap-3">
          <RestrictionChips restrictions={data.restrictions} />
          {data.relationships.length > 0 && (
            <Tooltip
              content={
                <ul dir="ltr" className="flex flex-col gap-0.5 text-start font-mono text-xs">
                  {data.relationships.map((r) => (
                    <li key={r.id}>
                      {r.from_columns.join(',')} → {r.to_table}({r.to_columns.join(',')}) {r.declared ? '' : `~${Math.round(r.confidence * 100)}%`}
                    </li>
                  ))}
                </ul>
              }
            >
              <span tabIndex={0}>
                <Badge tone="info" variant="outline" icon={<ArrowLeftRight aria-hidden />}>
                  {t('catalog.relationships', {
                    declared: f.number(data.relationships.filter((r) => r.declared).length),
                    inferred: f.number(data.relationships.filter((r) => !r.declared).length),
                  })}
                </Badge>
              </span>
            </Tooltip>
          )}
          <span className="ms-auto flex flex-wrap items-center gap-4">
            <Link to={`/m/discovery/map?source=${data.source_id}&focus=${data.id}`} className={buttonClasses({ variant: 'link', className: 'text-sm' })}>
              <Waypoints aria-hidden className="size-4" />
              {t('map.show_on_map')}
            </Link>
            <Link to={`/m/discovery/value?table_id=${data.id}`} className={buttonClasses({ variant: 'link', className: 'text-sm' })}>
              {t('catalog.why_value')}
            </Link>
          </span>
        </div>
      </CardBody>
    </Card>
  );
}
