import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, GitCompareArrows, MailQuestion, MousePointerClick, ShieldCheck, ShieldEllipsis, ShieldOff, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Badge, Button, Card, CardBody, CardHeader, buttonClasses, cn } from '@/components/ui';
import { useRiskMeta, type ActivityFlow, type FlowFactor, type FlowMitigation, type FlowNodeData } from '../../api';
import { BasisTag, CitationChip, LevelBadge, MitigationStatusBadge } from '../common';
import { CatalogElementLink, DataMapLink } from '../CatalogElementLink';
import { requestablePaths, useFlowContext, type Highlight } from './context';
import { FactorChip } from './nodes';
import { factorWeight, nodeKicker, nodeTitle } from './nodeText';

type HighlightFn = (h: Highlight | null) => void;

function highlightOf(nodes: string[], edges: string[] = []): Highlight {
  return { nodes: new Set(nodes), edges: new Set(edges) };
}

function Row({ children, onEnter, onLeave, onClick }: { children: ReactNode; onEnter: () => void; onLeave: () => void; onClick?: () => void }) {
  return (
    <li
      className={cn('rounded-md px-2 py-1.5 hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-focus', onClick && 'cursor-pointer')}
      tabIndex={onClick ? 0 : undefined}
      onMouseEnter={onEnter}
      onMouseLeave={onLeave}
      onFocus={onEnter}
      onBlur={onLeave}
      onClick={onClick}
      onKeyDown={(e) => {
        if (onClick && e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          onClick();
        }
      }}
    >
      {children}
    </li>
  );
}

function mitigationState(m: FlowMitigation): 'applied' | 'planned' | 'not_relevant' {
  return m.applied ? 'applied' : m.ignored_reason === 'not_relevant' ? 'not_relevant' : 'planned';
}

function FactorLine({ factor }: { factor: FlowFactor }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  return (
    <div className="flex items-start gap-2">
      <FactorChip id={factor.id} assumed={factor.assumed} />
      <div className="min-w-0 flex-1">
        <p className="text-xs text-fg">{f.l10n(factor.explanation)}</p>
        <p className="mt-0.5 flex flex-wrap items-center gap-2 text-2xs text-fg-muted">
          <span className="num">{factorWeight(factor, t)}</span>
          <CitationChip citation={factor.citation} />
          {factor.assumed && <span className="text-warning-strong">{t('flow.assumed_short')}</span>}
        </p>
      </div>
    </div>
  );
}

