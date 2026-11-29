import { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Search, TableProperties, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { NotesPanel, noteRef } from '@/components/notes';
import { Button, Card, DataTable, EmptyState, FormField, Input, PageHeader, Select } from '@/components/ui';
import { useColumns, useTaxonomy } from '../api';
import { CatalogTree } from '../components/CatalogTree';
import { ColumnDrawer } from '../components/ColumnDrawer';
import { useColumnTableColumns } from '../components/columnTable';
import { ModuleNav } from '../components/ModuleNav';
import { TableHeaderCard } from '../components/TableHeaderCard';
import type { ColumnFilters } from '../types';

const CERTAINTY: Record<string, { min?: number; max?: number }> = {
  low: { max: 0.5 },
  mid: { min: 0.5, max: 0.9 },
  high: { min: 0.9 },
};

function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setDebounced(value), ms);
    return () => window.clearTimeout(id);
  }, [value, ms]);
  return debounced;
}

export default function CatalogPage() {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const taxonomy = useTaxonomy();
  const [params, setParams] = useSearchParams();
  const sourceId = params.get('source_id') ?? undefined;
  const tableId = params.get('table_id') ?? undefined;
  const [q, setQ] = useState(params.get('q') ?? '');
  const [pdpl, setPdpl] = useState(params.get('pdpl') ?? '');
  const [ndmo, setNdmo] = useState('');
  const [flag, setFlag] = useState(params.get('flag') ?? '');
  const [status, setStatus] = useState(params.get('status') ?? '');
  const [band, setBand] = useState('');
  const [certainty, setCertainty] = useState('');
  const [domain, setDomain] = useState('');
  const [sort, setSort] = useState('table');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [openColumn, setOpenColumn] = useState<string | null>(params.get('column_id'));
  const debouncedQ = useDebounced(q);

  const filters: ColumnFilters = useMemo(
    () => ({
      source_id: sourceId,
      table_id: tableId,
      q: debouncedQ.trim() || undefined,
      pdpl: pdpl ? [pdpl] : undefined,
      ndmo: ndmo ? [ndmo] : undefined,
      flag: flag ? [flag] : undefined,
      status: status ? [status] : undefined,
      band: band ? [band] : undefined,
      domain: domain || undefined,
      certainty_min: certainty ? CERTAINTY[certainty]?.min : undefined,
      certainty_max: certainty ? CERTAINTY[certainty]?.max : undefined,
      sort,
      page,
      page_size: pageSize,
    }),
    [sourceId, tableId, debouncedQ, pdpl, ndmo, flag, status, band, domain, certainty, sort, page, pageSize],
  );
  const columns = useColumns(filters);
  useEffect(() => setPage(1), [sourceId, tableId, debouncedQ, pdpl, ndmo, flag, status, band, domain, certainty, sort, pageSize]);

  const tableColumns = useColumnTableColumns(
    tableId ? ['column', 'type', 'pdpl', 'flags', 'ndmo', 'certainty', 'status'] : ['column', 'table', 'type', 'pdpl', 'ndmo', 'certainty', 'status'],
  );

  const select = (nextSource?: string, nextTable?: string) => {
    const next = new URLSearchParams();
    if (nextSource) next.set('source_id', nextSource);
    if (nextTable) next.set('table_id', nextTable);
    setParams(next, { replace: true });
  };
  const active = [q, pdpl, ndmo, flag, status, band, certainty, domain].some(Boolean);
  const clear = () => {
    setQ('');
    setPdpl('');
    setNdmo('');
    setFlag('');
    setStatus('');
    setBand('');
    setCertainty('');
    setDomain('');
  };

  return (
    <div>
      <PageHeader icon={<TableProperties />} title={t('catalog.title')} description={t('catalog.description')} />
      <ModuleNav />
      <div className="grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
        <Card className="h-fit p-3 lg:sticky lg:top-20 lg:max-h-[calc(100dvh-7rem)] lg:overflow-y-auto">
          <CatalogTree selectedSource={sourceId} selectedTable={tableId} onSelect={select} />
        </Card>
        <div className="min-w-0">
          {tableId && <TableHeaderCard tableId={tableId} />}
          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <FormField label={t('filters.search')} className="sm:col-span-2">
              <Input leading={<Search aria-hidden />} value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('filters.search_placeholder')} />
            </FormField>
            <FormField label={t('filters.pdpl')}>
              <Select
                value={pdpl}
                onChange={(e) => setPdpl(e.target.value)}
                placeholder={t('filters.any')}
                options={['non_personal', 'personal', 'sensitive'].map((x) => ({ value: x, label: t(`labels:pdpl.${x}`) }))}
              />
            </FormField>
            <FormField label={t('filters.ndmo')}>
              <Select
                value={ndmo}
                onChange={(e) => setNdmo(e.target.value)}
                placeholder={t('filters.any')}
                options={['public', 'confidential', 'secret', 'top_secret'].map((x) => ({ value: x, label: t(`labels:ndmo.${x}`) }))}
              />
            </FormField>
            <FormField label={t('filters.flag')}>
              <Select
                value={flag}
                onChange={(e) => setFlag(e.target.value)}
                placeholder={t('filters.any')}
                options={(taxonomy.data?.flags ?? []).map((x) => ({ value: x.key, label: f.l10n({ en: x.en, ar: x.ar }) }))}
              />
            </FormField>
            <FormField label={t('filters.status')}>
              <Select
                value={status}
                onChange={(e) => setStatus(e.target.value)}
                placeholder={t('filters.any')}
                options={['pending', 'confirmed', 'corrected'].map((x) => ({ value: x, label: t(`review_status.${x}`) }))}
              />
            </FormField>
            <FormField label={t('filters.band')}>
              <Select
                value={band}
                onChange={(e) => setBand(e.target.value)}
                placeholder={t('filters.any')}
                options={['high', 'review', 'safe_default'].map((x) => ({ value: x, label: t(`labels:band.${x}`) }))}
              />
            </FormField>
            <FormField label={t('filters.certainty')}>
              <Select
                value={certainty}
                onChange={(e) => setCertainty(e.target.value)}
                placeholder={t('filters.any')}
                options={Object.keys(CERTAINTY).map((x) => ({ value: x, label: t(`filters.certainty_${x}`) }))}
              />
            </FormField>
            <FormField label={t('filters.domain')}>
              <Select
                value={domain}
                onChange={(e) => setDomain(e.target.value)}
                placeholder={t('filters.any')}
                options={(taxonomy.data?.domains ?? []).map((x) => ({ value: x.key, label: f.l10n({ en: x.en, ar: x.ar }) }))}
              />
            </FormField>
            <FormField label={t('filters.sort')}>
              <Select
                value={sort}
                onChange={(e) => setSort(e.target.value)}
                options={['table', 'name', 'certainty', '-certainty', '-pdpl', 'pdpl'].map((x) => ({ value: x, label: t(`filters.sort_${x.replace('-', 'desc_')}`) }))}
              />
            </FormField>
            {active && (
              <div className="flex items-end">
                <Button variant="ghost" icon={<X aria-hidden />} onClick={clear}>
                  {t('filters.clear')}
                </Button>
              </div>
            )}
          </div>
          <DataTable
            caption={t('catalog.title')}
            columns={tableColumns}
            rows={columns.data?.items}
            getRowId={(c) => c.id}
            loading={columns.isPending}
            onRowClick={(c) => setOpenColumn(c.id)}
            dense
            empty={<EmptyState compact icon={<TableProperties />} title={t('catalog.empty_title')} description={t('catalog.empty_body')} />}
            pagination={
              columns.data
                ? { page, pageSize, total: columns.data.total, onPageChange: setPage, onPageSizeChange: setPageSize, pageSizeOptions: [25, 50, 100] }
                : undefined
            }
          />
          {tableId && (
            <div id="table-notes" className="mt-6 scroll-mt-20">
              <NotesPanel key={tableId} objectRef={noteRef('discovery', 'table', tableId)} />
            </div>
          )}
        </div>
      </div>
      <ColumnDrawer columnId={openColumn} onClose={() => setOpenColumn(null)} />
    </div>
  );
}
