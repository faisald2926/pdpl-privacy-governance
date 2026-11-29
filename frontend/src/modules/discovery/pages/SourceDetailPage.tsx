import { useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Database, KeyRound, MessageSquareText, Pencil, PlugZap, ScanSearch, TableProperties, Trash2, Waypoints } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { NotesPanel, noteRef, useNoteCount } from '@/components/notes';
import {
  Banner,
  Button,
  Card,
  CardBody,
  CardHeader,
  ConfirmDialog,
  DataTable,
  Dialog,
  EmptyState,
  JobStatusBadge,
  KeyValueList,
  PageHeader,
  ProgressBar,
  Skeleton,
  TabPanel,
  Tabs,
  buttonClasses,
  toast,
  type Column,
} from '@/components/ui';
import { isScanActive, useDeleteSource, useSource, useStartScan, useTestSource, useUpdateSource } from '../api';
import { ConnectionStatusBadge, SourceKindBadge } from '../components/Badges';
import { ConnectionCheckResult } from '../components/ConnectionCheckResult';
import { ConnectionStrip, ConnectionView } from '../components/connection/ConnectionView';
import { SetupGuide } from '../components/connection/SetupGuide';
import { isStage, type StageKey } from '../components/connection/stages';
import { FileUpload } from '../components/FileUpload';
import { ModuleNav } from '../components/ModuleNav';
import { SourceForm } from '../components/SourceForm';
import { connectionFrom, initialValues } from '../lib/sourceForm';
import { useErrorText } from '../lib/text';
import type { Scan, SourceDetail, SourcePatch } from '../types';

function EditSourceDialog({ source, open, onOpenChange }: { source: SourceDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation('discovery');
  const update = useUpdateSource(source.id);
  const errorText = useErrorText();
  const [serverError, setServerError] = useState<string | null>(null);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} size="lg" title={t('detail.edit_title')} description={source.name}>
      {open && (
        <SourceForm
          mode="edit"
          initial={initialValues(source)}
          submitLabel={t('actions.save_changes')}
          submitting={update.isPending}
          serverError={serverError}
          onCancel={() => onOpenChange(false)}
          onSubmit={async (v) => {
            setServerError(null);
            const body: SourcePatch = {
              name: v.name.trim(),
              owner: v.owner.trim(),
              business_description: v.business_description.trim(),
              environment: v.environment,
              access_limits: v.access_limits.trim(),
              visible_to_roles: v.visible_to_roles,
              sample_size: Number(v.sample_size) || 500,
            };
            if (source.kind !== 'file') {
              const connection = connectionFrom(v, true);
              if (!v.password) delete connection.password;
              body.connection = connection;
            }
            try {
              await update.mutateAsync(body);
              toast.success(t('detail.saved'));
              onOpenChange(false);
            } catch (err) {
              setServerError(errorText(err));
            }
          }}
        />
      )}
    </Dialog>
  );
}

function ScanStatsLine({ scan }: { scan: Scan }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const s = scan.stats;
  const ai = s.ai;
  return (
    <span className="flex flex-col text-xs text-fg-muted">
      <span>
        {t('detail.scan_stats', {
          tables: f.number(s.tables ?? 0),
          columns: f.number(s.columns ?? 0),
          personal: f.number(s.personal ?? 0),
          sensitive: f.number(s.sensitive ?? 0),
          review: f.number(s.needs_review ?? 0),
        })}
      </span>
      {ai && (
        <span className="text-fg-subtle">
          {ai.status === 'ok' || ai.status === 'partial'
            ? t('detail.scan_ai', {
                model: ai.model ?? '',
                answered: f.number(ai.columns_answered),
                selected: f.number(ai.columns_selected),
                calls: f.number(ai.calls),
                raised: f.number(ai.columns_raised),
                seconds: f.number(ai.seconds, { maximumFractionDigits: 0 }),
              })
            : t('detail.scan_ai_off', { reason: t(`ai_errors.${ai.reason ?? 'ai_disabled'}`, { defaultValue: ai.reason ?? '' }) })}
        </span>
      )}
    </span>
  );
}

