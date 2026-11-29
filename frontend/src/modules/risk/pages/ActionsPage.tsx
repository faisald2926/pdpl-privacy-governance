import { useState, type DragEvent, type KeyboardEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AlarmClock, CircleAlert, Columns3, KanbanSquare, List, Plus, ShieldAlert, ShieldCheck, ShieldEllipsis } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import {
  Badge,
  Card,
  DataTable,
  EmptyState,
  Input,
  PageHeader,
  SegmentedControl,
  Select,
  Skeleton,
  StatTile,
  Tooltip,
  buttonClasses,
  cn,
  toast,
  type Column,
} from '@/components/ui';
import { useActionBoard, useUpdateMitigation, type ActionFilters, type ActionItem, type MitigationState, type RiskLevel, type UncoveredRisk } from '../api';
import { LevelBadge, MitigationStatusBadge } from '../components/common';

/*
 * Mitigation action board: an action and an owner per risk. Every safeguard by status (or as a
 * list), filterable by activity, owner and risk level, with overdue ones highlighted. Owner, due
 * date and status are edited in place through PATCH /mitigations/{id} (re-assessed and audited).
 */

const STATES: MitigationState[] = ['planned', 'in_progress', 'implemented'];
const LEVELS: RiskLevel[] = ['low', 'medium', 'high', 'very_high'];

function useUpdate() {
  const { t } = useTranslation('risk');
  const update = useUpdateMitigation();
  return {
    pending: update.isPending,
    save: (id: string, body: { owner?: string; due_date?: string | null; status?: MitigationState }) =>
      update.mutate({ id, body }, { onSuccess: () => toast.success(t('actions.saved')) }),
  };
}

/** Owner in place: click (or Enter) to edit, Enter or leaving the field saves, Escape cancels. */
function OwnerField({ item, editable }: { item: ActionItem; editable: boolean }) {
  const { t } = useTranslation('risk');
  const { save } = useUpdate();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(item.owner);
  if (!editable) return <span className="truncate text-sm text-fg">{item.owner}</span>;
  if (!editing) {
    return (
      <button
        type="button"
        className="max-w-full truncate rounded-sm text-start text-sm text-fg underline decoration-line-strong decoration-dotted underline-offset-4 hover:decoration-primary"
        onClick={() => {
          setValue(item.owner);
          setEditing(true);
        }}
        aria-label={t('actions.edit_owner', { owner: item.owner })}
      >
        {item.owner}
      </button>
    );
  }
  const commit = () => {
    setEditing(false);
    const next = value.trim();
    if (next && next !== item.owner) save(item.id, { owner: next });
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') commit();
    if (e.key === 'Escape') setEditing(false);
  };
  return <Input autoFocus aria-label={t('mitigations.owner')} value={value} onChange={(e) => setValue(e.target.value)} onBlur={commit} onKeyDown={onKey} className="h-8" />;
}

function DueField({ item, editable }: { item: ActionItem; editable: boolean }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { save } = useUpdate();
  const tone = item.overdue ? 'text-danger-strong font-medium' : item.due_soon ? 'text-warning-strong' : 'text-fg-muted';
  if (!editable) {
    return <span className={cn('text-sm', tone)}>{item.due_date ? f.date(item.due_date) : t('actions.no_due')}</span>;
  }
  return (
    <input
      type="date"
      dir="ltr"
      aria-label={t('mitigations.due')}
      value={item.due_date ?? ''}
      onChange={(e) => save(item.id, { due_date: e.target.value || null })}
      className={cn('h-8 rounded-md border border-line bg-surface px-2 text-sm focus-visible:outline-2 focus-visible:outline-focus', tone)}
    />
  );
}

function StatusField({ item, editable }: { item: ActionItem; editable: boolean }) {
  const { t } = useTranslation('risk');
  const { save } = useUpdate();
  if (!editable) return <MitigationStatusBadge status={item.status} />;
  return (
    <Select
      size="sm"
      aria-label={t('mitigations.status')}
      value={item.status}
      options={STATES.map((s) => ({ value: s, label: t(`mitigation_status.${s}`) }))}
      onChange={(e) => save(item.id, { status: e.target.value as MitigationState })}
    />
  );
}

