import { Link, useSearchParams } from 'react-router-dom';
import { ClipboardList, FileWarning, Gauge, Hourglass, KanbanSquare, ListChecks, Plus, RefreshCcw, ShieldAlert, TriangleAlert, Workflow } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import {
  Card,
  CardBody,
  CardHeader,
  EmptyState,
  PageHeader,
  SegmentedControl,
  Skeleton,
  StatTile,
  buttonClasses,
} from '@/components/ui';
import { useOverview, useRiskMeta, type QueueItem } from '../api';
import { LevelBadge, PriorityBadge, WorkflowBadge } from '../components/common';
import { HeatMap } from '../components/HeatMap';
import { LineagePanel } from '../components/LineagePanel';
import { isolate } from '../labels';

function QueueList({ items, empty, kind }: { items: QueueItem[]; empty: string; kind: 'review' | 'pending' | 'blocked' }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  if (items.length === 0) return <p className="py-6 text-center text-sm text-fg-muted">{empty}</p>;
  return (
    <ul className="-mx-5 divide-y divide-line">
      {items.map((item) => {
        const reason = item.reasons[item.reasons.length - 1];
        return (
          <li key={item.assessment_id}>
            <Link to={`/m/risk/assessments/${item.assessment_id}`} className="flex items-start gap-3 px-5 py-3 hover:bg-surface-2">
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium text-fg">{f.l10n(item.name)}</p>
                <p className="mt-0.5 text-sm text-fg-muted">
                  {kind === 'review' && reason && (reason.text ? f.l10n(reason.text) : t(`reasons.${reason.key}`, { defaultValue: reason.key, element: isolate(String(reason.params.element ?? '')) }))}
                  {kind === 'pending' && t('home.pending.by_owner', { owner: item.owner })}
                  {kind === 'blocked' && t('home.blocked.missing', { count: item.missing_count, formatted: f.number(item.missing_count) })}
                </p>
                {kind === 'review' && item.review_due_at && (
                  <p className="mt-0.5 text-xs text-fg-subtle">{t('home.queue.due', { date: f.date(item.review_due_at) })}</p>
                )}
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1.5">
                <PriorityBadge priority={item.review_priority} from={kind === 'review' ? reason?.from_priority : undefined} />
                <span className="flex items-center gap-1.5">
                  <WorkflowBadge status={item.status} stale={item.stale} />
                  <LevelBadge level={item.residual_level} size="sm" />
                </span>
              </div>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

export default function HomePage() {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { can } = useAuth();
  const overview = useOverview();
  const meta = useRiskMeta();
  // Deep links: `?map=inherent&cell=3-2` opens a heat-map cell's list.
  const [params, setParams] = useSearchParams();
  const map: 'residual' | 'inherent' = params.get('map') === 'inherent' ? 'inherent' : 'residual';
  const cell = params.get('cell');
  const setParam = (key: string, value: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  const data = overview.data;
  const canEdit = can('risk.edit');

  const newButton = canEdit ? (
    <Link to="/m/risk/activities/new" className={buttonClasses({ variant: 'primary' })}>
      <Plus aria-hidden className="size-4" />
      {t('home.new_activity')}
    </Link>
  ) : undefined;

  return (
    <div>
      <PageHeader
        icon={<Gauge />}
        title={t('home.title')}
        description={t('home.description')}
        actions={
          <>
            <Link to="/m/risk/activities" className={buttonClasses({ variant: 'secondary' })}>
              <ClipboardList aria-hidden className="size-4" />
              {t('home.register')}
            </Link>
            <Link to="/m/risk/actions" className={buttonClasses({ variant: 'secondary' })}>
              <KanbanSquare aria-hidden className="size-4" />
              {t('home.actions')}
            </Link>
            {newButton}
          </>
        }
      />

      {overview.isLoading || !data ? (
        <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      ) : data.kpis.activities === 0 ? (
        <Card>
          <EmptyState icon={<ClipboardList />} title={t('home.empty.title')} description={t('home.empty.body')} action={newButton} />
        </Card>
      ) : (
        <div className="flex flex-col gap-6">
          <section aria-label={t('home.kpis')} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6">
            <StatTile label={t('home.kpi.activities')} value={f.number(data.kpis.activities)} icon={<ClipboardList />} hint={t('home.kpi.approved', { count: data.kpis.approved, formatted: f.number(data.kpis.approved) })} />
            <StatTile label={t('home.kpi.high_residual')} value={f.number(data.kpis.high_residual)} tone={data.kpis.high_residual ? 'danger' : 'good'} icon={<ShieldAlert />} />
            <StatTile label={t('home.kpi.dpia_required')} value={f.number(data.kpis.dpia_required)} tone={data.kpis.dpia_required ? 'warning' : 'neutral'} icon={<FileWarning />} />
            <StatTile label={t('home.kpi.pending_approval')} value={f.number(data.kpis.pending_approval)} tone={data.kpis.pending_approval ? 'warning' : 'neutral'} icon={<Hourglass />} />
            <StatTile label={t('home.kpi.stale')} value={f.number(data.kpis.stale)} tone={data.kpis.stale ? 'danger' : 'good'} icon={<RefreshCcw />} hint={t('home.kpi.re_review', { count: data.kpis.needs_re_review, formatted: f.number(data.kpis.needs_re_review) })} />
            <StatTile label={t('home.kpi.blocked')} value={f.number(data.kpis.blocked)} tone={data.kpis.blocked ? 'warning' : 'good'} icon={<TriangleAlert />} />
          </section>

          <div className="grid gap-6 lg:grid-cols-5">
            <Card className="lg:col-span-3">
              <CardHeader
                title={t('home.heatmap.title')}
                description={t('home.heatmap.description')}
                actions={
                  <SegmentedControl
                    label={t('home.heatmap.switch')}
                    value={map}
                    onChange={(v) => setParam('map', v === 'residual' ? null : v)}
                    options={[
                      { value: 'residual', label: t('home.heatmap.residual') },
                      { value: 'inherent', label: t('home.heatmap.inherent') },
                    ]}
                  />
                }
              />
              <CardBody>
                <HeatMap
                  cells={map === 'residual' ? data.heatmap_residual : data.heatmap_inherent}
                  meta={meta.data}
                  residual={map === 'residual'}
                  selected={cell}
                  onSelect={(key) => setParam('cell', key)}
                />
              </CardBody>
            </Card>
            <Card className="lg:col-span-2">
              <CardHeader icon={<RefreshCcw />} title={t('home.queue.title')} description={t('home.queue.description')} />
              <CardBody>
                <QueueList items={data.re_review_queue} empty={t('home.queue.empty')} kind="review" />
              </CardBody>
            </Card>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader icon={<Hourglass />} title={t('home.pending.title')} description={t('home.pending.description')} />
              <CardBody>
                <QueueList items={data.pending_approval} empty={t('home.pending.empty')} kind="pending" />
              </CardBody>
            </Card>
            <Card>
              <CardHeader icon={<ListChecks />} title={t('home.blocked.title')} description={t('home.blocked.description')} />
              <CardBody>
                <QueueList items={data.blocked} empty={t('home.blocked.empty')} kind="blocked" />
              </CardBody>
            </Card>
          </div>

          <LineagePanel />

          <p className="flex items-center gap-2 text-xs text-fg-subtle">
            <Workflow aria-hidden className="size-3.5 shrink-0" />
            {t('home.flow_hint')}
          </p>
          <p className="text-xs text-fg-subtle">
            {t('home.rules_footer', {
              version: data.rules_version,
              date: f.date(data.rules_last_verified),
              approval: t(`rules_approval.${data.rules_approval}`, { defaultValue: data.rules_approval }),
            })}
          </p>
        </div>
      )}
    </div>
  );
}
