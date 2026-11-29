import { Link } from 'react-router-dom';
import { Download, FileJson, FileSpreadsheet, Printer } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { Banner, Card, CardBody, CardHeader, DataTable, PageHeader, buttonClasses, type Column } from '@/components/ui';
import { exportUrl, useSources } from '../api';
import { ModuleNav } from '../components/ModuleNav';
import type { Source } from '../types';

function ExportLinks({ sourceId, name }: { sourceId?: string; name: string }) {
  const { t } = useTranslation('discovery');
  const safe = name.replace(/[^\p{L}\p{N}_-]+/gu, '_');
  return (
    <span className="flex flex-wrap items-center gap-2">
      <a href={exportUrl('csv', sourceId)} download={`catalog-${safe}.csv`} className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
        <FileSpreadsheet aria-hidden className="size-4" />
        {t('export.csv')}
      </a>
      <a href={exportUrl('json', sourceId)} download={`catalog-${safe}.json`} className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
        <FileJson aria-hidden className="size-4" />
        {t('export.json')}
      </a>
      <Link to={sourceId ? `/m/discovery/report?source_id=${sourceId}` : '/m/discovery/report'} className={buttonClasses({ variant: 'ghost', size: 'sm' })}>
        <Printer aria-hidden className="size-4" />
        {t('export.report')}
      </Link>
    </span>
  );
}

export default function ExportPage() {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const { can } = useAuth();
  const sources = useSources();
  const allowed = can('discovery.export');
  const columns: Column<Source>[] = [
    { id: 'name', header: t('sources.col.name'), cell: (s) => <span className="font-medium text-fg">{s.name}</span> },
    { id: 'columns', header: t('sources.col.columns'), numeric: true, cell: (s) => f.number(s.stats.columns) },
    { id: 'confirmed', header: t('kpi.confirmed_label'), numeric: true, hideBelow: 'sm', cell: (s) => f.number(s.stats.confirmed) },
    { id: 'actions', header: t('export.formats'), cell: (s) => (allowed ? <ExportLinks sourceId={s.id} name={s.name} /> : '—') },
  ];
  return (
    <div>
      <PageHeader icon={<Download />} title={t('export.title')} description={t('export.description')} />
      <ModuleNav />
      {!allowed && (
        <Banner tone="warning" className="mb-4">
          {t('export.no_permission')}
        </Banner>
      )}
      <div className="flex flex-col gap-6">
        <Card>
          <CardHeader title={t('export.all_title')} description={t('export.all_description')} actions={allowed ? <ExportLinks name="all" /> : undefined} />
        </Card>
        <Card>
          <CardHeader title={t('export.per_source')} />
          <CardBody>
            <DataTable caption={t('export.per_source')} columns={columns} rows={sources.data} getRowId={(s) => s.id} loading={sources.isPending} dense />
          </CardBody>
        </Card>
        <p className="text-xs text-fg-subtle">{t('export.privacy_note')}</p>
      </div>
    </div>
  );
}