function Effect({ item }: { item: ActionItem }) {
  const { t } = useTranslation('risk');
  if (item.applied) {
    return (
      <Badge size="sm" tone="success" icon={<ShieldCheck aria-hidden />}>
        {t('actions.effect.applied')}
      </Badge>
    );
  }
  if (item.status === 'implemented' && !item.evidenced) {
    return (
      <Tooltip content={t('actions.effect.no_evidence_hint')}>
        <span>
          <Badge size="sm" tone="warning" variant="provisional" icon={<ShieldAlert aria-hidden />}>
            {t('actions.effect.no_evidence')}
          </Badge>
        </span>
      </Tooltip>
    );
  }
  return (
    <Badge size="sm" tone="neutral" variant="provisional" icon={<ShieldEllipsis aria-hidden />}>
      {t(`ignored.${item.ignored_reason ?? 'no_evidence'}`)}
    </Badge>
  );
}

function ActionCard({ item, editable, onDragStart }: { item: ActionItem; editable: boolean; onDragStart: (e: DragEvent, id: string) => void }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  return (
    <li
      draggable={editable}
      onDragStart={(e) => onDragStart(e, item.id)}
      className={cn(
        'flex flex-col gap-2 rounded-lg border bg-surface p-3 shadow-xs',
        item.overdue ? 'border-danger-line' : 'border-line',
        editable && 'cursor-grab active:cursor-grabbing',
      )}
    >
      <div className="flex items-start gap-2">
        <p className="min-w-0 flex-1 text-sm font-semibold text-fg">{f.l10n(item.title)}</p>
        {item.overdue && (
          <Badge size="sm" tone="danger" icon={<AlarmClock aria-hidden />}>
            {t('mitigations.overdue')}
          </Badge>
        )}
      </div>
      <Link to={`/m/risk/assessments/${item.assessment_id}?tab=mitigations`} className="truncate text-xs text-primary hover:underline">
        {f.l10n(item.activity_name)}
      </Link>
      {item.risks.length > 0 && (
        <ul className="flex flex-wrap gap-1">
          {item.risks.map((r) => (
            <li key={r.key}>
              <Tooltip content={t('actions.risk_level', { level: t(`level.${r.residual_level}`) })}>
                <span>
                  <Badge size="sm" tone={r.residual_level === 'low' ? 'success' : r.residual_level === 'medium' ? 'sev1' : r.residual_level === 'high' ? 'sev2' : 'sev3'} variant="outline">
                    {f.l10n(r.title)}
                  </Badge>
                </span>
              </Tooltip>
            </li>
          ))}
        </ul>
      )}
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-3 gap-y-1.5 text-xs">
        <dt className="text-fg-muted">{t('mitigations.owner')}</dt>
        <dd className="min-w-0">
          <OwnerField item={item} editable={editable} />
        </dd>
        <dt className="text-fg-muted">{t('mitigations.due')}</dt>
        <dd>
          <DueField item={item} editable={editable} />
        </dd>
        <dt className="text-fg-muted">{t('mitigations.status')}</dt>
        <dd>
          <StatusField item={item} editable={editable} />
        </dd>
      </dl>
      <Effect item={item} />
    </li>
  );
}

function UncoveredCard({ risk, editable }: { risk: UncoveredRisk; editable: boolean }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-dashed border-warning-line bg-warning-soft/50 p-3">
      <div className="flex items-start gap-2">
        <p className="min-w-0 flex-1 text-sm font-semibold text-fg">{f.l10n(risk.risk_title)}</p>
        <LevelBadge level={risk.residual_level} size="sm" />
      </div>
      <Link to={`/m/risk/assessments/${risk.assessment_id}`} className="truncate text-xs text-primary hover:underline">
        {f.l10n(risk.activity_name)}
      </Link>
      <p className="text-xs text-fg-muted">{t('actions.accountable', { owner: risk.activity_owner })}</p>
      {editable && (
        <div className="flex flex-wrap gap-1.5">
          {(risk.suggested.length ? risk.suggested : [{ id: 'custom', title: null }]).slice(0, 3).map((s) => (
            <Link
              key={s.id}
              to={`/m/risk/assessments/${risk.assessment_id}?tab=mitigations&add=${encodeURIComponent(s.id)}`}
              className={buttonClasses({ variant: 'secondary', size: 'sm', className: 'max-w-full' })}
            >
              <Plus aria-hidden className="size-3.5" />
              <span className="truncate">{s.title ? f.l10n(s.title) : t('actions.add_action')}</span>
            </Link>
          ))}
        </div>
      )}
    </li>
  );
}

