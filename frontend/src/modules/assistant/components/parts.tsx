import { Link } from 'react-router-dom';
import {
  BookOpen,
  Check,
  ClipboardList,
  CircleAlert,
  Columns3,
  Database,
  FileText,
  FolderTree,
  Gauge,
  ListChecks,
  LoaderCircle,
  Map as MapIcon,
  Network,
  PlugZap,
  Route,
  Sparkles,
  Table2,
  Waypoints,
  Workflow,
  type LucideIcon,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Badge, Tooltip, cn } from '@/components/ui';
import type { Citation, CitationKind, Step } from '../api';

const CITATION_ICONS: Record<CitationKind, LucideIcon> = {
  source: Database,
  table: Table2,
  column: Columns3,
  join_path: Route,
  linkability: Waypoints,
  domain: FolderTree,
  review_queue: ListChecks,
  value: Gauge,
  activity: Workflow,
  assessment: FileText,
  help: BookOpen,
  map: MapIcon,
  connection: PlugZap,
  actions: ClipboardList,
};

/** Source chips: each one links to the record the answer's facts came from. */
export function CitationChips({ citations, onNavigate }: { citations: Citation[]; onNavigate?: () => void }) {
  const { t } = useTranslation('assistant');
  if (citations.length === 0) return null;
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">{t('message.sources')}</span>
      <ul className="flex flex-wrap gap-1.5">
        {citations.map((citation) => {
          const Icon = CITATION_ICONS[citation.kind] ?? Network;
          const body = (
            <>
              <Icon aria-hidden className="size-3.5 shrink-0 text-primary" />
              <span className="sr-only">{t(`citation.${citation.kind}`)}: </span>
              <bdi className="max-w-56 truncate">{citation.label}</bdi>
            </>
          );
          const chip =
            'inline-flex h-7 max-w-full items-center gap-1.5 rounded-full border border-line bg-surface px-2.5 text-xs text-fg transition-colors';
          return (
            <li key={`${citation.kind}:${citation.id}`} className="min-w-0">
              <Tooltip content={`${t(`citation.${citation.kind}`)} · ${citation.label}`}>
                {citation.link ? (
                  <Link to={citation.link} onClick={onNavigate} className={cn(chip, 'hover:border-primary-line hover:bg-primary-soft')}>
                    {body}
                  </Link>
                ) : (
                  <span tabIndex={0} className={chip}>
                    {body}
                  </span>
                )}
              </Tooltip>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** The live tool-step indicator ("Searching the catalog…", "Tracing joins…"). */
export function StepList({ steps, writing }: { steps: Step[]; writing?: boolean }) {
  const { t } = useTranslation('assistant');
  const rows = steps.filter(Boolean);
  return (
    <ol className="flex flex-col gap-1" aria-live="polite">
      {rows.map((step, index) => (
        <li key={`${step.tool}-${index}`} className="flex items-center gap-2 text-sm text-fg-muted">
          {step.status === 'running' ? (
            <LoaderCircle aria-hidden className="size-3.5 shrink-0 animate-spin text-primary motion-reduce:animate-none" />
          ) : step.status === 'error' ? (
            <CircleAlert aria-hidden className="size-3.5 shrink-0 text-warning" />
          ) : (
            <Check aria-hidden className="size-3.5 shrink-0 text-success" />
          )}
          <span>{t(`steps.${step.step}`, { defaultValue: t('steps.lookup') })}</span>
        </li>
      ))}
      {writing && (
        <li className="flex items-center gap-2 text-sm text-fg-muted">
          <LoaderCircle aria-hidden className="size-3.5 shrink-0 animate-spin text-primary motion-reduce:animate-none" />
          <span>{rows.length === 0 ? t('steps.thinking') : t('steps.writing')}</span>
        </li>
      )}
    </ol>
  );
}

/** "AI answer · qwen3:8b" (provisional, dashed) or "Answered without AI" with the reason. */
export function EngineBadge({ engine, model, reason }: { engine: 'ai' | 'fallback' | null; model: string | null; reason: string | null }) {
  const { t } = useTranslation('assistant');
  if (engine === 'ai') {
    return (
      <Badge tone="ai" variant="provisional" size="sm" icon={<Sparkles aria-hidden />}>
        <span>
          {t('engine.ai')} · <bdi dir="ltr">{model}</bdi>
        </span>
      </Badge>
    );
  }
  const label = <Badge tone="neutral" size="sm">{t('engine.fallback')}</Badge>;
  if (!reason) return label;
  return (
    <Tooltip content={t(`reasons.${reason}`, { defaultValue: t('reasons.unknown') })}>
      <span tabIndex={0} className="rounded-sm">
        {label}
      </span>
    </Tooltip>
  );
}