export default function SourceDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const { can } = useAuth();
  const navigate = useNavigate();
  const source = useSource(id);
  const testSource = useTestSource(id ?? '');
  const startScan = useStartScan(id ?? '');
  const remove = useDeleteSource();
  const errorText = useErrorText();
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [params, setParams] = useSearchParams();
  const data = source.data;
  const rawTab = params.get('tab');
  const tab = rawTab === 'connection' || rawTab === 'notes' || (rawTab === 'access' && data?.kind !== 'file') ? rawTab : 'overview';
  const notes = useNoteCount(id ? noteRef('discovery', 'source', id) : '');
  const rawStage = params.get('stage');
  const stage: StageKey = isStage(rawStage) ? rawStage : 'connector';
  const openStage = (s: StageKey) =>
    setParams(
      (p) => {
        const next = new URLSearchParams(p);
        next.set('tab', 'connection');
        next.set('stage', s);
        return next;
      },
      { replace: true },
    );
  const setTab = (value: string) =>
    setParams(
      (p) => {
        const next = new URLSearchParams(p);
        if (value === 'overview') next.delete('tab');
        else next.set('tab', value);
        return next;
      },
      { replace: true },
    );

  if (source.isPending) {
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-10 w-80" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }
  if (!data) {
    return <EmptyState icon={<Database />} title={t('detail.not_found')} action={<Link to="/m/discovery/sources" className={buttonClasses({ variant: 'secondary' })}>{t('subnav.sources')}</Link>} />;
  }

  const running = data.scans.find(isScanActive);
  const pendingFile = data.kind === 'file' && !data.file?.pending_scan;
  const scanColumns: Column<Scan>[] = [
    { id: 'created', header: t('detail.col.started'), cell: (s) => <span className="num">{f.dateTime(s.started_at ?? s.created_at)}</span> },
    { id: 'status', header: t('detail.col.status'), cell: (s) => <JobStatusBadge value={s.status} /> },
    {
      id: 'result',
      header: t('detail.col.result'),
      cell: (s) =>
        isScanActive(s) ? (
          <ProgressBar value={s.progress} size="sm" ariaLabel={t('sources.scanning')} className="max-w-56" />
        ) : s.error ? (
          <span className="text-sm text-danger-strong">{t(`errors.discovery_${s.error}`, { defaultValue: s.error })}</span>
        ) : (
          <ScanStatsLine scan={s} />
        ),
    },
    {
      id: 'duration',
      header: t('detail.col.duration'),
      numeric: true,
      hideBelow: 'md',
      cell: (s) => (s.stats.duration_ms ? t('detail.seconds', { value: f.number(s.stats.duration_ms / 1000, { maximumFractionDigits: 1 }) }) : '—'),
    },
    { id: 'by', header: t('detail.col.by'), hideBelow: 'md', cell: (s) => s.triggered_by ?? t('detail.system') },
  ];

  const scanNow = async () => {
    try {
      await startScan.mutateAsync();
      toast.success(t('detail.scan_started'));
    } catch (err) {
      toast.error(errorText(err));
    }
  };
  const runTest = async () => {
    try {
      await testSource.mutateAsync();
    } catch (err) {
      toast.error(errorText(err));
    }
  };
  const check = testSource.data ?? data.connection_check;

  return (
    <div>
      <PageHeader
        icon={<Database />}
        title={data.name}
        description={data.business_description || undefined}
        meta={
          <span className="flex items-center gap-2">
            <SourceKindBadge value={data.kind} />
            <ConnectionStatusBadge value={data.connection_status} />
          </span>
        }
        actions={
          <>
            <Link to={`/m/discovery/catalog?source_id=${data.id}`} className={buttonClasses({ variant: 'secondary' })}>
              <TableProperties aria-hidden className="size-4" />
              {t('detail.open_catalog')}
            </Link>
            {can('discovery.manage_sources') && data.kind !== 'file' && (
              <Button variant="secondary" icon={<PlugZap aria-hidden />} onClick={runTest} loading={testSource.isPending}>
                {t('actions.test_connection')}
              </Button>
            )}
            {can('discovery.scan') && (
              <Button icon={<ScanSearch aria-hidden />} onClick={scanNow} loading={startScan.isPending} disabled={!!running || pendingFile}>
                {t('actions.scan_now')}
              </Button>
            )}
          </>
        }
      />
      <ModuleNav />

      <Tabs
        label={t('detail.tabs_label')}
        value={tab}
        onValueChange={setTab}
        items={[
          { value: 'overview', label: t('detail.tab_overview'), icon: <Database aria-hidden /> },
          { value: 'connection', label: t('detail.tab_connection'), icon: <Waypoints aria-hidden /> },
          ...(data.kind !== 'file' ? [{ value: 'access', label: t('detail.tab_access'), icon: <KeyRound aria-hidden /> }] : []),
          { value: 'notes', label: t('detail.tab_notes'), icon: <MessageSquareText aria-hidden />, count: notes.data?.total || undefined },
        ]}
      >
        <TabPanel value="notes">
          <NotesPanel objectRef={noteRef('discovery', 'source', data.id)} />
        </TabPanel>
        <TabPanel value="connection">
          <ConnectionView sourceId={data.id} stage={stage} onStage={openStage} />
        </TabPanel>
        {data.kind !== 'file' && (
          <TabPanel value="access">
            <SetupGuide source={data} />
          </TabPanel>
        )}
        <TabPanel value="overview">
          <div className="flex flex-col gap-6">
            {running && (
              <Card>
                <CardBody className="pt-4">
                  <ProgressBar value={running.progress} label={t('detail.scanning_now')} />
                </CardBody>
              </Card>
            )}
            {pendingFile && (
              <Banner tone="info" title={t('detail.file_needed_title')}>
                {t('detail.file_needed_body')}
              </Banner>
            )}

            <div className="grid gap-6 lg:grid-cols-3">
              <Card className="lg:col-span-2">
                <CardHeader
                  title={t('detail.asset_title')}
                  actions={
                    can('discovery.manage_sources') && (
                      <>
                        <Button variant="ghost" size="sm" icon={<Pencil aria-hidden />} onClick={() => setEditing(true)}>
                          {t('actions.edit')}
                        </Button>
                        <Button variant="ghost" size="sm" icon={<Trash2 aria-hidden />} onClick={() => setDeleting(true)}>
                          {t('actions.delete')}
                        </Button>
                      </>
                    )
                  }
                />
                <CardBody>
                  <KeyValueList
                    items={[
                      { key: 'owner', label: t('form.owner'), value: data.owner || '—' },
                      { key: 'env', label: t('form.environment'), value: t(`environments.${data.environment}`) },
                      { key: 'access', label: t('form.access_limits'), value: data.access_limits || '—' },
                      {
                        key: 'visible',
                        label: t('form.visible_to'),
                        value: data.visible_to_roles.length
                          ? f.list(data.visible_to_roles.map((r) => t(`common:roles.${r}`, { defaultValue: r })))
                          : t('detail.visible_all'),
                      },
                      ...(data.connection
                        ? [
                            {
                              key: 'conn',
                              label: t('detail.connection'),
                              value: (
                                <code dir="ltr" className="text-sm">
                                  {data.connection.username}@{data.connection.host}
                                  {data.connection.port ? `:${data.connection.port}` : ''}/{data.connection.database}
                                </code>
                              ),
                            },
                            {
                              key: 'schemas',
                              label: t('form.schemas'),
                              value: data.connection.schemas.length ? <code dir="ltr">{data.connection.schemas.join(', ')}</code> : t('detail.all_schemas'),
                            },
                          ]
                        : []),
                      ...(data.file
                        ? [
                            {
                              key: 'file',
                              label: t('detail.file'),
                              value: (
                                <span>
                                  <code dir="ltr">{data.file.filename}</code>{' '}
                                  <span className="num text-xs text-fg-muted">
                                    {f.bytes(data.file.size_bytes)} · {f.dateTime(data.file.uploaded_at)}
                                  </span>
                                </span>
                              ),
                            },
                          ]
                        : []),
                      { key: 'sample', label: t('form.sample_size'), value: <span className="num">{f.number(data.sample_size)}</span> },
                    ]}
                  />
                </CardBody>
              </Card>
              <Card>
                <CardHeader title={t('detail.catalog_title')} />
                <CardBody>
                  <KeyValueList
                    items={[
                      { key: 'tables', label: t('kpi.tables_label'), value: <span className="num">{f.number(data.stats.tables)}</span> },
                      { key: 'columns', label: t('kpi.columns'), value: <span className="num">{f.number(data.stats.columns)}</span> },
                      { key: 'personal', label: t('kpi.personal'), value: <span className="num">{f.number(data.stats.personal)}</span> },
                      { key: 'sensitive', label: t('kpi.sensitive'), value: <span className="num">{f.number(data.stats.sensitive)}</span> },
                      { key: 'pending', label: t('kpi.pending_review'), value: <span className="num">{f.number(data.stats.pending_review)}</span> },
                      { key: 'confirmed', label: t('kpi.confirmed_label'), value: <span className="num">{f.number(data.stats.confirmed)}</span> },
                    ]}
                  />
                </CardBody>
              </Card>
            </div>

            <Card>
              <CardHeader
                title={t('conn.title')}
                description={t('conn.strip_description')}
                actions={
                  <Link to={`/m/discovery/map?source=${data.id}`} className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
                    <Waypoints aria-hidden className="size-4" />
                    {t('conn.open_map')}
                  </Link>
                }
              />
              <CardBody>
                <ConnectionStrip sourceId={data.id} onOpen={openStage} />
              </CardBody>
            </Card>

            {data.kind !== 'file' && check && (
              <Card>
                <CardHeader
                  title={t('detail.connection_check')}
                  description={check.checked_at ? t('detail.checked_at', { at: f.dateTime(check.checked_at) }) : undefined}
                />
                <CardBody>
                  <ConnectionCheckResult check={check} />
                </CardBody>
              </Card>
            )}

            {data.kind === 'file' && can('discovery.manage_sources') && (
              <Card>
                <CardHeader title={t('upload.title')} description={t('upload.replace_help')} />
                <CardBody>
                  <FileUpload sourceId={data.id} />
                </CardBody>
              </Card>
            )}

            <Card>
              <CardHeader title={t('detail.scans_title')} description={t('detail.scans_description')} />
              <CardBody>
                <DataTable
                  caption={t('detail.scans_title')}
                  columns={scanColumns}
                  rows={data.scans}
                  getRowId={(s) => s.id}
                  dense
                  empty={<EmptyState compact icon={<ScanSearch />} title={t('detail.no_scans')} description={t('detail.no_scans_hint')} />}
                />
              </CardBody>
            </Card>
          </div>
        </TabPanel>
      </Tabs>

      <EditSourceDialog source={data} open={editing} onOpenChange={setEditing} />
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        tone="danger"
        title={t('detail.delete_title')}
        description={t('detail.delete_body')}
        confirmLabel={t('actions.delete')}
        confirmText={data.name}
        onConfirm={async () => {
          try {
            await remove.mutateAsync(data.id);
            toast.success(t('detail.deleted'));
            navigate('/m/discovery/sources');
          } catch (err) {
            toast.error(errorText(err));
            throw err;
          }
        }}
      />
    </div>
  );
}