function Board({ items, uncovered, editable }: { items: ActionItem[]; uncovered: UncoveredRisk[]; editable: boolean }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { save } = useUpdate();
  const [over, setOver] = useState<MitigationState | null>(null);
  const onDragStart = (e: DragEvent, id: string) => {
    e.dataTransfer.setData('text/plain', id);
    e.dataTransfer.effectAllowed = 'move';
  };
  const drop = (state: MitigationState) => (e: DragEvent) => {
    e.preventDefault();
    setOver(null);
    const id = e.dataTransfer.getData('text/plain');
    const item = items.find((i) => i.id === id);
    if (item && item.status !== state) save(id, { status: state });
  };
  const column = 'flex min-w-0 flex-col gap-3 rounded-xl border p-3';
  return (
    <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-4">
      <section className={cn(column, 'border-warning-line bg-surface-2')} aria-labelledby="col-uncovered">
        <h2 id="col-uncovered" className="flex items-center gap-2 text-sm font-semibold text-fg">
          <CircleAlert aria-hidden className="size-4 text-warning" />
          {t('actions.col.uncovered')}
          <span className="num ms-auto rounded-sm bg-surface-3 px-1.5 text-xs text-fg-muted">{f.number(uncovered.length)}</span>
        </h2>
        <p className="text-xs text-fg-muted">{t('actions.col.uncovered_hint')}</p>
        {uncovered.length === 0 ? (
          <p className="py-4 text-center text-xs text-fg-subtle">{t('actions.col.uncovered_empty')}</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {uncovered.map((r) => (
              <UncoveredCard key={`${r.assessment_id}-${r.risk_key}`} risk={r} editable={editable} />
            ))}
          </ul>
        )}
      </section>
      {STATES.map((state) => {
        const list = items.filter((i) => i.status === state);
        return (
          <section
            key={state}
            aria-labelledby={`col-${state}`}
            onDragOver={(e) => {
              if (!editable) return;
              e.preventDefault();
              setOver(state);
            }}
            onDragLeave={() => setOver(null)}
            onDrop={drop(state)}
            className={cn(column, 'border-line bg-surface-2', over === state && 'border-primary bg-primary-soft/40')}
          >
            <h2 id={`col-${state}`} className="flex items-center gap-2 text-sm font-semibold text-fg">
              <MitigationStatusBadge status={state} />
              <span className="num ms-auto rounded-sm bg-surface-3 px-1.5 text-xs text-fg-muted">{f.number(list.length)}</span>
            </h2>
            {list.length === 0 ? (
              <p className="py-4 text-center text-xs text-fg-subtle">{t('actions.col.empty')}</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {list.map((item) => (
                  <ActionCard key={item.id} item={item} editable={editable} onDragStart={onDragStart} />
                ))}
              </ul>
            )}
          </section>
        );
      })}
    </div>
  );
}

function ListView({ items, editable }: { items: ActionItem[]; editable: boolean }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const columns: Column<ActionItem>[] = [
    {
      id: 'action',
      header: t('actions.col.action'),
      sortable: true,
      sortValue: (i) => f.l10n(i.title),
      cell: (i) => (
        <div className="min-w-0">
          <p className="font-medium text-fg">{f.l10n(i.title)}</p>
          <Link to={`/m/risk/assessments/${i.assessment_id}?tab=mitigations`} className="text-xs text-primary hover:underline">
            {f.l10n(i.activity_name)}
          </Link>
        </div>
      ),
    },
    {
      id: 'level',
      header: t('actions.col.level'),
      sortable: true,
      sortValue: (i) => LEVELS.indexOf(i.risk_level ?? 'low'),
      cell: (i) => <LevelBadge level={i.risk_level} size="sm" />,
    },
    { id: 'owner', header: t('mitigations.owner'), sortable: true, sortValue: (i) => i.owner, cell: (i) => <OwnerField item={i} editable={editable} /> },
    { id: 'due', header: t('mitigations.due'), sortable: true, sortValue: (i) => i.due_date ?? '9999', cell: (i) => <DueField item={i} editable={editable} /> },
    { id: 'status', header: t('mitigations.status'), cell: (i) => <StatusField item={i} editable={editable} /> },
    { id: 'effect', header: t('mitigations.col.effect'), hideBelow: 'md', cell: (i) => <Effect item={i} /> },
  ];
  return (
    <Card>
      <DataTable
        caption={t('actions.title')}
        columns={columns}
        rows={items}
        getRowId={(i) => i.id}
        dense
        rowClassName={(i) => (i.overdue ? 'bg-danger-soft/40' : undefined)}
        empty={<EmptyState compact icon={<KanbanSquare />} title={t('actions.empty.title')} description={t('actions.empty.body')} />}
      />
    </Card>
  );
}

