import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Database, Folder, Table2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Skeleton, cn } from '@/components/ui';
import { useSources, useTables } from '../api';
import type { Source, TableSummary } from '../types';

const PDPL_DOT: Record<string, string> = { non_personal: 'bg-neutral', personal: 'bg-info', sensitive: 'bg-sev3' };

function SourceBranch({
  source,
  expanded,
  onToggle,
  selectedSource,
  selectedTable,
  onSelect,
}: {
  source: Source;
  expanded: boolean;
  onToggle: () => void;
  selectedSource?: string;
  selectedTable?: string;
  onSelect: (sourceId: string, tableId?: string) => void;
}) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const tables = useTables(expanded ? source.id : undefined);
  const bySchema = useMemo(() => {
    const groups = new Map<string, TableSummary[]>();
    for (const table of tables.data ?? []) {
      const list = groups.get(table.schema_name) ?? [];
      list.push(table);
      groups.set(table.schema_name, list);
    }
    return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [tables.data]);
  const active = selectedSource === source.id && !selectedTable;

  return (
    <li>
      <div className={cn('flex items-center gap-1 rounded-md pe-2', active && 'bg-primary-soft')}>
        <button type="button" onClick={onToggle} aria-expanded={expanded} aria-label={t('catalog.toggle', { name: source.name })} className="grid size-7 shrink-0 place-items-center rounded-md text-fg-muted hover:bg-surface-3">
          {expanded ? <ChevronDown aria-hidden className="size-4" /> : <ChevronRight aria-hidden className="flip-rtl size-4" />}
        </button>
        <button type="button" onClick={() => onSelect(source.id)} className={cn('flex min-w-0 flex-1 items-center gap-2 py-1.5 text-start text-sm', active ? 'font-semibold text-primary-strong' : 'text-fg')}>
          <Database aria-hidden className="size-4 shrink-0 text-fg-subtle" />
          <span className="truncate">{source.name}</span>
          <span className="num ms-auto text-xs text-fg-subtle">{f.number(source.stats.tables)}</span>
        </button>
      </div>
      {expanded && (
        <div className="ms-4 border-s border-line ps-2">
          {tables.isPending ? (
            <Skeleton className="my-2 h-16 w-full" />
          ) : (
            bySchema.map(([schema, list]) => (
              <div key={schema || '_'} className="py-1">
                {schema && (
                  <p className="flex items-center gap-1.5 px-1 py-1 text-xs font-medium text-fg-muted">
                    <Folder aria-hidden className="size-3.5" />
                    <span dir="ltr">{schema}</span>
                  </p>
                )}
                <ul>
                  {list
                    .sort((a, b) => a.table_name.localeCompare(b.table_name))
                    .map((table) => {
                      const selected = selectedTable === table.id;
                      return (
                        <li key={table.id}>
                          <button
                            type="button"
                            onClick={() => onSelect(source.id, table.id)}
                            aria-current={selected ? 'true' : undefined}
                            className={cn(
                              'flex w-full items-center gap-2 rounded-md px-2 py-1 text-start text-sm',
                              selected ? 'bg-primary-soft font-medium text-primary-strong' : 'text-fg hover:bg-surface-2',
                            )}
                          >
                            <Table2 aria-hidden className="size-3.5 shrink-0 text-fg-subtle" />
                            <span dir="ltr" className="truncate font-mono text-xs">
                              {table.table_name}
                            </span>
                            <span aria-label={t(`labels:pdpl.${table.pdpl_max}`)} className={cn('ms-auto size-2 shrink-0 rounded-full', PDPL_DOT[table.pdpl_max])} />
                            {table.pending_review > 0 && <span className="num text-2xs text-warning-strong">{f.number(table.pending_review)}</span>}
                          </button>
                        </li>
                      );
                    })}
                </ul>
              </div>
            ))
          )}
        </div>
      )}
    </li>
  );
}

/** Source → schema → table navigation for the catalog explorer. */
export function CatalogTree({ selectedSource, selectedTable, onSelect }: { selectedSource?: string; selectedTable?: string; onSelect: (sourceId?: string, tableId?: string) => void }) {
  const { t } = useTranslation('discovery');
  const sources = useSources();
  const [open, setOpen] = useState<Set<string>>(() => new Set(selectedSource ? [selectedSource] : []));
  const toggle = (id: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <nav aria-label={t('catalog.tree_label')} className="flex flex-col gap-1">
      <button
        type="button"
        onClick={() => onSelect(undefined, undefined)}
        className={cn('rounded-md px-2 py-1.5 text-start text-sm', !selectedSource ? 'bg-primary-soft font-semibold text-primary-strong' : 'text-fg hover:bg-surface-2')}
      >
        {t('catalog.all_sources')}
      </button>
      {sources.isPending ? (
        <Skeleton className="h-24 w-full" />
      ) : (
        <ul className="flex flex-col gap-0.5">
          {(sources.data ?? []).map((source) => (
            <SourceBranch
              key={source.id}
              source={source}
              expanded={open.has(source.id) || selectedSource === source.id}
              onToggle={() => toggle(source.id)}
              selectedSource={selectedSource}
              selectedTable={selectedTable}
              onSelect={(s, tableId) => {
                setOpen((prev) => new Set(prev).add(s));
                onSelect(s, tableId);
              }}
            />
          ))}
        </ul>
      )}
    </nav>
  );
}