function NodeDetails({ node }: { node: FlowNodeData }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const meta = useRiskMeta();
  const ctx = useFlowContext();
  const paths = requestablePaths(node, ctx.flow);
  const factors = [...node.factor_ids, ...node.assumed_factor_ids].map((id) => ctx.factors.get(id)).filter((x): x is FlowFactor => !!x);
  const mitigations = node.mitigation_ids.map((id) => ctx.mitigations.get(id)).filter((x): x is FlowMitigation => !!x);
  return (
    <div className="flex flex-col gap-3 text-sm">
      <div>
        <p className="text-2xs font-medium text-fg-subtle">{nodeKicker(node, t)}</p>
        <p className="font-semibold text-fg">{nodeTitle(node, t, f)}</p>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          {node.basis && node.state !== 'unknown' && <BasisTag basis={node.basis} />}
          {node.state === 'unknown' && (
            <Badge size="sm" tone="warning" variant="provisional">
              {t('flow.legend.unknown')}
            </Badge>
          )}
          {node.blocks_final && (
            <Badge size="sm" tone="danger" variant="outline">
              {t('flow.blocks_final')}
            </Badge>
          )}
        </div>
        {node.state === 'unknown' && <p className="mt-1.5 text-xs text-fg-muted">{t('flow.unknown_detail')}</p>}
        {node.state === 'suggested' && <p className="mt-1.5 text-xs text-fg-muted">{t('flow.suggested_note')}</p>}
      </div>
      {node.fact_paths.length > 0 && (
        <p className="text-xs text-fg-muted">
          {t('flow.facts_behind', { facts: f.list(node.fact_paths.map((p) => f.l10n(meta.data?.fact_labels[p]) || p)) })}
        </p>
      )}
      {node.elements.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium text-fg-muted">{t('flow.elements_title', { count: node.elements.length })}</p>
          <ul className="flex flex-col gap-1.5">
            {node.elements.map((e) => (
              <li key={e.id} className="flex flex-wrap items-center gap-1.5 text-xs">
                <CatalogElementLink links={ctx.catalog} elementId={e.catalog_element_id} className="min-w-0 max-w-full">
                  <span dir={e.table ? 'ltr' : undefined} className={e.table ? 'font-mono text-2xs' : undefined}>
                    {e.table && e.column ? `${e.table}.${e.column}` : e.label}
                  </span>
                </CatalogElementLink>
                <DataMapLink links={ctx.catalog} elementId={e.catalog_element_id} />
                <span className="text-fg-subtle">{f.l10n(e.type_label) || e.type_key}</span>
                <Badge size="sm" tone={e.pdpl_category === 'sensitive' ? 'sev3' : e.pdpl_category === 'personal' ? 'sev1' : 'neutral'}>
                  {t(`flow.pdpl.${e.pdpl_category}`)}
                </Badge>
                <BasisTag basis={e.basis} />
              </li>
            ))}
          </ul>
          {!ctx.catalog.enabled && node.elements.some((e) => e.catalog_element_id) && <p className="mt-1 text-2xs text-fg-subtle">{ctx.catalog.reason}</p>}
        </div>
      )}
      {factors.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium text-fg-muted">{t('flow.factors_here')}</p>
          <div className="flex flex-col gap-2">
            {factors.map((factor) => (
              <FactorLine key={factor.id} factor={factor} />
            ))}
          </div>
        </div>
      )}
      {mitigations.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium text-fg-muted">{t('flow.mitigations_here')}</p>
          <ul className="flex flex-col gap-1.5">
            {mitigations.map((m) => (
              <li key={m.id} className="text-xs">
                <p className="text-fg">{f.l10n(m.title)}</p>
                <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-fg-muted">
                  <MitigationStatusBadge status={m.status} />
                  <span>{t(`flow.mitigation.${mitigationState(m)}`)}</span>
                  <span>· {m.owner}</span>
                  {m.due_date && <span className={m.overdue ? 'text-danger-strong' : undefined}>· {f.date(m.due_date)}</span>}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}
      {ctx.canRequest && paths.length > 0 && !node.open_request_id && (
        <Button size="sm" variant="secondary" icon={<MailQuestion aria-hidden />} loading={ctx.requesting} onClick={() => ctx.requestEvidence(paths)} className="self-start">
          {t('evidence.request')}
        </Button>
      )}
    </div>
  );
}

/** Details of the hovered or selected node, floating over the canvas (page direction inside). */
export function DetailsOverlay({ flow, detailId, pinned, onSelect }: { flow: ActivityFlow; detailId: string | null; pinned: boolean; onSelect: (id: string | null) => void }) {
  const { t, i18n } = useTranslation('risk');
  const detail = detailId ? flow.nodes.find((n) => n.id === detailId) : undefined;
  // The canvas is left to right in both languages and starts with the data subjects on the
  // left: the details float on the right, over the end of the flow.
  const side = { right: 12 };
  if (!detail) {
    return (
      <p dir={i18n.dir()} style={{ ...side, top: 12 }} className="pointer-events-none absolute z-10 flex max-w-72 items-start gap-2 rounded-md border border-line bg-surface/90 px-3 py-2 text-xs text-fg-muted shadow-xs" data-export-ignore="true">
        <MousePointerClick aria-hidden className="mt-0.5 size-3.5 shrink-0" />
        {t('flow.details_hint')}
      </p>
    );
  }
  return (
    <section
      dir={i18n.dir()}
      style={{ ...side, top: 12 }}
      aria-label={pinned ? t('flow.details_pinned') : t('flow.details')}
      aria-live="polite"
      className="absolute z-10 flex max-h-[calc(100%-1.5rem)] w-80 max-w-[calc(100%-1.5rem)] flex-col overflow-auto rounded-lg border border-line-strong bg-surface p-3 shadow-pop"
      data-export-ignore="true"
    >
      <div className="mb-2 flex items-center gap-2">
        <p className="text-xs font-semibold text-fg-muted">{pinned ? t('flow.details_pinned') : t('flow.details')}</p>
        {pinned && (
          <Button size="sm" variant="link" className="ms-auto" onClick={() => onSelect(null)}>
            {t('flow.clear_selection')}
          </Button>
        )}
      </div>
      <NodeDetails node={detail} />
    </section>
  );
}

export function FlowPanel({ flow, onHighlight, onSelect }: { flow: ActivityFlow; onHighlight: HighlightFn; onSelect: (id: string | null) => void }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const ctx = useFlowContext();
  const known = flow.factors.filter((x) => !x.assumed && x.kind !== 'dpia_trigger');
  const assumed = flow.factors.filter((x) => x.assumed && x.kind !== 'dpia_trigger');
  const unrequested = flow.missing.filter((m) => !m.open_request_id).map((m) => m.path);
  const applied = flow.mitigations.filter((m) => m.applied);
  const notYet = flow.mitigations.filter((m) => !m.applied);
  const leave = () => onHighlight(null);

  return (
    <aside className="min-w-0 gap-4 lg:columns-2 2xl:columns-3 [&>*]:mb-4 [&>*]:break-inside-avoid" aria-label={t('flow.panel_label')}>
      <Card>
        <CardBody className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-fg-muted">{t('flow.levels')}</span>
            <LevelBadge level={flow.inherent_level} size="sm" />
            <ArrowRight aria-hidden className="flip-rtl size-3.5 text-fg-subtle" />
            <LevelBadge level={flow.residual_level} size="sm" />
            {flow.projected_residual_level && flow.projected_residual_level !== flow.residual_level && (
              <>
                <ArrowRight aria-hidden className="flip-rtl size-3.5 text-fg-subtle" />
                <span className="inline-flex items-center gap-1 text-2xs text-fg-muted">
                  {t('assessment.projected')} <LevelBadge level={flow.projected_residual_level} size="sm" />
                </span>
              </>
            )}
          </div>
          <p className="text-xs text-fg-muted">
            {flow.dpia_required ? t('flow.dpia_required', { triggers: flow.dpia_triggers.join(', ') }) : t('flow.dpia_not_required')}
          </p>
          <Link to={`/m/risk/assessments/${flow.assessment_id}?tab=steps`} className={buttonClasses({ variant: 'secondary', size: 'sm', className: 'self-start' })}>
            <GitCompareArrows aria-hidden className="size-4" />
            {t('flow.open_steps')}
          </Link>
        </CardBody>
      </Card>


      {flow.missing.length > 0 && (
        <Card>
          <CardHeader
            icon={<TriangleAlert />}
            title={t('flow.missing_title', { count: flow.missing.length })}
            description={t('flow.missing_description')}
            actions={
              ctx.canRequest && unrequested.length > 1 ? (
                <Button size="sm" variant="secondary" loading={ctx.requesting} onClick={() => ctx.requestEvidence(unrequested)}>
                  {t('evidence.request_all')}
                </Button>
              ) : undefined
            }
          />
          <CardBody>
            <ul className="-mx-2 flex flex-col">
              {flow.missing.map((m) => (
                <Row
                  key={m.path}
                  onEnter={() => m.node_id && onHighlight(highlightOf([m.node_id]))}
                  onLeave={leave}
                  onClick={m.node_id ? () => onSelect(m.node_id) : undefined}
                >
                  <div className="flex items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-medium text-fg">{f.l10n(m.label)}</p>
                      <p className="mt-0.5 text-2xs text-fg-muted">
                        {m.state === 'unconfirmed' ? t('flow.unconfirmed') : m.assumed_factor_ids.length ? t('flow.counted_as', { factors: m.assumed_factor_ids.join(', ') }) : t('flow.blocks_final')}
                      </p>
                    </div>
                    {m.open_request_id ? (
                      <Badge size="sm" tone="info">
                        {t('evidence.requested')}
                      </Badge>
                    ) : (
                      ctx.canRequest &&
                      m.state === 'missing' && (
                        <Button
                          size="sm"
                          variant="ghost"
                          icon={<MailQuestion aria-hidden />}
                          loading={ctx.requesting}
                          onClick={(e) => {
                            e.stopPropagation();
                            ctx.requestEvidence([m.path]);
                          }}
                        >
                          {t('flow.request_short')}
                        </Button>
                      )
                    )}
                  </div>
                </Row>
              ))}
            </ul>
          </CardBody>
        </Card>
      )}

      <Card>
        <CardHeader title={t('flow.factors_title')} description={t('flow.factors_description')} />
        <CardBody>
          {known.length + assumed.length === 0 ? (
            <p className="text-sm text-fg-muted">{t('flow.no_factors')}</p>
          ) : (
            <ul className="-mx-2 flex flex-col">
              {[...known, ...assumed].map((factor) => (
                <Row
                  key={factor.id}
                  onEnter={() => onHighlight(highlightOf(factor.node_ids, factor.edge_ids))}
                  onLeave={leave}
                  onClick={factor.node_ids[0] ? () => onSelect(factor.node_ids[0] ?? null) : undefined}
                >
                  <FactorLine factor={factor} />
                </Row>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title={t('flow.safeguards_title')} description={t('flow.safeguards_description')} />
        <CardBody>
          {flow.mitigations.length === 0 ? (
            <p className="text-sm text-fg-muted">{t('flow.no_safeguards')}</p>
          ) : (
            <ul className="-mx-2 flex flex-col">
              {[...applied, ...notYet].map((m) => {
                const state = mitigationState(m);
                const Icon = state === 'applied' ? ShieldCheck : state === 'planned' ? ShieldEllipsis : ShieldOff;
                return (
                  <Row key={m.id} onEnter={() => onHighlight(highlightOf(m.node_ids))} onLeave={leave} onClick={m.node_ids[0] ? () => onSelect(m.node_ids[0] ?? null) : undefined}>
                    <div className="flex items-start gap-2">
                      <Icon aria-hidden className={cn('mt-0.5 size-4 shrink-0', state === 'applied' ? 'text-success' : 'text-fg-subtle')} />
                      <div className="min-w-0 flex-1">
                        <p className="text-xs font-medium text-fg">{f.l10n(m.title)}</p>
                        <p className="mt-0.5 text-2xs text-fg-muted">
                          {t(`flow.mitigation.${state}`)} · {m.owner}
                          {m.factor_ids.length > 0 && ` · ${t('flow.addresses', { factors: m.factor_ids.join(', ') })}`}
                        </p>
                      </div>
                    </div>
                  </Row>
                );
              })}
            </ul>
          )}
        </CardBody>
      </Card>
    </aside>
  );
}