export default function ActionsPage() {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const view = params.get('view') === 'list' ? 'list' : 'board';
  const filters: ActionFilters = {
    activity_id: params.get('activity') || undefined,
    owner: params.get('owner') || undefined,
    level: (LEVELS.find((l) => l === params.get('level')) ?? undefined) as RiskLevel | undefined,
    status: view === 'list' ? (STATES.find((s) => s === params.get('status')) ?? undefined) : undefined,
  };
  const board = useActionBoard(filters);
  const editable = can('risk.edit');
  const set = (key: string, value: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  const data = board.data;

  return (
    <div>
      <PageHeader
        icon={<KanbanSquare />}
        title={t('actions.title')}
        description={t('actions.description')}
        actions={
          <SegmentedControl
            label={t('actions.view')}
            value={view}
            onChange={(v) => set('view', v === 'board' ? '' : v)}
            options={[
              { value: 'board', label: t('actions.board'), icon: <Columns3 aria-hidden /> },
              { value: 'list', label: t('actions.list'), icon: <List aria-hidden /> },
            ]}
          />
        }
      />
      {!data ? (
        <Skeleton className="h-96 w-full" />
      ) : (
        <div className="flex flex-col gap-5">
          <section aria-label={t('actions.kpis')} className="grid gap-3 sm:grid-cols-3 2xl:grid-cols-6">
            <StatTile label={t('mitigation_status.planned')} value={f.number(data.counts.planned)} />
            <StatTile label={t('mitigation_status.in_progress')} value={f.number(data.counts.in_progress)} tone="neutral" />
            <StatTile label={t('mitigation_status.implemented')} value={f.number(data.counts.implemented)} tone="good" />
            <StatTile label={t('actions.kpi.overdue')} value={f.number(data.counts.overdue)} tone={data.counts.overdue ? 'danger' : 'good'} />
            <StatTile label={t('actions.kpi.unevidenced')} value={f.number(data.counts.unevidenced)} tone={data.counts.unevidenced ? 'warning' : 'good'} hint={t('actions.kpi.unevidenced_hint')} />
            <StatTile label={t('actions.kpi.uncovered')} value={f.number(data.counts.uncovered)} tone={data.counts.uncovered ? 'warning' : 'good'} />
          </section>

          <Card>
            <div className="flex flex-wrap items-center gap-3 p-3">
              <Select
                className="w-64 max-w-full"
                aria-label={t('actions.filter.activity')}
                placeholder={t('actions.filter.any_activity')}
                value={filters.activity_id ?? ''}
                options={data.activities.map((a) => ({ value: a.id, label: f.l10n(a.name) }))}
                onChange={(e) => set('activity', e.target.value)}
              />
              <Select
                className="w-48"
                aria-label={t('actions.filter.owner')}
                placeholder={t('actions.filter.any_owner')}
                value={filters.owner ?? ''}
                options={data.owners.map((o) => ({ value: o, label: o }))}
                onChange={(e) => set('owner', e.target.value)}
              />
              <Select
                className="w-44"
                aria-label={t('actions.filter.level')}
                placeholder={t('actions.filter.any_level')}
                value={filters.level ?? ''}
                options={LEVELS.map((l) => ({ value: l, label: t(`level.${l}`) }))}
                onChange={(e) => set('level', e.target.value)}
              />
              {view === 'list' && (
                <Select
                  className="w-44"
                  aria-label={t('actions.filter.status')}
                  placeholder={t('actions.filter.any_status')}
                  value={filters.status ?? ''}
                  options={STATES.map((s) => ({ value: s, label: t(`mitigation_status.${s}`) }))}
                  onChange={(e) => set('status', e.target.value)}
                />
              )}
              <p className="ms-auto text-xs text-fg-muted">{editable ? t('actions.edit_hint') : t('actions.read_only')}</p>
            </div>
          </Card>

          {view === 'board' ? <Board items={data.items} uncovered={data.uncovered} editable={editable} /> : <ListView items={data.items} editable={editable} />}
          <p className="text-xs text-fg-subtle">{t('actions.footer')}</p>
        </div>
      )}
    </div>
  );
}
