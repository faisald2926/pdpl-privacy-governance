import { useMemo, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeftRight, Fingerprint, KeyRound, Link2, Route, TableProperties, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { NotesBadge, NotesPanel, noteRef } from '@/components/notes';
import { Badge, Banner, Button, EmptyState, IconButton, NdmoBadge, PdplBadge, Select, Skeleton, buttonClasses, cn } from '@/components/ui';
import { useTable } from '../../api';
import { useTaxonomyNames } from '../../lib/text';
import type { DataMap, JoinPath, LinkTier, Linkability, MapEdge, PathHop } from '../../types';
import { FlagBadges, ReviewStatusBadge, ValueLevelBadge } from '../Badges';
import { RestrictionChips } from '../Restrictions';
import { identifierColumns, tableLabel } from './mapModel';

/* Side panels of the data map: the selected table, the join path finder and the linkability trace. */

function PanelHeader({ icon, title, onClose, closeLabel }: { icon: ReactNode; title: ReactNode; onClose?: () => void; closeLabel?: string }) {
  return (
    <div className="flex items-start gap-2 border-b border-line px-4 py-3">
      <span aria-hidden className="mt-0.5 text-fg-muted [&_svg]:size-4">
        {icon}
      </span>
      <h2 className="min-w-0 flex-1 text-base font-semibold text-fg">{title}</h2>
      {onClose && closeLabel && <IconButton label={closeLabel} size="sm" icon={<X aria-hidden />} onClick={onClose} />}
    </div>
  );
}

function useNames(map: DataMap) {
  return useMemo(() => {
    const tables = new Map(map.nodes.map((n) => [n.id, tableLabel(n)] as const));
    const columns = new Map(map.columns.map((c) => [c.id, c] as const));
    return { table: (id: string) => tables.get(id) ?? '—', column: (id: string) => columns.get(id) };
  }, [map]);
}

/** One join as text: key table.column → referenced table.column, and how it is known. */
export function JoinText({ edge, names }: { edge: Pick<MapEdge, 'from_table_id' | 'from_columns' | 'to_table_id' | 'to_columns'>; names: { table: (id: string) => string } }) {
  return (
    <code dir="ltr" className="flex flex-col text-start font-mono text-xs text-fg [overflow-wrap:anywhere]">
      <span>
        {names.table(edge.from_table_id)}.{edge.from_columns.join(', ')}
      </span>
      <span className="text-fg-muted">
        → {names.table(edge.to_table_id)}.{edge.to_columns.join(', ')}
      </span>
    </code>
  );
}

export function EdgeKindBadge({ declared, confidence }: { declared: boolean; confidence: number }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  return declared ? (
    <Badge size="sm" tone="neutral">
      {t('map.edge_declared')}
    </Badge>
  ) : (
    <Badge size="sm" tone="info" variant="provisional">
      {t('map.edge_inferred_conf', { value: f.percent(confidence) })}
    </Badge>
  );
}

// ------------------------------------------------------------------ selected table
export function TablePanel({
  map,
  tableId,
  onClose,
  onFocus,
  onOpenColumn,
  onTrace,
  onPathFrom,
  highlightColumn,
}: {
  map: DataMap;
  tableId: string;
  onClose: () => void;
  onFocus: (tableId: string) => void;
  onOpenColumn: (columnId: string) => void;
  onTrace: (columnId: string) => void;
  onPathFrom: (tableId: string) => void;
  highlightColumn?: string | null;
}) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const names = useNames(map);
  const taxonomy = useTaxonomyNames();
  const table = useTable(tableId);
  const node = map.nodes.find((n) => n.id === tableId);
  const joins = map.edges.filter((e) => e.from_table_id === tableId || e.to_table_id === tableId);
  const identifiers = new Set(identifierColumns(map).filter((c) => c.table_id === tableId).map((c) => c.id));
  if (!node) return null;
  const data = table.data;
  const statement = data?.value.statement ? f.l10n(data.value.statement) : '';
  return (
    <div className="flex flex-col">
      <PanelHeader
        icon={<TableProperties />}
        title={
          <span className="flex min-w-0 items-center gap-2">
            <span dir="ltr" className="truncate font-mono">
              {tableLabel(node)}
            </span>
            <NotesBadge objectRef={noteRef('discovery', 'table', node.id)} onClick={() => document.getElementById(`map-notes-${node.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })} />
          </span>
        }
        onClose={onClose}
        closeLabel={t('map.close_panel')}
      />
      <div className="flex flex-col gap-4 p-4">
        <div className="flex flex-wrap items-center gap-1.5">
          <PdplBadge value={node.pdpl_max} />
          <NdmoBadge value={node.ndmo_max} />
          {node.domain_key && <Badge tone="neutral" variant="outline">{taxonomy.domainName(node.domain_key)}</Badge>}
          {!node.has_primary_key && (
            <Badge tone="warning" icon={<KeyRound aria-hidden />}>
              {t('map.no_primary_key')}
            </Badge>
          )}
        </div>
        <dl className="num grid grid-cols-3 gap-2 text-center">
          {[
            ['rows', node.row_estimate == null ? '—' : f.compact(node.row_estimate)],
            ['columns', f.number(node.column_count)],
            ['joins', f.number(node.degree)],
            ['personal', f.number(node.personal_columns)],
            ['sensitive', f.number(node.sensitive_columns)],
            ['pending', f.number(node.pending_review)],
          ].map(([key, value]) => (
            <div key={key} className="rounded-md bg-surface-2 px-2 py-1.5">
              <dt className="text-2xs text-fg-muted">{t(`map.stat_${key}`)}</dt>
              <dd className="text-base font-semibold text-fg">{value}</dd>
            </div>
          ))}
        </dl>
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-semibold text-fg">{t('map.value_title')}</h3>
            <span className="ms-auto">
              <ValueLevelBadge level={node.value_level} score={node.value_score} />
            </span>
          </div>
          {table.isPending ? <Skeleton className="h-10 w-full" /> : statement ? <p className="rounded-md bg-surface-2 px-3 py-2 text-sm text-fg">{statement}</p> : null}
          {data && <RestrictionChips restrictions={data.restrictions} max={3} />}
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to={`/m/discovery/catalog?source_id=${node.source_id}&table_id=${node.id}`} className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
            <TableProperties aria-hidden className="size-4" />
            {t('map.open_catalog')}
          </Link>
          <Button variant="secondary" size="sm" icon={<Route aria-hidden />} onClick={() => onPathFrom(node.id)}>
            {t('map.path_from_here')}
          </Button>
        </div>

        <div id={`map-notes-${node.id}`} className="scroll-mt-4 border-t border-line pt-4">
          <NotesPanel key={node.id} objectRef={noteRef('discovery', 'table', node.id)} bare />
        </div>

        <section>
          <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-fg">
            <ArrowLeftRight aria-hidden className="size-4 text-fg-muted" />
            {t('map.joins_title', { count: joins.length, formatted: f.number(joins.length) })}
          </h3>
          {joins.length === 0 ? (
            <p className="text-sm text-fg-muted">{t('map.joins_none')}</p>
          ) : (
            <ul className="flex flex-col gap-1.5">
              {joins.map((e) => {
                const other = e.from_table_id === tableId ? e.to_table_id : e.from_table_id;
                return (
                  <li key={e.id}>
                    <button type="button" onClick={() => onFocus(other)} className="flex w-full flex-col items-start gap-1 rounded-md border border-line px-2.5 py-1.5 text-start hover:bg-surface-2">
                      <JoinText edge={e} names={names} />
                      <EdgeKindBadge declared={e.declared} confidence={e.confidence} />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section>
          <h3 className="mb-2 text-sm font-semibold text-fg">{t('map.columns_title')}</h3>
          {table.isPending || !data ? (
            <Skeleton className="h-40 w-full" />
          ) : (
            <ul className="flex flex-col divide-y divide-line rounded-md border border-line">
              {data.columns.map((c) => (
                <li key={c.id} className={cn(highlightColumn === c.id && 'bg-info-soft')}>
                  <div className="flex items-start gap-2 px-2.5 py-2">
                    <button type="button" onClick={() => onOpenColumn(c.id)} className="flex min-w-0 flex-1 flex-col gap-1 text-start">
                      <span className="flex min-w-0 items-baseline gap-2">
                        <span dir="ltr" className="truncate font-mono text-sm font-medium text-fg hover:text-primary hover:underline">
                          {c.column_name}
                        </span>
                        <span dir="ltr" className="truncate font-mono text-2xs text-fg-subtle">
                          {c.data_type}
                        </span>
                      </span>
                      <span className="truncate text-xs text-fg-muted">{f.l10n(c.type_name) || c.type_key}</span>
                      <span className="flex flex-wrap items-center gap-1">
                        <PdplBadge value={c.pdpl_category} size="sm" />
                        <FlagBadges flags={c.special_flags} max={2} />
                        <Badge size="sm" tone={c.band === 'high' ? 'success' : c.band === 'review' ? 'warning' : 'neutral'} variant="outline">
                          {t(`labels:band.${c.band}`)} · {f.percent(c.certainty)}
                        </Badge>
                        <ReviewStatusBadge value={c.review_status} />
                      </span>
                    </button>
                    {identifiers.has(c.id) && (
                      <IconButton label={t('map.trace_this')} size="sm" icon={<Fingerprint aria-hidden />} onClick={() => onTrace(c.id)} />
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ join path finder
function HopRow({ hop, index, names }: { hop: PathHop; index: number; names: { table: (id: string) => string } }) {
  const { t } = useTranslation('discovery');
  return (
    <li className="relative flex gap-3 pb-4 last:pb-0">
      <span aria-hidden className="num z-10 grid size-6 shrink-0 place-items-center rounded-full bg-primary text-xs font-semibold text-on-primary">
        {index + 1}
      </span>
      <div className="flex min-w-0 flex-col gap-1">
        <p className="text-sm text-fg">
          <span dir="ltr" className="font-mono">{names.table(hop.start_table_id)}</span> → <span dir="ltr" className="font-mono">{names.table(hop.end_table_id)}</span>
        </p>
        <JoinText edge={{ from_table_id: hop.key_table_id, from_columns: hop.key_columns, to_table_id: hop.ref_table_id, to_columns: hop.ref_columns }} names={names} />
        <span className="flex flex-wrap items-center gap-1.5">
          <EdgeKindBadge declared={hop.declared} confidence={hop.confidence} />
          <span className="text-2xs text-fg-muted">{hop.forward ? t('map.hop_forward') : t('map.hop_reverse')}</span>
        </span>
      </div>
    </li>
  );
}

export function PathPanel({
  map,
  from,
  to,
  onChange,
  path,
  loading,
}: {
  map: DataMap;
  from: string;
  to: string;
  onChange: (from: string, to: string) => void;
  path?: JoinPath;
  loading: boolean;
}) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const names = useNames(map);
  const options = useMemo(
    () => [...map.nodes].map((n) => ({ value: n.id, label: tableLabel(n) })).sort((a, b) => a.label.localeCompare(b.label)),
    [map],
  );
  const inferred = path?.hops.filter((h) => !h.declared).length ?? 0;
  return (
    <div className="flex flex-col">
      <PanelHeader icon={<Route />} title={t('map.path_title')} />
      <div className="flex flex-col gap-4 p-4">
        <p className="text-sm text-fg-muted">{t('map.path_help')}</p>
        <label className="flex flex-col gap-1 text-sm font-medium text-fg">
          {t('map.path_from')}
          <Select dir="ltr" value={from} onChange={(e) => onChange(e.target.value, to)} placeholder={t('map.pick_table')} options={options} />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-fg">
          {t('map.path_to')}
          <Select dir="ltr" value={to} onChange={(e) => onChange(from, e.target.value)} placeholder={t('map.pick_table')} options={options} />
        </label>
        {from && to && from === to && <p className="text-sm text-fg-muted">{t('map.path_same')}</p>}
        {loading && <Skeleton className="h-32 w-full" />}
        {path && !path.found && (
          <Banner tone="info" title={t('map.path_none_title')}>
            {t('map.path_none_body')}
          </Banner>
        )}
        {path?.found && (
          <>
            <p className="text-sm text-fg">{t('map.path_summary', { count: path.hops.length, formatted: f.number(path.hops.length) })}</p>
            {inferred > 0 && <p className="text-xs text-fg-muted">{t('map.path_inferred_note', { count: inferred, formatted: f.number(inferred) })}</p>}
            <ol className="relative flex flex-col before:absolute before:inset-y-3 before:start-3 before:w-px before:bg-line">
              {path.hops.map((hop, i) => (
                <HopRow key={hop.edge_id} hop={hop} index={i} names={names} />
              ))}
            </ol>
          </>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ linkability trace
const TIERS: LinkTier[] = ['direct', 'value_match', 'indirect'];
const TIER_STYLE: Record<LinkTier, string> = {
  direct: 'border-sev3-line bg-sev3-soft text-sev3-strong',
  value_match: 'border-warning-line bg-warning-soft text-warning-strong border-dashed',
  indirect: 'border-info-line bg-info-soft text-info-strong',
};

export function TracePanel({
  map,
  columnId,
  onChange,
  trace,
  loading,
  onFocus,
}: {
  map: DataMap;
  columnId: string;
  onChange: (columnId: string) => void;
  trace?: Linkability;
  loading: boolean;
  onFocus: (tableId: string) => void;
}) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const names = useNames(map);
  const taxonomy = useTaxonomyNames();
  const groups = useMemo(() => {
    const byTable = new Map<string, { label: string; columns: { id: string; label: string }[] }>();
    for (const c of identifierColumns(map)) {
      const entry = byTable.get(c.table_id) ?? { label: names.table(c.table_id), columns: [] };
      entry.columns.push({ id: c.id, label: `${c.name} · ${taxonomy.typeName(c.type_key)}` });
      byTable.set(c.table_id, entry);
    }
    return [...byTable.values()].sort((a, b) => a.label.localeCompare(b.label));
  }, [map, names, taxonomy]);
  const column = columnId ? names.column(columnId) : undefined;
  return (
    <div className="flex flex-col">
      <PanelHeader icon={<Fingerprint />} title={t('map.trace_title')} />
      <div className="flex flex-col gap-4 p-4">
        <p className="text-sm text-fg-muted">{t('map.trace_help')}</p>
        <label className="flex flex-col gap-1 text-sm font-medium text-fg">
          {t('map.trace_pick')}
          <span className="relative">
            <select
              value={columnId}
              onChange={(e) => onChange(e.target.value)}
              className="h-9 w-full appearance-none truncate rounded-md border border-line-strong bg-surface ps-3 pe-9 text-base text-fg"
            >
              <option value="">{t('map.trace_pick_placeholder')}</option>
              {groups.map((g) => (
                <optgroup key={g.label} label={g.label}>
                  {g.columns.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </span>
        </label>
        {groups.length === 0 && <EmptyState compact icon={<Fingerprint />} title={t('map.trace_none_title')} description={t('map.trace_none_body')} />}
        {loading && <Skeleton className="h-40 w-full" />}
        {trace && column && (
          <>
            <div className="rounded-lg border border-line bg-surface-2 p-3">
              <p className="text-sm text-fg">
                {t('map.trace_lead', {
                  column: `${names.table(column.table_id)}.${column.name}`,
                  type: taxonomy.typeName(trace.type_key),
                })}
              </p>
              <ul className="mt-3 flex flex-col gap-2">
                {TIERS.map((tier) => (
                  <li key={tier} className={cn('rounded-md border px-3 py-2 text-sm', TIER_STYLE[tier])}>
                    <p className="font-semibold">
                      {t(`map.tier_${tier}_title`, {
                        count: trace.totals[tier].tables,
                        formatted: f.number(trace.totals[tier].tables),
                      })}
                    </p>
                    <p className="mt-0.5 text-xs">
                      {t('map.tier_columns', {
                        personal: f.number(trace.totals[tier].personal),
                        sensitive: f.number(trace.totals[tier].sensitive),
                      })}
                    </p>
                  </li>
                ))}
              </ul>
            </div>
            <Banner tone="warning" title={t('map.trace_meaning_title')}>
              {t('map.trace_meaning_body', {
                tables: f.number(trace.totals.direct.tables + trace.totals.value_match.tables),
                personal: f.number(trace.totals.direct.personal + trace.totals.value_match.personal),
              })}
            </Banner>
            {!trace.matched_by_value && <p className="text-xs text-fg-muted">{t('map.trace_no_value_match')}</p>}
            {TIERS.map((tier) => {
              const items = trace[tier];
              if (!items.length) return null;
              return (
                <section key={tier}>
                  <h3 className="mb-1.5 text-sm font-semibold text-fg">{t(`map.tier_${tier}_list`)}</h3>
                  <p className="mb-2 text-xs text-fg-muted">{t(`map.tier_${tier}_help`)}</p>
                  <ul className="flex flex-wrap gap-1.5">
                    {items.map((r) => (
                      <li key={r.table_id}>
                        <button type="button" onClick={() => onFocus(r.table_id)} className={cn('inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs hover:underline', TIER_STYLE[tier])}>
                          <Link2 aria-hidden className="size-3" />
                          <span dir="ltr" className="font-mono">
                            {names.table(r.table_id)}
                          </span>
                          {tier !== 'value_match' && (
                            <span className="num opacity-75">· {r.hops === 0 ? t('map.hop_origin') : t('map.hops', { count: r.hops, formatted: f.number(r.hops) })}</span>
                          )}
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
            <p className="text-xs text-fg-subtle">{t('map.trace_protocol')}</p>
          </>
        )}
      </div>
    </div>
  );
}
