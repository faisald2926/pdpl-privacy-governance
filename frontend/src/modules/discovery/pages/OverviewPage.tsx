import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ClipboardCheck, Database, Plus, ScanSearch, ShieldAlert, UserRound } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import {
  Banner,
  Card,
  CardBody,
  CardHeader,
  DataTable,
  EmptyState,
  JobStatusBadge,
  PageHeader,
  Skeleton,
  StatTile,
  buttonClasses,
  type Column,
} from '@/components/ui';
import { useOverview } from '../api';
import { ConnectionStatusBadge, SourceKindBadge } from '../components/Badges';
import { ColumnDrawer } from '../components/ColumnDrawer';
import { useColumnTableColumns } from '../components/columnTable';
import { JourneyCard } from '../components/JourneyCard';
import { ModuleNav } from '../components/ModuleNav';
import { NdmoBars, PdplDonut } from '../components/SensitivityCharts';
import type { Source } from '../types';

export default function OverviewPage() {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const { can } = useAuth();
  const navigate = useNavigate();
  const overview = useOverview();
  const [openColumn, setOpenColumn] = useState<string | null>(null);
  const previewColumns = useColumnTableColumns(['column', 'table', 'type', 'pdpl', 'certainty', 'reason']);
  const data = overview.data;
  const k = data?.kpis;
  const hasSources = (data?.sources.length ?? 0) > 0;

  const primary = !hasSources
    ? can('discovery.manage_sources') && (
        <Link to="/m/discovery/sources/new" className={buttonClasses({ variant: 'primary' })}>
          <Plus aria-hidden className="size-4" />
          {t('home.connect_source')}
        </Link>
      )
    : (
        <Link to="/m/discovery/review" className={buttonClasses({ variant: 'primary' })}>
          <ClipboardCheck aria-hidden className="size-4" />
          {t('home.open_review')}
        </Link>
      );

  const sourceColumns: Column<Source>[] = [
    {
      id: 'name',
      header: t('sources.col.name'),
      cell: (s) => (
        <span className="flex flex-col">
          <Link to={`/m/discovery/sources/${s.id}`} className="font-medium text-fg hover:text-primary hover:underline">
            {s.name}
          </Link>
          <span className="text-xs text-fg-muted">{s.owner || '—'}</span>
        </span>
      ),
    },
    { id: 'kind', header: t('sources.col.kind'), hideBelow: 'sm', cell: (s) => <SourceKindBadge value={s.kind} /> },
    { id: 'conn', header: t('sources.col.connection'), hideBelow: 'md', cell: (s) => <ConnectionStatusBadge value={s.connection_status} /> },
    { id: 'columns', header: t('sources.col.columns'), numeric: true, cell: (s) => f.number(s.stats.columns) },
    { id: 'pending', header: t('sources.col.pending'), numeric: true, cell: (s) => f.number(s.stats.pending_review) },
    {
      id: 'scan',
      header: t('sources.col.last_scan'),
      cell: (s) =>
        s.last_scan ? (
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
      <PageHeader icon={<ScanSearch />} title={t('home.title')} description={t('home.description')} actions={primary} />
      <ModuleNav badge={{ review: k?.pending_review }} />

      {overview.isPending ? (
        <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      ) : !hasSources ? (
        <Card>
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
        </Card>
      ) : (
        <div className="flex flex-col gap-6">
          <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <StatTile label={t('kpi.sources')} value={f.number(k?.sources ?? 0)} icon={<Database aria-hidden />} />
            <StatTile label={t('kpi.columns')} value={f.number(k?.columns ?? 0)} hint={t('kpi.tables', { value: f.number(k?.tables ?? 0) })} />
            <StatTile label={t('kpi.personal')} value={f.number(k?.personal ?? 0)} tone="warning" icon={<UserRound aria-hidden />} />
            <StatTile label={t('kpi.sensitive')} value={f.number(k?.sensitive ?? 0)} tone="danger" icon={<ShieldAlert aria-hidden />} />
            <StatTile
              label={t('kpi.pending_review')}
              value={f.number(k?.pending_review ?? 0)}
              tone={(k?.pending_review ?? 0) > 0 ? 'warning' : 'good'}
              hint={t('kpi.high_ready', { value: f.number(k?.high_ready ?? 0) })}
            />
            <StatTile label={t('kpi.confirmed_share')} value={f.percent(k?.confirmed_share ?? 0, (k?.confirmed_share ?? 0) > 0 && (k?.confirmed_share ?? 0) < 0.1 ? 1 : 0)} tone="good" hint={t('kpi.confirmed', { value: f.number(k?.confirmed ?? 0) })} />
          </div>

          {data?.journey && <JourneyCard journey={data.journey} />}

          <Banner tone={data?.calibrated ? 'success' : 'info'} title={data?.calibrated ? t('home.calibrated_title') : t('home.uncalibrated_title')}>
            {data?.calibrated ? t('home.calibrated_body') : t('home.uncalibrated_body')}
          </Banner>

          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader title={t('home.sensitivity_title')} description={t('home.sensitivity_description')} />
              <CardBody>
                <PdplDonut counts={data?.by_pdpl ?? {}} />
              </CardBody>
            </Card>
            <Card>
              <CardHeader title={t('home.ndmo_title')} description={t('home.ndmo_description')} />
              <CardBody>
                <NdmoBars counts={data?.by_ndmo ?? {}} />
              </CardBody>
            </Card>
          </div>

          <Card>
            <CardHeader
              title={t('home.review_title')}
              description={t('home.review_description')}
              actions={
                <Link to="/m/discovery/review" className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
                  {t('home.see_all')}
                </Link>
              }
            />
            <CardBody>
              <DataTable
                caption={t('home.review_title')}
                columns={previewColumns}
                rows={data?.review_preview}
                getRowId={(c) => c.id}
                onRowClick={(c) => setOpenColumn(c.id)}
                dense
                empty={<EmptyState compact icon={<ClipboardCheck />} title={t('review.empty_title')} description={t('review.empty_body')} />}
              />
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title={t('home.sources_title')}
              actions={
                <button type="button" onClick={() => navigate('/m/discovery/sources')} className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
                  {t('home.manage_sources')}
                </button>
              }
            />
            <CardBody>
              <DataTable caption={t('home.sources_title')} columns={sourceColumns} rows={data?.sources} getRowId={(s) => s.id} dense />
            </CardBody>
          </Card>
        </div>
      )}
      <ColumnDrawer columnId={openColumn} onClose={() => setOpenColumn(null)} />
    </div>
  );
}
