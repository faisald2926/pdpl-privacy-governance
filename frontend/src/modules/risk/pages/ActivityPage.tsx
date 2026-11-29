import { Suspense, lazy, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { BadgeCheck, ClipboardList, Database, FileText, Gauge, Inbox, ListChecks, MailQuestion, MessageSquareText, Pencil, Plus, RefreshCcw, Trash2, Workflow } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { NotesPanel, noteRef, useNoteCount } from '@/components/notes';
import {
  Badge,
  Banner,
  Button,
  Card,
  CardBody,
  CardHeader,
  ConfirmDialog,
  DataTable,
  EmptyState,
  IconButton,
  KeyValueList,
  NdmoBadge,
  PageHeader,
  PdplBadge,
  Skeleton,
  TabPanel,
  Tabs,
  Tooltip,
  buttonClasses,
  toast,
  type Column,
} from '@/components/ui';
import {
  useActivity,
  useAddElements,
  useConfirmFacts,
  useRemoveElement,
  useRequestEvidence,
  useRiskMeta,
  useSyncElements,
  useUpdateEvidenceRequest,
  type ElementOut,
  type FactView,
} from '../api';
import { BasisTag, CitationChip, FactValue, LevelBadge, PriorityBadge, WorkflowBadge } from '../components/common';
import { CatalogPicker, ManualElementDialog } from '../components/ElementPickers';

// The data-flow map brings its own graph libraries: loaded only when the tab opens.
const FlowMap = lazy(() => import('../components/flow/FlowMap'));
const TABS = ['details', 'flow', 'notes'] as const;
type ActivityTab = (typeof TABS)[number];

export default function ActivityPage() {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { id = '' } = useParams();
  const { can } = useAuth();
  const activity = useActivity(id);
  const meta = useRiskMeta();
  const addElements = useAddElements(id);
  const removeElement = useRemoveElement(id);
  const sync = useSyncElements(id);
  const confirm = useConfirmFacts(id);
  const request = useRequestEvidence(id);
  const updateRequest = useUpdateEvidenceRequest();
  const [pickerOpen, setPickerOpen] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);
  const [removing, setRemoving] = useState<ElementOut | null>(null);
  const [params, setParams] = useSearchParams();
  const tab: ActivityTab = TABS.find((x) => x === params.get('tab')) ?? 'details';
  const focus = params.get('focus');
  const notes = useNoteCount(id ? noteRef('risk', 'activity', id) : '');
  const setTab = (value: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value === 'details') next.delete('tab');
        else next.set('tab', value);
        next.delete('focus');
        return next;
      },
      { replace: true },
    );
  // A click on a link inside the flow map (a catalog or data-map link) navigates first and selects
  // the node second: the focus must never be written onto the page the link opened.
  const setFocus = (node: string | null) => {
    if (!window.location.pathname.endsWith(`/m/risk/activities/${id}`)) return;
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (node) next.set('focus', node);
        else next.delete('focus');
        return next;
      },
      { replace: true },
    );
  };
  const canEdit = can('risk.edit');
  const canConfirm = can('risk.approve') || canEdit;
  const isOfficer = can('risk.approve');

  const a = activity.data;
  if (activity.isLoading || !a) return <Skeleton className="h-96 w-full" />;
  const s = a.assessment;
  const missing = a.facts.filter((x) => x.missing).map((x) => x.path);
  const openRequests = new Set(a.evidence_requests.filter((r) => r.status === 'open').map((r) => r.fact_path));
  const unrequested = missing.filter((p) => !openRequests.has(p));
  const toConfirm = a.facts.filter((x) => x.answered && !x.missing && x.basis !== null && x.basis !== 'specialist_confirmed').map((x) => x.path);

  const factColumns: Column<FactView>[] = [
    {
      id: 'fact',
      header: t('facts.col.fact'),
      cell: (x) => (
        <div>
          <p className="font-medium text-fg">
            {f.l10n(x.label)}
            {x.required && <span className="ms-1 text-xs text-fg-subtle">{t('facts.required_mark')}</span>}
          </p>
          {x.citation && <CitationChip citation={x.citation} />}
        </div>
      ),
    },
    {
      id: 'value',
      header: t('facts.col.value'),
      cell: (x) => (
        <div className="text-sm">
          {x.path === 'data_categories' ? (
            x.answered ? (
              t('facts.elements', { count: Number(x.value), formatted: f.number(Number(x.value)) })
            ) : (
              <span className="text-warning-strong">{t('facts.unknown')}</span>
            )
          ) : (
            <FactValue path={x.path} value={x.value} />
          )}
          {x.assumed_factors.length > 0 && (
            <p className="mt-1 text-xs text-warning-strong">{t('facts.assumed_note', { factors: x.assumed_factors.join(', ') })}</p>
          )}
        </div>
      ),
    },
    {
      id: 'basis',
      header: t('facts.col.basis'),
      cell: (x) => (
        <div className="flex flex-col items-start gap-1">
          <BasisTag basis={x.basis} />
          {x.model && <span className="text-2xs text-fg-subtle">{t('ai.by_model', { model: x.model })}</span>}
          {x.by && x.at && <span className="text-2xs text-fg-subtle">{t('facts.by', { who: x.by, when: f.date(x.at) })}</span>}
        </div>
      ),
    },
    {
      id: 'action',
      header: <span className="sr-only">{t('common.actions')}</span>,
      align: 'end',
      cell: (x) => {
        if (x.missing && !openRequests.has(x.path) && canConfirm) {
          return (
            <Button size="sm" variant="ghost" icon={<MailQuestion aria-hidden />} loading={request.isPending} onClick={() => request.mutate({ paths: [x.path] }, { onSuccess: () => toast.success(t('evidence.sent')) })}>
              {t('evidence.request')}
            </Button>
          );
        }
        if (x.missing && openRequests.has(x.path)) return <Badge tone="info">{t('evidence.requested')}</Badge>;
        // Per row only for AI suggestions; the officer confirms everything at once from the card header.
        if (x.answered && x.basis === 'ai_suggested' && canConfirm) {
          return (
            <Button size="sm" variant="ghost" icon={<BadgeCheck aria-hidden />} loading={confirm.isPending} onClick={() => confirm.mutate([x.path], { onSuccess: () => toast.success(t('facts.confirmed')) })}>
              {isOfficer ? t('facts.confirm_specialist') : t('facts.confirm')}
            </Button>
          );
        }
        return null;
      },
    },
  ];

  const elementColumns: Column<ElementOut>[] = [
    {
      id: 'element',
      header: t('elements.col.element'),
      cell: (e) => (
        <div className="min-w-0">
          <p className={e.catalog_element_id ? 'truncate font-mono text-sm' : 'truncate text-sm'} dir={e.catalog_element_id ? 'ltr' : undefined}>
            {e.label}
          </p>
          <p className="text-xs text-fg-muted">{f.l10n(e.type_label) || e.type_key}</p>
        </div>
      ),
    },
    {
      id: 'class',
      header: t('elements.col.classification'),
      cell: (e) => (
        <span className="flex flex-wrap items-center gap-1">
          <PdplBadge value={e.pdpl_category} size="sm" />
          {e.ndmo_level && <NdmoBadge value={e.ndmo_level} size="sm" />}
          {e.flags.map((flag) => (
            <Badge key={flag} size="sm" tone="sev2" variant="outline">
              {f.l10n(meta.data?.flags[flag]) || flag}
            </Badge>
          ))}
        </span>
      ),
    },
    {
      id: 'basis',
      header: t('elements.col.basis'),
      cell: (e) => (
        <div className="flex flex-col items-start gap-1">
          <BasisTag basis={e.basis} />
          {e.catalog_element_id && <span className="text-2xs text-fg-subtle">{t('elements.via_catalog')}</span>}
        </div>
      ),
    },
    {
      id: 'actions',
      header: <span className="sr-only">{t('common.actions')}</span>,
      align: 'end',
      cell: (e) => (canEdit ? <IconButton label={t('common.remove')} size="sm" variant="ghost" icon={<Trash2 />} onClick={() => setRemoving(e)} /> : null),
    },
  ];

  return (
    <div>
      <PageHeader
        icon={<ClipboardList />}
        title={f.l10n(a.name)}
        description={f.l10n(a.purpose) || undefined}
        meta={
          <span className="flex items-center gap-2">
            <WorkflowBadge status={s.status} stale={s.stale} />
            <LevelBadge level={s.residual_level} />
          </span>
        }
        actions={
          <>
            {canEdit && (
              <Link to={`/m/risk/activities/${a.id}/edit`} className={buttonClasses({ variant: 'secondary' })}>
                <Pencil aria-hidden className="size-4" />
                {t('activity.edit')}
              </Link>
            )}
            <Link to={`/m/risk/assessments/${s.id}/report`} className={buttonClasses({ variant: 'secondary' })}>
              <FileText aria-hidden className="size-4" />
              {t('activity.report')}
            </Link>
            <Link to={`/m/risk/assessments/${s.id}`} className={buttonClasses({ variant: 'primary' })}>
              <Gauge aria-hidden className="size-4" />
              {t('activity.open_assessment')}
            </Link>
          </>
        }
      />

      {s.needs_re_review && (
        <Banner tone="warning" title={s.stale ? t('activity.stale_title') : t('activity.re_review_title')} className="mb-6">
          {t('activity.re_review_body')}
        </Banner>
      )}
      {missing.length > 0 && (
        <Banner
          tone="warning"
          title={t('activity.missing_title', { count: missing.length, formatted: f.number(missing.length) })}
          className="mb-6"
          action={
            canConfirm && unrequested.length > 0 ? (
              <Button size="sm" variant="secondary" icon={<MailQuestion aria-hidden />} loading={request.isPending} onClick={() => request.mutate({ paths: unrequested }, { onSuccess: () => toast.success(t('evidence.sent')) })}>
                {t('evidence.request_all')}
              </Button>
            ) : undefined
          }
        >
          {t('activity.missing_body')}
        </Banner>
      )}

      <Tabs
        value={tab}
        onValueChange={setTab}
        label={t('activity.tabs_label')}
        items={[
          { value: 'details', label: t('activity.tabs.details'), icon: <ListChecks aria-hidden /> },
          { value: 'flow', label: t('activity.tabs.flow'), icon: <Workflow aria-hidden /> },
          { value: 'notes', label: t('activity.tabs.notes'), icon: <MessageSquareText aria-hidden />, count: notes.data?.total || undefined },
        ]}
      >
        <TabPanel value="notes">
          <NotesPanel objectRef={noteRef('risk', 'activity', a.id)} />
        </TabPanel>
        <TabPanel value="flow">
          {tab === 'flow' && (
            <Suspense fallback={<Skeleton className="h-[38rem] w-full" />}>
              <FlowMap activityId={a.id} focus={focus} onFocus={setFocus} />
            </Suspense>
          )}
        </TabPanel>
        <TabPanel value="details">
      <div className="grid gap-6 xl:grid-cols-3">
        <div className="flex flex-col gap-6 xl:col-span-2">
          <Card>
            <CardHeader
              title={t('facts.title')}
              description={t('facts.description')}
              actions={
                isOfficer && toConfirm.length > 0 ? (
                  <Button size="sm" variant="secondary" icon={<BadgeCheck aria-hidden />} loading={confirm.isPending} onClick={() => confirm.mutate(toConfirm, { onSuccess: () => toast.success(t('facts.confirmed')) })}>
                    {t('facts.confirm_all', { count: toConfirm.length, formatted: f.number(toConfirm.length) })}
                  </Button>
                ) : undefined
              }
            />
            <DataTable caption={t('facts.title')} columns={factColumns} rows={a.facts} getRowId={(x) => x.path} dense rowClassName={(x) => (x.missing ? 'bg-warning-soft/40' : undefined)} />
          </Card>

          <Card>
            <CardHeader
              icon={<Database />}
              title={t('elements.title')}
              description={a.catalog_available ? t('elements.description') : t('elements.description_degraded')}
              actions={
                canEdit ? (
                  <div className="flex flex-wrap gap-2">
                    {a.catalog_available && a.element_list.some((e) => e.catalog_element_id) && (
                      <Button size="sm" variant="ghost" icon={<RefreshCcw aria-hidden />} loading={sync.isPending} onClick={() => sync.mutate(undefined, { onSuccess: () => toast.success(t('elements.synced')) })}>
                        {t('elements.sync')}
                      </Button>
                    )}
                    <Tooltip content={t('elements.catalog_unavailable')} disabled={a.catalog_available}>
                      <span>
                        <Button size="sm" variant="secondary" icon={<Database aria-hidden />} disabled={!a.catalog_available} onClick={() => setPickerOpen(true)}>
                          {t('elements.pick')}
                        </Button>
                      </span>
                    </Tooltip>
                    <Button size="sm" variant="secondary" icon={<Plus aria-hidden />} onClick={() => setManualOpen(true)}>
                      {t('elements.add_manual')}
                    </Button>
                  </div>
                ) : undefined
              }
            />
            <DataTable
              caption={t('elements.title')}
              columns={elementColumns}
              rows={a.element_list}
              getRowId={(e) => e.id}
              dense
              empty={<EmptyState compact icon={<Database />} title={t('elements.empty.title')} description={t('elements.empty.body')} />}
            />
          </Card>
        </div>

        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader title={t('activity.assessment_card')} />
            <CardBody>
              <KeyValueList
                items={[
                  { key: 'status', label: t('activity.status'), value: <WorkflowBadge status={s.status} stale={s.stale} /> },
                  { key: 'inherent', label: t('activity.inherent'), value: <LevelBadge level={s.inherent_level} /> },
                  { key: 'residual', label: t('activity.residual'), value: <LevelBadge level={s.residual_level} /> },
                  { key: 'dpia', label: t('activity.dpia'), value: s.dpia_required ? <Badge tone="warning">{t('activities.dpia_required')}</Badge> : t('activities.dpia_not_required') },
                  { key: 'priority', label: t('activity.priority'), value: <PriorityBadge priority={s.review_priority} /> },
                  { key: 'version', label: t('activity.version'), value: <span className="num">{s.version}</span> },
                ]}
              />
            </CardBody>
          </Card>

          <Card>
            <CardHeader icon={<Inbox />} title={t('evidence.title')} description={t('evidence.description', { owner: a.owner })} />
            <CardBody>
              {a.evidence_requests.length === 0 ? (
                <p className="text-sm text-fg-muted">{t('evidence.empty')}</p>
              ) : (
                <ul className="-mx-5 divide-y divide-line">
                  {a.evidence_requests.map((r) => (
                    <li key={r.id} className="flex items-start gap-3 px-5 py-2.5">
                      <div className="min-w-0 flex-1">
                        <p className="text-sm font-medium text-fg">{f.l10n(r.label)}</p>
                        <p className="text-xs text-fg-muted">{t('evidence.meta', { who: r.created_by ?? '', when: f.date(r.created_at), owner: r.requested_from })}</p>
                        {r.message && <p className="mt-1 text-xs text-fg-muted">{r.message}</p>}
                      </div>
                      <div className="flex shrink-0 flex-col items-end gap-1">
                        <Badge tone={r.status === 'open' ? 'info' : r.status === 'answered' ? 'success' : 'neutral'}>{t(`evidence.status.${r.status}`)}</Badge>
                        {r.status === 'open' && canConfirm && (
                          <Button size="sm" variant="link" onClick={() => updateRequest.mutate({ id: r.id, status: 'cancelled' })}>
                            {t('evidence.cancel')}
                          </Button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CardBody>
          </Card>

          <Card>
            <CardHeader title={t('activity.register_card')} />
            <CardBody>
              <KeyValueList
                layout="stacked"
                items={[
                  { key: 'owner', label: t('form.owner'), value: a.owner },
                  { key: 'dept', label: t('form.department'), value: a.department || t('common.none') },
                  { key: 'systems', label: t('form.systems'), value: a.systems.length ? f.list(a.systems) : t('common.none') },
                  { key: 'internal', label: t('form.internal'), value: a.internal_recipients.length ? f.list(a.internal_recipients) : t('common.none') },
                  {
                    key: 'measures',
                    label: t('form.measures'),
                    value: a.security_measures.length ? (
                      <ul className="list-inside list-disc">
                        {a.security_measures.map((m) => (
                          <li key={m}>{m}</li>
                        ))}
                      </ul>
                    ) : (
                      t('common.none')
                    ),
                  },
                  { key: 'description', label: t('activity.description_label'), value: f.l10n(a.description) || t('common.none') },
                  { key: 'key', label: t('activity.key'), value: <span dir="ltr" className="font-mono text-xs">{a.key}</span> },
                  { key: 'created', label: t('activity.created'), value: t('facts.by', { who: a.created_by ?? '', when: f.date(a.created_at) }) },
                ]}
              />
            </CardBody>
          </Card>
        </div>
      </div>

        </TabPanel>
      </Tabs>

      <CatalogPicker
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        pending={addElements.isPending}
        exclude={a.element_list.map((e) => e.catalog_element_id).filter((x): x is string => !!x)}
        onAdd={(ids) =>
          addElements.mutate(
            { catalog_element_ids: ids },
            {
              onSuccess: () => {
                setPickerOpen(false);
                toast.success(t('elements.added'));
              },
            },
          )
        }
      />
      <ManualElementDialog
        open={manualOpen}
        onOpenChange={setManualOpen}
        pending={addElements.isPending}
        onAdd={(item) =>
          addElements.mutate(
            { manual: [item] },
            {
              onSuccess: () => {
                setManualOpen(false);
                toast.success(t('elements.added'));
              },
            },
          )
        }
      />
      <ConfirmDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={t('elements.remove_title')}
        description={t('elements.remove_body', { label: removing?.label ?? '' })}
        confirmLabel={t('common.remove')}
        tone="danger"
        onConfirm={() =>
          removing &&
          removeElement.mutate(removing.id, {
            onSuccess: () => setRemoving(null),
          })
        }
      />
    </div>
  );
}
