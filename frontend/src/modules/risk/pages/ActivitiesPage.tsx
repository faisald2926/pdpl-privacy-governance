import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ClipboardList, Plus, Search } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { Badge, Card, DataTable, EmptyState, Input, PageHeader, Select, buttonClasses, type Column } from '@/components/ui';
import { useActivities, type ActivityRow } from '../api';
import { LevelBadge, PriorityBadge, WorkflowBadge } from '../components/common';

function useDebounced<T>(value: T, delay = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setV(value), delay);
    return () => window.clearTimeout(id);
  }, [value, delay]);
  return v;
}

const STATUS_FILTERS = ['draft', 'incomplete', 'submitted', 'returned', 'approved', 'stale', 'needs_re_review'] as const;
const LEVELS = ['low', 'medium', 'high', 'very_high'] as const;

export default function ActivitiesPage() {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const navigate = useNavigate();
  const { can } = useAuth();
  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [level, setLevel] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const debounced = useDebounced(q);
  const activities = useActivities({ q: debounced || undefined, status: status || undefined, level: level || undefined, page, page_size: pageSize });

  useEffect(() => setPage(1), [debounced, status, level]);

  const columns: Column<ActivityRow>[] = [
    {
      id: 'name',
      header: t('activities.col.name'),
      sortable: true,
      sortValue: (r) => f.l10n(r.name),
      cell: (r) => (
        <div className="min-w-0">
          <Link to={`/m/risk/activities/${r.id}`} className="font-medium text-fg hover:text-primary hover:underline" onClick={(e) => e.stopPropagation()}>
            {f.l10n(r.name)}
          </Link>
          <p className="truncate text-xs text-fg-muted">
            {r.owner}
            {r.department && ` · ${r.department}`}
          </p>
        </div>
      ),
    },
    {
      id: 'purpose',
      header: t('activities.col.purpose'),
      hideBelow: 'lg',
      cell: (r) => (r.purpose_category ? t(`enum.purpose_category.${r.purpose_category}`) : <span className="text-warning-strong">{t('facts.unknown')}</span>),
    },
    {
      id: 'dpia',
      header: t('activities.col.dpia'),
      hideBelow: 'md',
      sortable: true,
      sortValue: (r) => r.assessment.dpia_required,
      cell: (r) => (r.assessment.dpia_required ? <Badge tone="warning">{t('activities.dpia_required')}</Badge> : <span className="text-sm text-fg-muted">{t('activities.dpia_not_required')}</span>),
    },
    {
      id: 'inherent',
      header: t('activities.col.inherent'),
      hideBelow: 'md',
      sortable: true,
      sortValue: (r) => LEVELS.indexOf(r.assessment.inherent_level ?? 'low'),
      cell: (r) => <LevelBadge level={r.assessment.inherent_level} />,
    },
    {
      id: 'residual',
      header: t('activities.col.residual'),
      sortable: true,
      sortValue: (r) => LEVELS.indexOf(r.assessment.residual_level ?? 'low'),
      cell: (r) => <LevelBadge level={r.assessment.residual_level} />,
    },
    {
      id: 'status',
      header: t('activities.col.status'),
      cell: (r) => (
        <span className="flex flex-wrap items-center gap-1.5">
          <WorkflowBadge status={r.assessment.status} stale={r.assessment.stale} />
          {r.assessment.missing_count > 0 && (
            <Badge tone="warning" variant="outline">
              {t('activities.missing', { count: r.assessment.missing_count, formatted: f.number(r.assessment.missing_count) })}
            </Badge>
          )}
        </span>
      ),
    },
    {
      id: 'priority',
      header: t('activities.col.priority'),
      sortable: true,
      sortValue: (r) => r.assessment.review_priority ?? 'P9',
      cell: (r) => <PriorityBadge priority={r.assessment.review_priority} />,
    },
    {
      id: 'updated',
      header: t('activities.col.updated'),
      hideBelow: 'lg',
      sortable: true,
      sortValue: (r) => r.updated_at,
      cell: (r) => <span className="text-sm text-fg-muted">{f.relative(r.updated_at)}</span>,
    },
  ];

  const statusOptions = STATUS_FILTERS.map((s) => ({ value: s, label: t(`activities.filter.${s}`) }));
  const levelOptions = LEVELS.map((l) => ({ value: l, label: t(`level.${l}`) }));

  return (
    <div>
      <PageHeader
        icon={<ClipboardList />}
        title={t('activities.title')}
        description={t('activities.description')}
        actions={
          can('risk.edit') ? (
            <Link to="/m/risk/activities/new" className={buttonClasses({ variant: 'primary' })}>
              <Plus aria-hidden className="size-4" />
              {t('home.new_activity')}
            </Link>
          ) : undefined
        }
      />
      <Card>
        <div className="flex flex-wrap items-center gap-3 border-b border-line p-3">
          <Input
            className="w-72 max-w-full"
            leading={<Search aria-hidden className="size-4" />}
            placeholder={t('activities.search')}
            aria-label={t('activities.search')}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <Select className="w-52" aria-label={t('activities.filter.status')} placeholder={t('activities.filter.any_status')} options={statusOptions} value={status} onChange={(e) => setStatus(e.target.value)} />
          <Select className="w-44" aria-label={t('activities.filter.level')} placeholder={t('activities.filter.any_level')} options={levelOptions} value={level} onChange={(e) => setLevel(e.target.value)} />
          {activities.data && <span className="ms-auto text-sm text-fg-muted">{t('activities.count', { count: activities.data.total, formatted: f.number(activities.data.total) })}</span>}
        </div>
        <DataTable
          caption={t('activities.title')}
          columns={columns}
          rows={activities.data?.items}
          loading={activities.isLoading}
          getRowId={(r) => r.id}
          onRowClick={(r) => navigate(`/m/risk/activities/${r.id}`)}
          empty={<EmptyState compact icon={<ClipboardList />} title={t('activities.empty.title')} description={t('activities.empty.body')} />}
          pagination={
            activities.data
              ? {
                  page,
                  pageSize,
                  total: activities.data.total,
                  onPageChange: setPage,
                  onPageSizeChange: (s) => {
                    setPageSize(s);
                    setPage(1);
                  },
                }
              : undefined
          }
        />
      </Card>
    </div>
  );
}
