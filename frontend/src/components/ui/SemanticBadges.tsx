import type { ReactNode } from 'react';
import {
  BadgeCheck,
  Building2,
  CircleCheck,
  CircleDashed,
  CircleSlash,
  CircleX,
  Eye,
  FileQuestion,
  Gavel,
  Hourglass,
  ListChecks,
  LoaderCircle,
  Lock,
  MessageSquareText,
  Plug,
  RotateCw,
  ShieldAlert,
  Sparkles,
  TriangleAlert,
  UserRound,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Badge, LevelPips, type BadgeProps, type BadgeTone, type BadgeVariant } from './Badge';

/*
 * Semantic badges: one component per vocabulary used across the platform.
 * Labels come from the `labels` namespace, so every module shows the same words for the same state.
 * Colour is never the only signal: each badge carries an icon or level pips.
 */

interface Spec {
  tone: BadgeTone;
  icon?: ReactNode;
  level?: number;
  variant?: BadgeVariant;
  dot?: boolean;
}

type SemanticProps<K extends string> = Omit<BadgeProps, 'tone' | 'children'> & { value: K; label?: ReactNode };

function makeBadge<K extends string>(group: string, specs: Record<K, Spec>, max?: number) {
  return function SemanticBadge({ value, label, ...rest }: SemanticProps<K>) {
    const { t } = useTranslation('labels');
    const spec: Spec = specs[value] ?? { tone: 'neutral' };
    const icon = spec.level !== undefined && max ? <LevelPips level={spec.level} max={max} /> : spec.icon;
    return (
      <Badge tone={spec.tone} variant={spec.variant ?? 'soft'} dot={spec.dot} icon={icon} {...rest}>
        {label ?? t(`${group}.${value}`, { defaultValue: value })}
      </Badge>
    );
  };
}

export type ModuleStatusValue = 'ready' | 'needs_setup' | 'degraded' | 'disabled' | 'unknown';
export const ModuleStatusBadge = makeBadge<ModuleStatusValue>('module_status', {
  ready: { tone: 'success', dot: true },
  needs_setup: { tone: 'info', icon: <Plug aria-hidden /> },
  degraded: { tone: 'warning', icon: <TriangleAlert aria-hidden /> },
  disabled: { tone: 'neutral', icon: <Lock aria-hidden /> },
  unknown: { tone: 'neutral', icon: <CircleDashed aria-hidden /> },
});

export type PdplCategory = 'non_personal' | 'personal' | 'sensitive';
export const PdplBadge = makeBadge<PdplCategory>('pdpl', {
  non_personal: { tone: 'neutral', icon: <Building2 aria-hidden /> },
  personal: { tone: 'info', icon: <UserRound aria-hidden /> },
  sensitive: { tone: 'sev3', icon: <ShieldAlert aria-hidden /> },
});

export type NdmoLevel = 'public' | 'confidential' | 'secret' | 'top_secret';
export const NdmoBadge = makeBadge<NdmoLevel>(
  'ndmo',
  {
    public: { tone: 'neutral', level: 1 },
    confidential: { tone: 'sev1', level: 2 },
    secret: { tone: 'sev2', level: 3 },
    top_secret: { tone: 'sev3', level: 4 },
  },
  4,
);

export type RiskLevel = 'low' | 'medium' | 'high' | 'very_high';
export const RiskBadge = makeBadge<RiskLevel>(
  'risk',
  {
    low: { tone: 'success', level: 1 },
    medium: { tone: 'sev1', level: 2 },
    high: { tone: 'sev2', level: 3 },
    very_high: { tone: 'sev3', level: 4 },
  },
  4,
);

export type ResultState = 'met' | 'not_met' | 'not_applicable' | 'evidence_missing' | 'refer_to_specialist';
export const ResultBadge = makeBadge<ResultState>('result', {
  met: { tone: 'success', icon: <CircleCheck aria-hidden /> },
  not_met: { tone: 'danger', icon: <CircleX aria-hidden /> },
  not_applicable: { tone: 'neutral', icon: <CircleSlash aria-hidden /> },
  evidence_missing: { tone: 'warning', icon: <FileQuestion aria-hidden />, variant: 'provisional' },
  refer_to_specialist: { tone: 'accent', icon: <Gavel aria-hidden /> },
});

export type Basis = 'observed' | 'declared' | 'rule' | 'ai_suggested' | 'specialist_confirmed';
export const BasisBadge = makeBadge<Basis>('basis', {
  observed: { tone: 'info', icon: <Eye aria-hidden /> },
  declared: { tone: 'neutral', icon: <MessageSquareText aria-hidden /> },
  rule: { tone: 'primary', icon: <ListChecks aria-hidden /> },
  // Purple, dashed = provisional: the AI suggests, a person confirms.
  ai_suggested: { tone: 'ai', icon: <Sparkles aria-hidden />, variant: 'provisional' },
  // Teal (the signature accent) is the specialist's decision.
  specialist_confirmed: { tone: 'accent', icon: <BadgeCheck aria-hidden /> },
});

export type JobStatusValue = 'queued' | 'running' | 'succeeded' | 'failed' | 'retrying';
export const JobStatusBadge = makeBadge<JobStatusValue>('job_status', {
  queued: { tone: 'neutral', icon: <Hourglass aria-hidden /> },
  running: { tone: 'info', icon: <LoaderCircle aria-hidden className="animate-spin" /> },
  succeeded: { tone: 'success', icon: <CircleCheck aria-hidden /> },
  failed: { tone: 'danger', icon: <CircleX aria-hidden /> },
  retrying: { tone: 'warning', icon: <RotateCw aria-hidden /> },
});
