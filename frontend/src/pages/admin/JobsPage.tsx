import { useEffect, useState } from 'react';
import { ListChecks } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { Job, JobStatus } from '@/app/api/types';
import { useFormat } from '@/app/i18n/format';
import { DataTable, EmptyState, FormField, Input, JobStatusBadge, PageHeader, ProgressBar, Select, Tooltip, type Column } from '@/components/ui';
import { useJobs } from './api';

const STATUSES: JobStatus[] = ['queued', 'running', 'retrying', 'succeeded', 'failed'];

export default function JobsPage() {
  const { t } = useTranslation('admin');
  const f = useFormat();
  const [kind, setKind] = useState('');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const jobs = useJobs({ kind: kind || undefined, status: status || undefined, page });

  useEffect(() => setPage(1), [kind, status]);

  const columns: Column<Job>[] = [
    {
      id: 'kind',
      header: t('jobs.col.kind'),
      cell: (j) => (
        <span className="flex flex-col">
          <span dir="ltr" className="text-start font-medium text-fg">
            {t(`common:job_kinds.${j.kind.replace(/\./g, '_')}`, { defaultValue: j.kind })}
          </span>
          <span dir="ltr" className="text-start text-xs text-fg-subtle">
            {j.id}
          </span>
        </span>
      ),
    },
    { id: 'status', header: t('jobs.col.status'), cell: (j) => <JobStatusBadge value={j.status} /> },
    {
      id: 'progress',
      header: t('jobs.col.progress'),
      width: '14rem',
      cell: (j) =>
        j.status === 'running' || j.status === 'retrying' ? (
          <ProgressBar value={j.progress} ariaLabel={t('jobs.col.progress')} size="sm" />
        ) : j.status === 'succeeded' ? (
          <span className="num text-fg-muted">{f.percent(1)}</span>
        ) : (
          <span className="text-fg-subtle">—</span>
        ),
    },
    { id: 'attempts', header: t('jobs.col.attempts'), numeric: true, cell: (j) => f.number(j.attempts) },
    {
      id: 'error',
      header: t('jobs.col.error'),
      hideBelow: 'md',
      cell: (j) =>
        j.error ? (
          <Tooltip content={<span dir="ltr">{j.error}</span>}>
            <span tabIndex={0} dir="ltr" className="block max-w-72 truncate text-start text-sm text-danger-strong">
              {j.error}
            </span>
          </Tooltip>
        ) : (
          <span className="text-fg-subtle">—</span>
        ),
    },
  ];

  return (
    <div>
      <PageHeader title={t('jobs.title')} description={t('jobs.description')} />
      <div className="mb-4 grid max-w-xl gap-4 sm:grid-cols-2">
        <FormField label={t('jobs.filter.kind')}>
          <Input dir="ltr" value={kind} onChange={(e) => setKind(e.target.value)} placeholder="discovery.scan" />
        </FormField>
        <FormField label={t('jobs.filter.status')}>
          <Select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            placeholder={t('jobs.filter.any_status')}
            options={STATUSES.map((s) => ({ value: s, label: t(`labels:job_status.${s}`) }))}
          />
        </FormField>
      </div>
      <DataTable
        caption={t('jobs.title')}
        columns={columns}
        rows={jobs.data?.items}
        getRowId={(j) => j.id}
        loading={jobs.isPending}
        empty={<EmptyState compact icon={<ListChecks />} title={t('jobs.empty')} description={t('jobs.empty_hint')} />}
        pagination={jobs.data ? { page, pageSize: jobs.data.page_size, total: jobs.data.total, onPageChange: setPage } : undefined}
      />
    </div>
  );
}
