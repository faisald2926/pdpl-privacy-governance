import type { ReactNode } from 'react';
import {
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CircleCheck,
  CircleDashed,
  Clock,
  ExternalLink,
  FilePen,
  Lightbulb,
  Minus,
  Send,
  TriangleAlert,
  Undo2,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Badge, BasisBadge, RiskBadge, Tooltip, cn, type BadgeTone } from '@/components/ui';
import type { Basis, Citation, ContractStatus, Facts, MitigationState, Priority, RiskLevel, WorkflowState } from '../api';
import { ENUM_GROUP, retentionLabel } from '../labels';

/* Small presentational pieces shared by the Risk pages. */

export function LevelBadge({ level, size }: { level: RiskLevel | null | undefined; size?: 'sm' | 'md' }) {
  const { t } = useTranslation('risk');
  if (!level) return <span className="text-sm text-fg-subtle">{t('common.none')}</span>;
  return <RiskBadge value={level} size={size} />;
}

const workflowTone: Record<WorkflowState, { tone: BadgeTone; icon: ReactNode }> = {
  draft: { tone: 'neutral', icon: <FilePen aria-hidden /> },
  submitted: { tone: 'info', icon: <Send aria-hidden /> },
  approved: { tone: 'success', icon: <CircleCheck aria-hidden /> },
  returned: { tone: 'warning', icon: <Undo2 aria-hidden /> },
};

export function WorkflowBadge({ status, stale }: { status: WorkflowState; stale?: boolean }) {
  const { t } = useTranslation('risk');
  if (status === 'approved' && stale) {
    return (
      <Badge tone="warning" variant="provisional" icon={<TriangleAlert aria-hidden />}>
        {t('workflow.approved_stale')}
      </Badge>
    );
  }
  const spec = workflowTone[status];
  return (
    <Badge tone={spec.tone} icon={spec.icon}>
      {t(`workflow.${status}`)}
    </Badge>
  );
}

export function ContractBadge({ status }: { status: ContractStatus }) {
  const { t } = useTranslation('risk');
  const tone: Record<ContractStatus, BadgeTone> = { draft: 'neutral', incomplete: 'warning', in_review: 'info', approved: 'success', stale: 'warning' };
  return <Badge tone={tone[status]}>{t(`contract.${status}`)}</Badge>;
}

const priorityTone: Record<Priority, BadgeTone> = { P1: 'sev3', P2: 'sev2', P3: 'sev1', P4: 'neutral' };

export function PriorityBadge({ priority, from }: { priority: Priority | null | undefined; from?: Priority | null }) {
  const { t } = useTranslation('risk');
  if (!priority) return <span className="text-sm text-fg-subtle">{t('common.none')}</span>;
  const raised = from && from !== priority;
  return (
    <Tooltip content={t(`priority.${priority}`)}>
      <span className="inline-flex items-center gap-1">
        {raised && (
          <>
            <Badge tone={priorityTone[from]} variant="outline" className="opacity-70">
              <span className="num">{from}</span>
            </Badge>
            <ArrowRight aria-hidden className="flip-rtl size-3.5 text-fg-subtle" />
          </>
        )}
        <Badge tone={priorityTone[priority]} icon={raised ? <ArrowUpRight aria-hidden className="flip-rtl" /> : undefined}>
          <span className="num">{priority}</span>
        </Badge>
      </span>
    </Tooltip>
  );
}

export function MitigationStatusBadge({ status }: { status: MitigationState }) {
  const { t } = useTranslation('risk');
  const spec: Record<MitigationState, { tone: BadgeTone; icon: ReactNode }> = {
    planned: { tone: 'neutral', icon: <CircleDashed aria-hidden /> },
    in_progress: { tone: 'info', icon: <Clock aria-hidden /> },
    implemented: { tone: 'success', icon: <CircleCheck aria-hidden /> },
  };
  return (
    <Badge tone={spec[status].tone} icon={spec[status].icon}>
      {t(`mitigation_status.${status}`)}
    </Badge>
  );
}

export function ChangeBadge({ change }: { change: 'raised' | 'lowered' | 'unchanged' }) {
  const { t } = useTranslation('risk');
  const spec = {
    raised: { tone: 'danger' as const, icon: <ArrowUpRight aria-hidden className="flip-rtl" /> },
    lowered: { tone: 'success' as const, icon: <ArrowDownRight aria-hidden className="flip-rtl" /> },
    unchanged: { tone: 'neutral' as const, icon: <Minus aria-hidden /> },
  }[change];
  return (
    <Badge tone={spec.tone} icon={spec.icon}>
      {t(`change.${change}`)}
    </Badge>
  );
}

