import { Link, useNavigate } from 'react-router-dom';
import { Database, Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { DataTable, EmptyState, JobStatusBadge, PageHeader, ProgressBar, buttonClasses, type Column } from '@/components/ui';
import { isScanActive, useSources } from '../api';
import { ConnectionStatusBadge, SourceKindBadge } from '../components/Badges';
import { ModuleNav } from '../components/ModuleNav';
import type { Source } from '../types';

export default function SourcesPage() {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const { can } = useAuth();
  const navigate = useNavigate();
  const sources = useSources();

  const columns: Column<Source>[] = [
    {
      id: 'name',
      header: t('sources.col.name'),
      sortable: true,
      sortValue: (s) => s.name,
      cell: (s) => (
        <span className="flex flex-col">
          <span className="font-medium text-fg">{s.name}</span>
          <span className="line-clamp-1 max-w-96 text-xs text-fg-muted">{s.business_description || s.owner || '—'}</span>
        </span>
      ),
    },
    { id: 'kind', header: t('sources.col.kind'), cell: (s) => <SourceKindBadge value={s.kind} /> },
    { id: 'env', header: t('sources.col.environment'), hideBelow: 'lg', cell: (s) => t(`environments.${s.environment}`) },
    { id: 'owner', header: t('sources.col.owner'), hideBelow: 'md', cell: (s) => s.owner || '—' },
    { id: 'conn', header: t('sources.col.connection'), hideBelow: 'md', cell: (s) => <ConnectionStatusBadge value={s.connection_status} /> },
    { id: 'columns', header: t('sources.col.columns'), numeric: true, sortable: true, sortValue: (s) => s.stats.columns, cell: (s) => f.number(s.stats.columns) },
    { id: 'sensitive', header: t('sources.col.sensitive'), numeric: true, hideBelow: 'sm', cell: (s) => f.number(s.stats.sensitive) },
    { id: 'pending', header: t('sources.col.pending'), numeric: true, cell: (s) => f.number(s.stats.pending_review) },
    {
      id: 'scan',
      header: t('sources.col.last_scan'),
      width: '13rem',
      cell: (s) =>
        isScanActive(s.last_scan) ? (
          <ProgressBar value={s.last_scan?.progress ?? null} size="sm" ariaLabel={t('sources.scanning')} />
        ) : s.last_scan ? (
          <span className="flex items-center gap-2">
            <JobStatusBadge value={s.last_scan.status} />
            <span className="text-xs text-fg-muted">{f.relative(s.last_scan.finished_at ?? s.last_scan.created_at)}</span>
          </span>
        ) : (
          <span className="text-fg-subtle">{t('sources.never_scanned')}</span>
        ),
    },
  ];

  return (
    <div>
      <PageHeader
        icon={<Database />}
        title={t('sources.title')}
        description={t('sources.description')}
        actions={
          can('discovery.manage_sources') && (
            <Link to="/m/discovery/sources/new" className={buttonClasses({ variant: 'primary' })}>
              <Plus aria-hidden className="size-4" />
              {t('home.connect_source')}
            </Link>
          )
        }
      />
      <ModuleNav />
      <DataTable
        caption={t('sources.title')}
        columns={columns}
        rows={sources.data}
        getRowId={(s) => s.id}
        loading={sources.isPending}
        onRowClick={(s) => navigate(`/m/discovery/sources/${s.id}`)}
        defaultSort={{ id: 'name', direction: 'asc' }}
        empty={
          <EmptyState
            icon={<Database />}
            title={t('home.empty_title')}
            description={t('home.empty_body')}
            action={
              can('discovery.manage_sources') ? (
                <Link to="/m/discovery/sources/new" className={buttonClasses({ variant: 'primary' })}>
                  {t('home.connect_source')}
                </Link>
              ) : undefined
            }
          />
        }
      />
    </div>
  );
}
