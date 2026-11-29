import { useEffect, useState } from 'react';
import { BadgeCheck, ClipboardCheck } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { Banner, Button, DataTable, EmptyState, PageHeader, Select, StatTile, Tabs, TabPanel, toast } from '@/components/ui';
import { useBulkConfirm, useReview, useReviewSummary, useSources } from '../api';
import { ColumnDrawer } from '../components/ColumnDrawer';
import { useColumnTableColumns } from '../components/columnTable';
import { ModuleNav } from '../components/ModuleNav';
import { useErrorText } from '../lib/text';

type QueueTab = 'needs_review' | 'high';

export default function ReviewPage() {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const { can } = useAuth();
  const sources = useSources();
  const [sourceId, setSourceId] = useState('');
  const [tab, setTab] = useState<QueueTab>('needs_review');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [openColumn, setOpenColumn] = useState<string | null>(null);
  const summary = useReviewSummary(sourceId || undefined);
  const queue = useReview({
    source_id: sourceId || undefined,
    band: tab === 'high' ? ['high'] : ['review', 'safe_default'],
    page,
    page_size: pageSize,
  });
  const bulk = useBulkConfirm();
  const errorText = useErrorText();
  const columns = useColumnTableColumns(['column', 'table', 'type', 'pdpl', 'ndmo', 'certainty', 'reason']);
  const canReview = can('discovery.review');

  useEffect(() => {
    setPage(1);
    setSelected(new Set());
  }, [tab, sourceId]);

  const confirmSelected = async (ids: string[], clear: () => void) => {
    try {
      const result = await bulk.mutateAsync(ids);
      toast.success(t('review.bulk_done', { confirmed: f.number(result.confirmed), skipped: f.number(result.skipped.length) }));
      clear();
    } catch (err) {
      toast.error(errorText(err));
    }
  };

  const s = summary.data;
  const table = (
    <DataTable
      caption={t('review.title')}
      columns={columns}
      rows={queue.data?.items}
      getRowId={(c) => c.id}
      loading={queue.isPending}
      onRowClick={(c) => setOpenColumn(c.id)}
      dense
      selectable={tab === 'high' && canReview}
      selectedIds={selected}
      onSelectionChange={setSelected}
      bulkActions={(ids, clear) => (
        <Button size="sm" icon={<BadgeCheck aria-hidden />} loading={bulk.isPending} onClick={() => confirmSelected(ids, clear)}>
          {t('review.bulk_confirm')}
        </Button>
      )}
      empty={<EmptyState compact icon={<ClipboardCheck />} title={t('review.empty_title')} description={t('review.empty_body')} />}
      pagination={
        queue.data
          ? { page, pageSize, total: queue.data.total, onPageChange: setPage, onPageSizeChange: setPageSize, pageSizeOptions: [25, 50, 100] }
          : undefined
      }
    />
  );

  return (
    <div>
      <PageHeader
        icon={<ClipboardCheck />}
        title={t('review.title')}
        description={t('review.description')}
        actions={
          <Select
            aria-label={t('filters.source')}
            className="w-56"
            value={sourceId}
            onChange={(e) => setSourceId(e.target.value)}
            placeholder={t('catalog.all_sources')}
            options={(sources.data ?? []).map((x) => ({ value: x.id, label: x.name }))}
          />
        }
      />
      <ModuleNav badge={{ review: s?.pending }} />
      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <StatTile label={t('review.kpi.pending')} value={f.number(s?.pending ?? 0)} loading={summary.isPending} tone={(s?.pending ?? 0) > 0 ? 'warning' : 'good'} />
        <StatTile label={t('review.kpi.needs_review')} value={f.number(s?.needs_review ?? 0)} loading={summary.isPending} tone="warning" />
        <StatTile label={t('review.kpi.safe_default')} value={f.number(s?.safe_default ?? 0)} loading={summary.isPending} tone="danger" />
        <StatTile label={t('review.kpi.high_ready')} value={f.number(s?.high_ready ?? 0)} loading={summary.isPending} tone="good" />
        <StatTile label={t('review.kpi.done')} value={f.number((s?.confirmed ?? 0) + (s?.corrected ?? 0))} loading={summary.isPending} hint={t('review.kpi.corrected', { value: f.number(s?.corrected ?? 0) })} />
      </div>
      <Tabs
        value={tab}
        onValueChange={(v) => setTab(v as QueueTab)}
        label={t('review.title')}
        items={[
          { value: 'needs_review', label: t('review.tab_needs_review'), count: s ? s.needs_review + s.safe_default : undefined },
          { value: 'high', label: t('review.tab_high'), count: s?.high_ready },
        ]}
      >
        <TabPanel value="needs_review">
          <p className="mb-3 text-sm text-fg-muted">{t('review.needs_review_help')}</p>
          {table}
        </TabPanel>
        <TabPanel value="high">
          <Banner tone="info" className="mb-3">
            {t('review.high_help')}
          </Banner>
          {table}
        </TabPanel>
      </Tabs>
      <ColumnDrawer columnId={openColumn} onClose={() => setOpenColumn(null)} />
    </div>
  );
}
