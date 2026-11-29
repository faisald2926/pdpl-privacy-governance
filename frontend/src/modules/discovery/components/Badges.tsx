import type { ReactNode } from 'react';
import {
  BadgeCheck,
  CircleCheck,
  CircleDashed,
  CircleX,
  Database,
  FileSpreadsheet,
  Gauge,
  PencilLine,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Badge, type BadgeTone } from '@/components/ui';
import { useTaxonomyNames } from '../lib/text';
import type { ConnectionStatus, ReviewStatus, SourceKind } from '../types';

export function ReviewStatusBadge({ value }: { value: ReviewStatus }) {
  const { t } = useTranslation('discovery');
  if (value === 'confirmed') {
    return (
      <Badge tone="accent" icon={<BadgeCheck aria-hidden />}>
        {t('review_status.confirmed')}
      </Badge>
    );
  }
  if (value === 'corrected') {
    return (
      <Badge tone="accent" icon={<PencilLine aria-hidden />}>
        {t('review_status.corrected')}
      </Badge>
    );
  }
  return (
    <Badge tone="neutral" variant="outline" icon={<CircleDashed aria-hidden />}>
      {t('review_status.pending')}
    </Badge>
  );
}

const connectionTone: Record<ConnectionStatus, { tone: BadgeTone; icon: ReactNode }> = {
  untested: { tone: 'neutral', icon: <CircleDashed aria-hidden /> },
  ok: { tone: 'success', icon: <ShieldCheck aria-hidden /> },
  warning: { tone: 'warning', icon: <TriangleAlert aria-hidden /> },
  error: { tone: 'danger', icon: <CircleX aria-hidden /> },
};

export function ConnectionStatusBadge({ value }: { value: ConnectionStatus }) {
  const { t } = useTranslation('discovery');
  const spec = connectionTone[value] ?? connectionTone.untested;
  return (
    <Badge tone={spec.tone} icon={spec.icon}>
      {t(`connection_status.${value}`)}
    </Badge>
  );
}

export function SourceKindBadge({ value }: { value: SourceKind }) {
  const { t } = useTranslation('discovery');
  return (
    <Badge tone="neutral" variant="outline" icon={value === 'file' ? <FileSpreadsheet aria-hidden /> : <Database aria-hidden />}>
      {t(`kinds.${value}`)}
    </Badge>
  );
}

const levelTone: Record<string, BadgeTone> = { high: 'success', medium: 'info', reduced: 'warning', low: 'danger' };

export function ValueLevelBadge({ level, score }: { level: string | null | undefined; score?: number | null }) {
  const { t } = useTranslation('discovery');
  if (!level) return <span className="text-fg-subtle">—</span>;
  return (
    <Badge tone={levelTone[level] ?? 'neutral'} icon={<Gauge aria-hidden />}>
      {t(`value_levels.${level}`, { defaultValue: level })}
      {score != null && <span className="num ms-1 opacity-80">{score}</span>}
    </Badge>
  );
}

const SENSITIVE_FLAGS = new Set(['health', 'genetic', 'biometric', 'criminal', 'belief', 'ethnic', 'parent_unknown']);

export function FlagBadges({ flags, max = 3 }: { flags: string[]; max?: number }) {
  const names = useTaxonomyNames();
  if (!flags.length) return null;
  const shown = flags.slice(0, max);
  return (
    <span className="inline-flex flex-wrap gap-1">
      {shown.map((flag) => (
        <Badge key={flag} size="sm" tone={SENSITIVE_FLAGS.has(flag) ? 'sev3' : 'sev1'} variant="outline">
          {names.flagName(flag)}
        </Badge>
      ))}
      {flags.length > max && (
        <Badge size="sm" tone="neutral" variant="outline">
          +{flags.length - max}
        </Badge>
      )}
    </span>
  );
}

export function CheckMark({ ok }: { ok: boolean }) {
  return ok ? <CircleCheck aria-hidden className="size-4 text-success" /> : <CircleX aria-hidden className="size-4 text-danger" />;
}
