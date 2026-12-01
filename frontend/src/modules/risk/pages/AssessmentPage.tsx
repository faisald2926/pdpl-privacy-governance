import { useEffect, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  ClipboardList,
  FileText,
  Gauge,
  MailQuestion,
  Plus,
  Sparkles,
  TriangleAlert,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { NotesPanel, noteRef, useNoteCount } from '@/components/notes';
import {
  Badge,
  Banner,
  Button,
  Card,
  CardBody,
  CardHeader,
  DataTable,
  PageHeader,
  ProgressBar,
  Skeleton,
  TabPanel,
  Tabs,
  Timeline,
  buttonClasses,
  toast,
  type Column,
  type TimelineItem,
} from '@/components/ui';
import { useAssessment, useExplanation, useRequestEvidence, type AssessmentDetail, type Version } from '../api';
import { ApprovalPanel, FactorRow, RiskCard } from '../components/AssessmentParts';
import { BeforeAfterView } from '../components/BeforeAfterView';
import { BasisTag, CitationChip, FactValue, LevelBadge, PriorityBadge, SectionTitle, WorkflowBadge } from '../components/common';
import { MitigationDialog, MitigationsTable, type MitigationDraft } from '../components/Mitigations';
import { isolate } from '../labels';

const TABS = ['risks', 'mitigations', 'steps', 'completeness', 'screening', 'facts', 'history', 'notes'] as const;

function SummaryStrip({ detail }: { detail: AssessmentDetail }) {
  const { t } = useTranslation('risk');
  const r = detail.result;
  const projected = r.projected_residual_level && r.projected_residual_level !== r.residual_level;
  return (
    <Card className="mb-6">
      <div className="grid divide-y divide-line sm:grid-cols-2 sm:divide-y-0 xl:grid-cols-3 2xl:grid-cols-5 2xl:divide-x 2xl:rtl:divide-x-reverse">
        <div className="p-4">
          <p className="text-xs text-fg-muted">{t('assessment.inherent')}</p>
          <div className="mt-1 flex items-center gap-2">
            <LevelBadge level={r.inherent_level} />
            <span className="num text-xs text-fg-muted">{t('score.formula', { severity: r.severity, likelihood: r.likelihood })}</span>
          </div>
        </div>
        <div className="p-4">
          <p className="text-xs text-fg-muted">{t('assessment.residual')}</p>
          <div className="mt-1 flex items-center gap-2">
            <LevelBadge level={r.residual_level} />
            <span className="num text-xs text-fg-muted">{t('score.formula', { severity: r.severity_after, likelihood: r.likelihood_after })}</span>
          </div>
          {projected && (
            <p className="mt-1 flex items-center gap-1 text-xs text-fg-muted">
              {t('assessment.projected')} <ArrowRight aria-hidden className="flip-rtl size-3" /> <LevelBadge level={r.projected_residual_level} size="sm" />
            </p>
          )}
        </div>
        <div className="p-4">
          <p className="text-xs text-fg-muted">{t('assessment.dpia')}</p>
          <div className="mt-1">
            {r.dpia_required ? (
              <Badge tone="warning" icon={<TriangleAlert aria-hidden />}>
                {t('assessment.dpia_required')}
              </Badge>
            ) : (
              <Badge tone="success">{t('assessment.dpia_not_required')}</Badge>
            )}
          </div>
        </div>
        <div className="p-4">
          <p className="text-xs text-fg-muted">{t('assessment.priority')}</p>
          <div className="mt-1">
            <PriorityBadge priority={detail.summary.review_priority} from={detail.re_review_reasons.at(-1)?.from_priority} />
          </div>
        </div>
        <div className="p-4">
          <p className="text-xs text-fg-muted">{t('assessment.completeness')}</p>
          <ProgressBar
            className="mt-2"
            size="sm"
            tone={detail.completeness.can_finalise ? 'success' : 'warning'}
            value={detail.completeness.items.filter((i) => i.state === 'answered').length / Math.max(1, detail.completeness.items.length)}
            ariaLabel={t('assessment.completeness')}
          />
        </div>
      </div>
    </Card>
  );
}

export default function AssessmentPage() {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { id = '' } = useParams();
  const assessment = useAssessment(id);
  const explanation = useExplanation(id);
  const detail = assessment.data;
  const request = useRequestEvidence(detail?.activity.id ?? '');
  const [params, setParams] = useSearchParams();
  const tab = TABS.find((x) => x === params.get('tab')) ?? 'risks';
  const notes = useNoteCount(id ? noteRef('risk', 'assessment', id) : '');
  const setTab = (value: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value === 'risks') next.delete('tab');
        else next.set('tab', value);
        return next;
      },
      { replace: true },
    );
  const [draft, setDraft] = useState<MitigationDraft | null>(null);
  // `?tab=mitigations&add=<rule id | custom>` (from the action board) opens the add dialog once.
  const add = params.get('add');
  const canAdd = !!detail?.permissions.can_edit;
  useEffect(() => {
    if (!add || !canAdd) return;
    setDraft({ mode: 'create', ruleId: add });
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete('add');
        return next;
      },
      { replace: true },
    );
  }, [add, canAdd, setParams]);

  if (assessment.isLoading || !detail) return <Skeleton className="h-96 w-full" />;
  const s = detail.summary;
  const canEdit = detail.permissions.can_edit;
  const presentTriggers = detail.screening.triggers.filter((x) => x.present);
  const assumedFactors = detail.factors.filter((x) => x.assumed);

  const versionColumns: Column<Version>[] = [
    { id: 'v', header: t('history.col.version'), cell: (v) => <span className="num font-medium">v{v.version}</span> },
    { id: 'when', header: t('history.col.when'), cell: (v) => <span className="text-sm">{f.dateTime(v.created_at)}</span> },
    { id: 'trigger', header: t('history.col.trigger'), cell: (v) => <span className="text-sm">{t(`trigger.${v.trigger}`, { defaultValue: v.trigger })}</span> },
    {
      id: 'levels',
      header: t('history.col.levels'),
      cell: (v) => (
        <span className="flex items-center gap-1">
          <LevelBadge level={v.inherent_level} size="sm" />
          <ArrowRight aria-hidden className="flip-rtl size-3 text-fg-subtle" />
          <LevelBadge level={v.residual_level} size="sm" />
        </span>
      ),
    },
    { id: 'priority', header: t('history.col.priority'), cell: (v) => <PriorityBadge priority={v.priority} /> },
    { id: 'actor', header: t('history.col.actor'), hideBelow: 'md', cell: (v) => <span className="text-sm text-fg-muted">{v.actor}</span> },
    { id: 'hash', header: t('history.col.hash'), hideBelow: 'lg', cell: (v) => <code className="text-xs" dir="ltr">{v.input_hash.slice(0, 10)}</code> },
  ];

  const timeline: TimelineItem[] = detail.history.map((h) => ({
    id: h.id,
    title: t(`history.action.${h.action}`, { defaultValue: h.action, version: h.version }),
    description: h.comment ?? (h.action === 're_review_flagged' ? t(`reasons.${String(h.params.reason)}`, { defaultValue: String(h.params.reason ?? ''), element: isolate(String(h.params.element ?? '')) }) : undefined),
    meta: t('history.meta', { who: h.actor ?? '', when: f.dateTime(h.created_at), version: h.version }),
    tone: h.action === 'approved' ? 'success' : h.action === 'returned' || h.action === 'marked_stale' || h.action === 're_review_flagged' ? 'warning' : h.action === 'submitted' ? 'primary' : 'neutral',
  }));

  const missingPaths = detail.completeness.items.filter((i) => i.state === 'missing' && !i.open_request_id).map((i) => i.path);

  return (
    <div>
      <PageHeader
        icon={<Gauge />}
        title={t('assessment.title', { name: f.l10n(detail.activity.name) })}
        description={f.l10n(detail.activity.purpose) || undefined}
        meta={
          <span className="flex items-center gap-2">
            <WorkflowBadge status={s.status} stale={s.stale} />
            <Badge tone="neutral" variant="outline">
              <span className="num">v{s.version}</span>
            </Badge>
          </span>
        }
        actions={
          <>
            <Link to={`/m/risk/activities/${detail.activity.id}`} className={buttonClasses({ variant: 'secondary' })}>
              <ClipboardList aria-hidden className="size-4" />
              {t('assessment.activity')}
            </Link>
            <Link to={`/m/risk/assessments/${s.id}/report`} className={buttonClasses({ variant: 'secondary' })}>
              <FileText aria-hidden className="size-4" />
              {t('assessment.report')}
            </Link>
          </>
        }
      />

      {s.needs_re_review && (
        <Banner tone="warning" title={s.stale ? t('assessment.stale_title') : t('assessment.re_review_title')} className="mb-4">
          <ul className="flex flex-col gap-1">
            {detail.re_review_reasons.map((r) => (
              <li key={`${r.key}-${r.at}`} className="flex flex-wrap items-center gap-2">
                <span>{r.text ? f.l10n(r.text) : t(`reasons.${r.key}`, { defaultValue: r.key, element: isolate(String(r.params.element ?? '')) })}</span>
                {r.from_priority && r.priority && r.from_priority !== r.priority && (
                  <span className="text-xs">{t('assessment.priority_moved', { from: r.from_priority, to: r.priority })}</span>
                )}
                <span className="text-xs opacity-80">{f.dateTime(r.at)}</span>
              </li>
            ))}
          </ul>
        </Banner>
      )}
      {detail.completeness.blocked_explanation && (
        <Banner
          tone="danger"
          title={t('assessment.blocked_title')}
          className="mb-4"
          action={
            canEdit && missingPaths.length > 0 ? (
              <Button size="sm" variant="secondary" icon={<MailQuestion aria-hidden />} loading={request.isPending} onClick={() => request.mutate({ paths: missingPaths }, { onSuccess: () => toast.success(t('evidence.sent')) })}>
                {t('evidence.request_all')}
              </Button>
            ) : undefined
          }
        >
          {f.l10n(detail.completeness.blocked_explanation)} {t('assessment.blocked_body')}
        </Banner>
      )}

      <SummaryStrip detail={detail} />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0">
          <Tabs
            value={tab}
            onValueChange={setTab}
            label={t('assessment.tabs_label')}
            items={[
              { value: 'risks', label: t('assessment.tabs.risks'), count: detail.risks.length },
              { value: 'mitigations', label: t('assessment.tabs.mitigations'), count: detail.mitigations.length },
              { value: 'steps', label: t('assessment.tabs.compare'), count: detail.comparisons.length },
              { value: 'completeness', label: t('assessment.tabs.completeness'), count: detail.completeness.missing_count + detail.completeness.unconfirmed_count },
              { value: 'screening', label: t('assessment.tabs.screening'), count: presentTriggers.length },
              { value: 'facts', label: t('assessment.tabs.facts'), count: detail.assumptions.length },
              { value: 'history', label: t('assessment.tabs.history'), count: detail.versions.length },
              { value: 'notes', label: t('assessment.tabs.notes'), count: notes.data?.total ?? 0 },
            ]}
          >
            <TabPanel value="notes">
              <NotesPanel objectRef={noteRef('risk', 'assessment', id)} />
            </TabPanel>
            <TabPanel value="risks" className="flex flex-col gap-4">
              {explanation.data && (
                <Card tone="muted">
                  <CardBody className="flex flex-col gap-2">
                    <p className="flex items-center gap-2 font-medium text-fg">
                      {f.l10n(explanation.data.summary)}
                      <Badge size="sm" tone="ai" variant="provisional" icon={<Sparkles aria-hidden />}>
                        {explanation.data.model ? t('ai.by_model', { model: explanation.data.model }) : t(`explain.engine.${explanation.data.engine}`)}
                      </Badge>
                    </p>
                    {explanation.data.fallback_reason && (
                      <p className="text-xs text-fg-subtle">{t('ai.fallback', { reason: t(`ai.reasons.${explanation.data.fallback_reason}`, { defaultValue: explanation.data.fallback_reason }) })}</p>
                    )}
                    <ul className="list-inside list-disc text-sm text-fg-muted">
                      {explanation.data.points.map((p, i) => (
                        <li key={i}>{f.l10n(p)}</li>
                      ))}
                    </ul>
                  </CardBody>
                </Card>
              )}
              {detail.risks.map((risk) => (
                <RiskCard key={risk.key} risk={risk} detail={detail} onAddMitigation={canEdit ? (ruleId) => setDraft({ mode: 'create', ruleId }) : undefined} />
              ))}
              <Card>
                <CardHeader title={t('factors.title')} description={t('factors.description')} />
                <ul className="divide-y divide-line">
                  {detail.factors.filter((x) => x.present).map((x) => (
                    <FactorRow key={x.id} factor={x} />
                  ))}
                </ul>
                <details className="border-t border-line">
                  <summary className="cursor-pointer px-4 py-2.5 text-sm text-fg-muted">{t('factors.absent', { count: detail.factors.filter((x) => !x.present).length })}</summary>
                  <ul className="divide-y divide-line">
                    {detail.factors.filter((x) => !x.present).map((x) => (
                      <FactorRow key={x.id} factor={x} />
                    ))}
                  </ul>
                </details>
              </Card>
            </TabPanel>

            <TabPanel value="mitigations">
              <Card>
                <CardHeader
                  title={t('mitigations.title')}
                  description={t('mitigations.description')}
                  actions={
                    canEdit ? (
                      <Button size="sm" icon={<Plus aria-hidden />} onClick={() => setDraft({ mode: 'create' })}>
                        {t('mitigations.add')}
                      </Button>
                    ) : undefined
                  }
                />
                <MitigationsTable detail={detail} onAdd={() => setDraft({ mode: 'create' })} onEdit={(m) => setDraft({ mode: 'edit', mitigation: m })} />
              </Card>
            </TabPanel>

            <TabPanel value="steps">{tab === 'steps' && <BeforeAfterView detail={detail} />}</TabPanel>

            <TabPanel value="completeness">
              <Card>
                <CardHeader title={t('completeness.title')} description={t('completeness.description')} />
                <ul className="divide-y divide-line">
                  {detail.completeness.items.map((item) => (
                    <li key={item.path} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                      <Badge size="sm" tone={item.state === 'answered' ? 'success' : item.state === 'missing' ? 'danger' : 'warning'} variant={item.state === 'unconfirmed' ? 'provisional' : 'soft'}>
                        {t(`completeness.state.${item.state}`)}
                      </Badge>
                      <span className="min-w-0 flex-1 text-sm text-fg">{f.l10n(item.label)}</span>
                      <CitationChip citation={item.citation} />
                      {item.basis && <BasisTag basis={item.basis} />}
                      {item.open_request_id && <Badge tone="info">{t('evidence.requested')}</Badge>}
                    </li>
                  ))}
                </ul>
              </Card>
            </TabPanel>

            <TabPanel value="screening">
              <Card>
                <CardHeader
                  title={t('screening.title')}
                  description={t('screening.description', {
                    article: detail.screening.requirement_ref?.label ? f.l10n(detail.screening.requirement_ref.label) : detail.screening.requirement_citation,
                  })}
                  actions={
                    detail.screening.required ? (
                      <Badge tone="warning" icon={<TriangleAlert aria-hidden />}>
                        {t('assessment.dpia_required')}
                      </Badge>
                    ) : (
                      <Badge tone="success">{t('assessment.dpia_not_required')}</Badge>
                    )
                  }
                />
                <ul className="divide-y divide-line">
                  {detail.screening.triggers.map((trig) => (
                    <li key={trig.id} className={trig.present ? 'flex flex-wrap items-start gap-3 px-4 py-3' : 'flex flex-wrap items-start gap-3 px-4 py-3 opacity-60'}>
                      <span className="w-16 shrink-0 font-mono text-xs text-fg-muted" dir="ltr">
                        {trig.id}
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="text-sm text-fg">{f.l10n(trig.explanation)}</p>
                        <CitationChip citation={trig.citation} />
                      </div>
                      {trig.present ? (
                        <Badge size="sm" tone={trig.assumed ? 'warning' : 'danger'} variant={trig.assumed ? 'provisional' : 'soft'}>
                          {trig.assumed ? t('screening.assumed') : t('screening.applies')}
                        </Badge>
                      ) : (
                        <Badge size="sm" tone="neutral" variant="outline">
                          {t('screening.not_applicable')}
                        </Badge>
                      )}
                    </li>
                  ))}
                </ul>
              </Card>
            </TabPanel>

            <TabPanel value="facts">
              <div className="grid gap-4 lg:grid-cols-2">
                <Card>
                  <CardHeader title={t('facts.confirmed_title')} description={t('facts.confirmed_description')} />
                  <CardBody>
                    <ul className="flex flex-col gap-2.5">
                      {detail.confirmed_facts.map((x) => (
                        <li key={x.path} className="flex items-start gap-3">
                          <div className="min-w-0 flex-1">
                            <p className="text-xs text-fg-muted">{f.l10n(x.label)}</p>
                            <div className="text-sm text-fg">
                              {x.path === 'data_categories' ? t('facts.elements', { count: Number(x.value), formatted: f.number(Number(x.value)) }) : <FactValue path={x.path} value={x.value} />}
                            </div>
                          </div>
                          <BasisTag basis={x.basis} />
                        </li>
                      ))}
                    </ul>
                  </CardBody>
                </Card>
                <Card>
                  <CardHeader title={t('facts.assumptions_title')} description={t('facts.assumptions_description')} />
                  <CardBody>
                    {detail.assumptions.length === 0 ? (
                      <p className="text-sm text-fg-muted">{t('facts.no_assumptions')}</p>
                    ) : (
                      <ul className="flex flex-col gap-2.5">
                        {detail.assumptions.map((x) => (
                          <li key={x.factor_id} className="rounded-md border border-dashed border-warning-line p-2.5">
                            <p className="text-sm text-fg">{f.l10n(x.text)}</p>
                            <p className="mt-1 text-xs text-fg-muted">
                              <span dir="ltr">{x.factor_id}</span>
                              {x.unknown_facts.length > 0 && ` · ${t('facts.unknown_facts', { facts: x.unknown_facts.join(', ') })}`}
                            </p>
                          </li>
                        ))}
                      </ul>
                    )}
                    {assumedFactors.length > 0 && <p className="mt-3 text-xs text-fg-subtle">{t('facts.assumptions_rule')}</p>}
                  </CardBody>
                </Card>
              </div>
            </TabPanel>

            <TabPanel value="history" className="flex flex-col gap-4">
              <Card>
                <CardHeader title={t('history.versions')} description={t('history.versions_description')} />
                <DataTable caption={t('history.versions')} columns={versionColumns} rows={detail.versions} getRowId={(v) => String(v.version)} dense />
              </Card>
              <Card>
                <CardHeader title={t('history.trail')} />
                <CardBody>
                  <Timeline items={timeline} />
                </CardBody>
              </Card>
            </TabPanel>
          </Tabs>
        </div>

        <aside className="flex flex-col gap-6">
          <ApprovalPanel detail={detail} />
          <Card>
            <CardHeader title={t('assessment.explain_title')} />
            <CardBody className="flex flex-col gap-2 text-sm text-fg">
              <p>{f.l10n(detail.result.inherent_explanation)}</p>
              <p>{f.l10n(detail.result.residual_explanation)}</p>
              <SectionTitle>{t('assessment.rules')}</SectionTitle>
              <p className="-mt-2 text-xs text-fg-muted">
                {t('assessment.rules_meta', { version: detail.rules_version, approval: t(`rules_approval.${detail.rules_approval}`, { defaultValue: detail.rules_approval }) })}
              </p>
            </CardBody>
          </Card>
        </aside>
      </div>

      <MitigationDialog detail={detail} draft={draft} onClose={() => setDraft(null)} />
    </div>
  );
}
