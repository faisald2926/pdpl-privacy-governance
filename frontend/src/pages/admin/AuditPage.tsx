import { useEffect, useState } from 'react';
import { RefreshCw, ScrollText, ShieldCheck, ShieldX } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { AuditItem } from '@/app/api/types';
import { useFormat } from '@/app/i18n/format';
import { useModuleName, useResolvedModules } from '@/app/useModules';
import { Badge, Button, Card, DataTable, EmptyState, FormField, Input, PageHeader, Select, Skeleton, Tooltip, type Column } from '@/components/ui';
import { useAudit, useAuditVerify, type AuditFilters } from './api';
import { AuditActionLabel, AuditSummary } from './auditFormat';

function ChainBadge() {
  const { t } = useTranslation('admin');
  const f = useFormat();
  const verify = useAuditVerify();
  if (verify.isPending) return <Skeleton className="h-6 w-40" />;
  if (!verify.data) return <Badge tone="neutral">{t('audit.chain_unknown')}</Badge>;
  const d = verify.data;
  return (
    <span className="flex items-center gap-2">
      <Tooltip content={d.valid ? t('audit.chain_valid_help', { count: d.checked, formatted: f.number(d.checked) }) : t('audit.chain_broken_help', { id: d.first_broken_id ?? '' })}>
        <span tabIndex={0}>
          <Badge tone={d.valid ? 'success' : 'danger'} icon={d.valid ? <ShieldCheck aria-hidden /> : <ShieldX aria-hidden />}>
            {d.valid ? t('audit.chain_valid') : t('audit.chain_broken')}
          </Badge>
        </span>
      </Tooltip>
      <Button size="sm" variant="ghost" icon={<RefreshCw aria-hidden className={verify.isFetching ? 'size-4 animate-spin' : 'size-4'} />} onClick={() => void verify.refetch()}>
        {t('audit.verify_again')}
      </Button>
    </span>
  );
}

const EMPTY: Omit<AuditFilters, 'page' | 'page_size'> = { actor: '', action: '', entity_type: '', module: '', date_from: '', date_to: '' };

export default function AuditPage() {
  const { t } = useTranslation('admin');
  const f = useFormat();
  const { modules } = useResolvedModules();
  const moduleName = useModuleName();
  const [draft, setDraft] = useState(EMPTY);
  const [applied, setApplied] = useState(EMPTY);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const audit = useAudit({ ...applied, page, page_size: pageSize });

  useEffect(() => setPage(1), [applied]);

  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setDraft((d) => ({ ...d, [k]: e.target.value }));
  const active = Object.values(applied).some(Boolean);

  const columns: Column<AuditItem>[] = [
    { id: 'at', header: t('audit.col.at'), width: '11rem', cell: (a) => <span className="num whitespace-nowrap text-fg-muted">{f.dateTime(a.at)}</span> },
    { id: 'actor', header: t('audit.col.actor'), cell: (a) => (a.actor ? <span dir="ltr">{a.actor.username}</span> : <span className="text-fg-subtle">{t('audit.system')}</span>) },
    { id: 'action', header: t('audit.col.action'), cell: (a) => <AuditActionLabel action={a.action} /> },
    {
      id: 'module',
      header: t('audit.col.module'),
      hideBelow: 'md',
      cell: (a) => {
        if (!a.module) return <span className="text-fg-subtle">{t('audit.core')}</span>;
        const m = modules.find((x) => x.key === a.module);
        return m ? moduleName(m) : <span dir="ltr">{a.module}</span>;
      },
    },
    {
      id: 'entity',
      header: t('audit.col.entity'),
      hideBelow: 'md',
      cell: (a) => (
        <span className="flex flex-col">
          <span>{t(`common:entities.${a.entity_type}`, { defaultValue: a.entity_type })}</span>
          <span dir="ltr" className="text-start text-xs text-fg-subtle">
            {a.entity_id}
          </span>
        </span>
      ),
    },
    { id: 'summary', header: t('audit.col.summary'), hideBelow: 'lg', cell: (a) => <AuditSummary summary={a.summary} /> },
  ];

  return (
    <div>
      <PageHeader title={t('audit.title')} description={t('audit.description')} meta={<ChainBadge />} />

      <Card className="mb-5 p-4">
        <form
          className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6"
          onSubmit={(e) => {
            e.preventDefault();
            setApplied(draft);
          }}
        >
          <FormField label={t('audit.filter.actor')}>
            <Input dir="ltr" value={draft.actor} onChange={set('actor')} />
          </FormField>
          <FormField label={t('audit.filter.action')}>
            <Input dir="ltr" value={draft.action} onChange={set('action')} placeholder="user.updated" />
          </FormField>
          <FormField label={t('audit.filter.entity_type')}>
            <Input dir="ltr" value={draft.entity_type} onChange={set('entity_type')} />
          </FormField>
          <FormField label={t('audit.filter.module')}>
            <Select
              value={draft.module}
              onChange={set('module')}
              placeholder={t('audit.filter.any_module')}
              options={[{ value: 'core', label: t('audit.core') }, ...modules.map((m) => ({ value: m.key, label: moduleName(m) }))]}
            />
          </FormField>
          <FormField label={t('audit.filter.from')}>
            <Input type="date" value={draft.date_from} onChange={set('date_from')} max={draft.date_to || undefined} />
          </FormField>
          <FormField label={t('audit.filter.to')}>
            <Input type="date" value={draft.date_to} onChange={set('date_to')} min={draft.date_from || undefined} />
          </FormField>
          <div className="flex items-end gap-2 sm:col-span-2 lg:col-span-3 xl:col-span-6">
            <Button type="submit">{t('audit.filter.apply')}</Button>
            <Button
              variant="ghost"
              disabled={!active && !Object.values(draft).some(Boolean)}
              onClick={() => {
                setDraft(EMPTY);
                setApplied(EMPTY);
              }}
            >
              {t('audit.filter.clear')}
            </Button>
            <p className="ms-auto text-xs text-fg-muted max-sm:hidden">{t('audit.no_values_note')}</p>
          </div>
        </form>
      </Card>

      <DataTable
        caption={t('audit.title')}
        columns={columns}
        rows={audit.data?.items}
        getRowId={(a) => a.id}
        loading={audit.isPending}
        dense
        maxHeight="min(68vh, 780px)"
        empty={<EmptyState compact icon={<ScrollText />} title={active ? t('audit.no_match') : t('audit.empty')} />}
        pagination={
          audit.data
            ? {
                page,
                pageSize,
                total: audit.data.total,
                onPageChange: setPage,
                onPageSizeChange: (n) => {
                  setPageSize(n);
                  setPage(1);
                },
                pageSizeOptions: [25, 50, 100],
              }
            : undefined
        }
      />
    </div>
  );
}