export function BasisTag({ basis }: { basis: Basis | null | undefined }) {
  const { t } = useTranslation('risk');
  if (!basis) return <span className="text-sm text-fg-subtle">{t('common.none')}</span>;
  return <BasisBadge value={basis} size="sm" />;
}

/**
 * A legal reference, or the label for the platform's own (non-legal) proposals. A reference is
 * labelled in the UI language and links to the official page of the authoritative Arabic text.
 */
export function CitationChip({ citation, className }: { citation: Citation | null | undefined; className?: string }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  if (!citation) return null;
  if (citation === 'platform_proposed') {
    return (
      <Tooltip content={t('citation.platform_hint')}>
        <span className={cn('inline-flex items-center gap-1 text-xs text-fg-muted', className)}>
          <Lightbulb aria-hidden className="size-3.5" />
          {t('citation.platform')}
        </span>
      </Tooltip>
    );
  }
  const label = citation.label ? f.l10n(citation.label) : citation.article;
  const chip = cn('inline-flex items-center gap-1 text-xs text-fg-muted', className);
  if (!citation.url) {
    return (
      <span className={chip}>
        <BookOpen aria-hidden className="size-3.5 shrink-0" />
        <bdi>{label}</bdi>
      </span>
    );
  }
  return (
    <Tooltip content={t('citation.official_hint')}>
      <a
        href={citation.url}
        target="_blank"
        rel="noopener noreferrer"
        className={cn(chip, 'rounded-sm underline-offset-4 hover:text-fg hover:underline')}
      >
        <BookOpen aria-hidden className="size-3.5 shrink-0" />
        <bdi>{label}</bdi>
        <ExternalLink aria-hidden className="flip-rtl size-3 shrink-0" />
        <span className="sr-only">{t('citation.new_tab')}</span>
      </a>
    </Tooltip>
  );
}

/** Severity x likelihood → level, with the numbers spelled out. */
export function Score({ level, severity, likelihood, points, size = 'md' }: { level: RiskLevel; severity: number; likelihood: number; points?: number; size?: 'sm' | 'md' }) {
  const { t } = useTranslation('risk');
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <LevelBadge level={level} size={size} />
      <span className="num text-xs text-fg-muted">
        {t('score.formula', { severity, likelihood })}
        {points !== undefined && ` · ${t('score.points', { count: points })}`}
      </span>
    </span>
  );
}

/** Human-readable value of one fact (enum labels, yes/no/unknown, lists). */
export function FactValue({ path, value }: { path: string; value: unknown }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  if (value === null || value === undefined) {
    return <span className="text-sm text-warning-strong">{t('facts.unknown')}</span>;
  }
  if (typeof value === 'boolean') return <span>{value ? t('tri.yes') : t('tri.no')}</span>;
  if (typeof value === 'number') return <span className="num">{f.number(value)}</span>;
  if (path === 'purpose' && typeof value === 'object') return <span>{f.l10n(value as { en?: string; ar?: string })}</span>;
  if (path === 'data_categories' && typeof value === 'number') return <span className="num">{value}</span>;
  if (path === 'recipients' && Array.isArray(value)) {
    if (value.length === 0) return <span>{t('facts.no_recipients')}</span>;
    return (
      <ul className="flex flex-col gap-0.5">
        {(value as NonNullable<Facts['recipients']>).map((r) => (
          <li key={`${r.name}-${r.role}`}>
            {r.name} <span className="text-fg-muted">· {t(`enum.recipient_role.${r.role}`)}</span>
            {r.country && (
              <span className="text-fg-muted" dir="ltr">
                {' '}
                · {r.country}
              </span>
            )}
          </li>
        ))}
      </ul>
    );
  }
  const group = ENUM_GROUP[path];
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-fg-muted">{t('facts.empty_list')}</span>;
    return <span>{f.list(value.map((v) => (group ? t(`enum.${group}.${String(v)}`, { defaultValue: String(v) }) : String(v))))}</span>;
  }
  if (path === 'retention_period') return <span>{retentionLabel(String(value), t)}</span>;
  if (group) return <span>{t(`enum.${group}.${String(value)}`, { defaultValue: String(value) })}</span>;
  return <span>{String(value)}</span>;
}

/** Card section title with an optional count, used inside dense panels. */
export function SectionTitle({ children, count, action }: { children: ReactNode; count?: number; action?: ReactNode }) {
  const f = useFormat();
  return (
    <div className="mb-3 flex items-center gap-2">
      <h3 className="text-base font-semibold text-fg">{children}</h3>
      {count !== undefined && <span className="num rounded-sm bg-surface-3 px-1.5 text-xs text-fg-muted">{f.number(count)}</span>}
      {action && <div className="ms-auto">{action}</div>}
    </div>
  );
}
