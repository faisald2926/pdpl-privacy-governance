import type { CSSProperties } from 'react';
import {
  BaseEdge,
  EdgeLabelRenderer,
  Handle,
  Position,
  getBezierPath,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import {
  Archive,
  Briefcase,
  Building2,
  CircleHelp,
  Cog,
  Database,
  Globe2,
  HardDrive,
  Inbox,
  MinusCircle,
  Share2,
  ShieldCheck,
  ShieldEllipsis,
  ShieldOff,
  Sparkles,
  Target,
  Users,
  UsersRound,
  MailQuestion,
  type LucideIcon,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Badge, Button, Tooltip, cn } from '@/components/ui';
import { useRiskMeta, type FlowEdgeData, type FlowNodeData, type FlowStage } from '../../api';
import { CatalogElementLink, DataMapLink } from '../CatalogElementLink';
import { FactValue } from '../common';
import { requestablePaths, useFlowContext } from './context';
import { HOME_COUNTRY, factorWeight, nodeKicker, nodeTitle } from './nodeText';

export type CardNodeType = Node<{ node: FlowNodeData }, 'card'>;
export type StageNodeType = Node<{ stage: FlowStage; index: number; width: number }, 'stage'>;
export type FlowEdgeType = Edge<{ edge: FlowEdgeData; color: string }, 'flow'>;

const HANDLE: CSSProperties = { opacity: 0, width: 1, height: 1, minWidth: 0, minHeight: 0, border: 0 };
const MAX_ELEMENTS = 6;

function iconFor(n: FlowNodeData): LucideIcon {
  if (n.state === 'unknown') return CircleHelp;
  if (n.state === 'suggested') return Sparkles;
  switch (n.kind) {
    case 'subject':
      return Users;
    case 'volume':
      return UsersRound;
    case 'source':
      return Inbox;
    case 'data_group':
    case 'catalog_source':
      return Database;
    case 'system':
      return HardDrive;
    case 'purpose':
      return Target;
    case 'processing':
      return Cog;
    case 'recipient':
      return n.role === 'internal' ? Building2 : n.role === 'processor' ? Briefcase : Share2;
    case 'country':
      return Globe2;
    case 'retention':
      return Archive;
    default:
      return MinusCircle;
  }
}

/** A factor overlaid on a node: its rule id and weight; dashed when assumed (unknown). */
export function FactorChip({ id, assumed }: { id: string; assumed?: boolean }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { factors } = useFlowContext();
  const factor = factors.get(id);
  if (!factor) return null;
  const tone = factor.kind === 'likelihood' ? 'info' : factor.kind === 'dpia_trigger' ? 'neutral' : 'sev2';
  return (
    <Tooltip content={`${f.l10n(factor.explanation)} (${factorWeight(factor, t)})`}>
      <span className="nodrag nopan">
        <Badge size="sm" tone={assumed ? 'warning' : tone} variant={assumed ? 'provisional' : factor.kind === 'dpia_trigger' ? 'outline' : 'soft'}>
          <span dir="ltr">{id}</span>
        </Badge>
      </span>
    </Tooltip>
  );
}

/** A safeguard attached to a node: evidenced (it lowers risk) or planned (it does not yet). */
export function MitigationChip({ id }: { id: string }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { mitigations } = useFlowContext();
  const m = mitigations.get(id);
  if (!m) return null;
  const state = m.applied ? 'applied' : m.ignored_reason === 'not_relevant' ? 'not_relevant' : 'planned';
  const Icon = state === 'applied' ? ShieldCheck : state === 'planned' ? ShieldEllipsis : ShieldOff;
  return (
    <Tooltip content={`${f.l10n(m.title)} · ${t(`flow.mitigation.${state}`)} · ${m.owner}`}>
      <span className="nodrag nopan">
        <Badge
          size="sm"
          tone={state === 'applied' ? 'success' : 'neutral'}
          variant={state === 'applied' ? 'soft' : 'provisional'}
          icon={<Icon aria-hidden />}
          className="max-w-[11rem]"
        >
          {f.l10n(m.title)}
        </Badge>
      </span>
    </Tooltip>
  );
}

function ElementRows({ node }: { node: FlowNodeData }) {
  const { t } = useTranslation('risk');
  const { catalog } = useFlowContext();
  const shown = node.elements.slice(0, MAX_ELEMENTS);
  return (
    <ul className="mt-2 flex flex-col gap-1">
      {shown.map((e) => (
        <li key={e.id} className="flex min-w-0 items-center gap-1.5 text-xs">
          <span
            aria-hidden
            className={cn(
              'size-1.5 shrink-0 rounded-full',
              e.pdpl_category === 'sensitive' ? 'bg-sev3' : e.pdpl_category === 'personal' ? 'bg-sev1' : 'bg-neutral',
            )}
          />
          <CatalogElementLink links={catalog} elementId={e.catalog_element_id} className="min-w-0 text-xs">
            <span dir={e.table ? 'ltr' : undefined} className={e.table ? 'font-mono text-2xs' : undefined}>
              {e.table && e.column ? `${e.table}.${e.column}` : e.label}
            </span>
          </CatalogElementLink>
          <DataMapLink links={catalog} elementId={e.catalog_element_id} className="shrink-0" />
          {e.pdpl_category === 'sensitive' && <span className="sr-only">{t('flow.sensitive')}</span>}
        </li>
      ))}
      {node.elements.length > shown.length && (
        <li className="text-2xs text-fg-subtle">{t('flow.more_elements', { count: node.elements.length - shown.length })}</li>
      )}
    </ul>
  );
}

function ProcessingLines({ node }: { node: FlowNodeData }) {
  const { t } = useTranslation('risk');
  const a = node.attributes;
  const lines: string[] = [];
  if (a.profiling === true) lines.push(t('flow.processing.profiling'));
  if (a.automated_decisions === 'assistive' || a.automated_decisions === 'solely_automated') lines.push(t(`flow.processing.automated_${String(a.automated_decisions)}`));
  if (a.continuous_monitoring === true) lines.push(t('flow.processing.monitoring'));
  if (typeof a.access_scope === 'string') lines.push(t(`flow.processing.access_${a.access_scope}`));
  if (a.serious_harm_likely === true) lines.push(t('flow.processing.serious_harm'));
  if (lines.length === 0) return <p className="mt-1 text-xs text-fg-muted">{t('flow.processing.none')}</p>;
  return (
    <ul className="mt-1 flex list-inside list-disc flex-col gap-0.5 text-xs text-fg-muted">
      {lines.map((l) => (
        <li key={l}>{l}</li>
      ))}
    </ul>
  );
}

function UnknownBody({ node }: { node: FlowNodeData }) {
  const { t } = useTranslation('risk');
  const ctx = useFlowContext();
  const paths = requestablePaths(node, ctx.flow);
  return (
    <div className="mt-1.5 flex flex-col gap-1.5">
      {node.state === 'suggested' ? (
        <>
          {node.kind === 'unknown' && (
            <div className="text-xs text-fg">
              <FactValue path={node.fact_paths[0] ?? ''} value={node.value} />
            </div>
          )}
          <Badge size="sm" variant="provisional" tone="ai" icon={<Sparkles aria-hidden />}>
            {node.model ? t('ai.by_model', { model: node.model }) : t('flow.ai_suggestion')}
          </Badge>
          <p className="text-2xs text-fg-muted">{t('flow.suggested_note')}</p>
        </>
      ) : (
        <p className="text-xs text-warning-strong">{t('flow.unknown_note')}</p>
      )}
      {node.assumed_factor_ids.length > 0 ? (
        <div>
          <p className="text-2xs font-medium text-warning-strong">{t('flow.counted_as_present')}</p>
          <div className="mt-1 flex flex-wrap gap-1">
            {node.assumed_factor_ids.map((id) => (
              <FactorChip key={id} id={id} assumed />
            ))}
          </div>
        </div>
      ) : (
        node.blocks_final && <p className="text-2xs font-medium text-warning-strong">{t('flow.blocks_final')}</p>
      )}
      {node.open_request_id ? (
        <Badge size="sm" tone="info" icon={<MailQuestion aria-hidden />}>
          {t('evidence.requested')}
        </Badge>
      ) : (
        ctx.canRequest &&
        paths.length > 0 && (
          <Button
            size="sm"
            variant="secondary"
            className="nodrag nopan self-start"
            icon={<MailQuestion aria-hidden />}
            loading={ctx.requesting}
            onClick={(e) => {
              e.stopPropagation();
              ctx.requestEvidence(paths);
            }}
          >
            {t('evidence.request')}
          </Button>
        )
      )}
    </div>
  );
}

function KindBody({ node }: { node: FlowNodeData }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const meta = useRiskMeta();
  const a = node.attributes;
  switch (node.kind) {
    case 'volume':
      return a.large_volume === true ? (
        <Badge size="sm" tone="sev2" className="mt-1.5">
          {t('flow.volume.large_badge')}
        </Badge>
      ) : (
        <p className="mt-1 text-2xs text-fg-muted">{t('flow.volume.below', { threshold: f.number(Number(a.threshold ?? 0)) })}</p>
      );
    case 'source':
      return a.indirect ? (
        <Badge size="sm" tone="warning" className="mt-1.5">
          {t('flow.indirect')}
        </Badge>
      ) : null;
    case 'data_group':
      return (
        <>
          {(node.sensitive || node.flags.length > 0) && (
            <div className="mt-1.5 flex flex-wrap gap-1">
              {node.sensitive && (
                <Badge size="sm" tone="sev3">
                  {t('flow.sensitive')}
                </Badge>
              )}
              {node.flags.map((flag) => (
                <Badge key={flag} size="sm" tone="sev2" variant="outline">
                  {f.l10n(meta.data?.flags[flag]) || flag}
                </Badge>
              ))}
            </div>
          )}
          <ElementRows node={node} />
        </>
      );
    case 'system':
      return a.new_technology === true ? (
        <Badge size="sm" tone="info" className="mt-1.5">
          {t('flow.new_technology')}
        </Badge>
      ) : null;
    case 'catalog_source':
      return <p className="mt-1 text-2xs text-fg-muted">{t('flow.catalog_source_note')}</p>;
    case 'purpose':
      return (
        <div className="mt-1.5 flex flex-wrap gap-1">
          {typeof a.purpose_category === 'string' && (
            <Badge size="sm" tone="primary" variant="outline">
              {t(`enum.purpose_category.${a.purpose_category}`)}
            </Badge>
          )}
          {typeof a.legal_basis === 'string' && (
            <Badge size="sm" tone="neutral">
              {t('flow.legal_basis', { basis: t(`enum.legal_basis.${a.legal_basis}`) })}
            </Badge>
          )}
        </div>
      );
    case 'processing':
      return <ProcessingLines node={node} />;
    case 'recipient':
      return (
        <p className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-fg-muted">
          {node.role === 'internal' ? t('flow.internal_note') : t(`enum.recipient_role.${String(node.value)}`, { defaultValue: String(node.value) })}
          {node.country && (
            <Badge size="sm" tone={node.cross_border ? 'sev2' : 'neutral'} variant="outline">
              <span dir="ltr">{node.country}</span>
            </Badge>
          )}
        </p>
      );
    case 'country':
      return node.cross_border ? (
        <Badge size="sm" tone="sev2" className="mt-1.5">
          {t('flow.cross_border')}
        </Badge>
      ) : node.country === HOME_COUNTRY ? (
        <p className="mt-1 text-2xs text-fg-muted">{t('flow.in_kingdom')}</p>
      ) : null;
    case 'retention':
      return a.indefinite ? (
        <Badge size="sm" tone="sev2" className="mt-1.5">
          {t('flow.indefinite')}
        </Badge>
      ) : null;
    case 'none':
      return <p className="mt-1 text-2xs text-fg-muted">{node.stage === 'recipients' ? t('flow.none.recipients_note') : t('flow.none.systems_note')}</p>;
    default:
      return null;
  }
}

export function CardNode({ id }: NodeProps<CardNodeType>) {
  const { t, i18n } = useTranslation('risk');
  const f = useFormat();
  const ctx = useFlowContext();
  const node = ctx.flow.nodes.find((n) => n.id === id);
  if (!node) return null;
  const Icon = iconFor(node);
  const dim = ctx.highlight ? !ctx.highlight.nodes.has(id) : false;
  const accent = node.kind === 'data_group' && node.sensitive ? 'sev3' : node.kind === 'country' && node.cross_border ? 'sev2' : null;
  const provisional = node.state === 'unknown' || node.state === 'suggested';
  const chips = node.factor_ids.length > 0 || node.mitigation_ids.length > 0;
  return (
    <div
      dir={i18n.dir()}
      className={cn(
        'relative rounded-lg border text-start shadow-xs transition-opacity duration-150',
        node.kind === 'data_group' ? 'w-[17rem]' : 'w-[14.5rem]',
        node.state === 'known' && 'border-line-strong bg-surface',
        node.state === 'unknown' && 'border-2 border-dashed border-warning bg-warning-soft',
        node.state === 'suggested' && 'border-2 border-dashed border-ai bg-ai-soft',
        node.state === 'none' && 'border-dashed border-line-strong bg-surface-2',
        accent === 'sev3' && 'border-sev3-line',
        accent === 'sev2' && 'border-sev2-line',
        dim && 'opacity-30',
        ctx.selected === id && 'ring-2 ring-primary ring-offset-2 ring-offset-surface-2',
      )}
    >
      {accent && <span aria-hidden className={cn('absolute inset-x-0 top-0 h-1 rounded-t-lg', accent === 'sev3' ? 'bg-sev3' : 'bg-sev2')} />}
      <Handle type="target" position={Position.Left} isConnectable={false} style={HANDLE} />
      <div className="px-3 pt-2.5 pb-2">
        <p className={cn('flex items-center gap-1.5 text-2xs font-medium', provisional ? 'text-warning-strong' : 'text-fg-subtle')}>
          <Icon aria-hidden className="size-3.5 shrink-0" />
          <span className="truncate">{nodeKicker(node, t)}</span>
        </p>
        <p className="mt-1 line-clamp-3 text-sm leading-snug font-semibold text-fg">{nodeTitle(node, t, f)}</p>
        {provisional ? <UnknownBody node={node} /> : <KindBody node={node} />}
      </div>
      {chips && (
        <div className="flex flex-wrap gap-1 border-t border-line px-3 py-2">
          {node.factor_ids.map((fid) => (
            <FactorChip key={fid} id={fid} />
          ))}
          {node.mitigation_ids.map((mid) => (
            <MitigationChip key={mid} id={mid} />
          ))}
        </div>
      )}
      <Handle type="source" position={Position.Right} isConnectable={false} style={HANDLE} />
    </div>
  );
}

export function StageNode({ data }: NodeProps<StageNodeType>) {
  const { t, i18n } = useTranslation('risk');
  return (
    <div dir={i18n.dir()} style={{ width: data.width }} className="pointer-events-none border-b border-line-strong pb-1.5 text-start">
      <p className="text-xs font-semibold text-fg-muted">
        <span className="num me-1.5 inline-grid size-5 place-items-center rounded-full bg-surface-3 text-2xs text-fg">{data.index + 1}</span>
        {t(`flow.stage.${data.stage}`)}
      </p>
    </div>
  );
}

export function FlowEdgeView({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data, markerEnd }: EdgeProps<FlowEdgeType>) {
  const ctx = useFlowContext();
  const edge = data?.edge;
  const [path, labelX, labelY] = getBezierPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition });
  const lit = ctx.highlight?.edges.has(id) ?? false;
  const dim = ctx.highlight ? !lit : false;
  const labels = edge?.cross_border ? edge.factor_ids.filter((f) => !f.startsWith('DPIA')) : [];
  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        markerEnd={markerEnd}
        style={{
          stroke: data?.color,
          strokeWidth: edge?.cross_border ? 2.5 : lit ? 2 : 1.25,
          strokeDasharray: edge?.unknown ? '6 4' : undefined,
          opacity: dim ? 0.12 : 1,
          transition: 'opacity 150ms',
        }}
      />
      {labels.length > 0 && (
        <EdgeLabelRenderer>
          <div
            style={{ position: 'absolute', transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`, opacity: dim ? 0.2 : 1 }}
            className="nodrag nopan flex gap-1 rounded-sm bg-surface p-0.5 shadow-xs"
          >
            {labels.map((f) => (
              <FactorChip key={f} id={f} />
            ))}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}
