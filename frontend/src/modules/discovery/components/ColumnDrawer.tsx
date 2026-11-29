import { useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { BadgeCheck, Brain, Fingerprint, History, KeyRound, PencilLine, ScanEye, Waypoints } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { NotesPanel, noteRef } from '@/components/notes';
import {
  Badge,
  Banner,
  BasisBadge,
  Button,
  CertaintyMeter,
  Drawer,
  KeyValueList,
  NdmoBadge,
  PdplBadge,
  Skeleton,
  Timeline,
  buttonClasses,
  type TimelineItem,
} from '@/components/ui';
import { useColumn } from '../api';
import { useReasonText, useTaxonomyNames } from '../lib/text';
import type { ColumnDetail } from '../types';
import { FlagBadges, ReviewStatusBadge } from './Badges';
import { IssueList, ProfilePanel, QualityBars } from './ProfilePanel';
import { ConfirmColumnDialog, CorrectColumnDialog } from './ReviewDialogs';
import { SignalList } from './SignalList';

function Section({ title, icon, children }: { title: ReactNode; icon?: ReactNode; children: ReactNode }) {
  return (
    <section className="border-t border-line pt-4 first:border-t-0 first:pt-0">
      <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-fg [&_svg]:size-4 [&_svg]:text-fg-muted">
        {icon}
        {title}
      </h3>
      {children}
    </section>
  );
}

function historyTone(action: string): TimelineItem['tone'] {
  if (action === 'confirmed') return 'success';
  if (action === 'corrected' || action === 'memory_applied') return 'accent';
  if (action === 'reclassified') return 'warning';
  return 'neutral';
}

function DrawerBody({ column }: { column: ColumnDetail }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const names = useTaxonomyNames();
  const reasonText = useReasonText();
  const moduleReasons = column.reasons.filter(
    (r) =>
      r.key.startsWith('referee.') ||
      ['pdpl_above_type', 'weak_non_personal', 'single_source', 'memory_applied', 'memory_stale_new_evidence', 'ai_unavailable', 'ai_abstained', 'ai_rules_levels_kept'].includes(r.key),
  );
  const summarize = (state: Record<string, unknown> | null) => {
    if (!state) return '';
    const parts: string[] = [];
    if (typeof state.type_key === 'string') parts.push(names.typeName(state.type_key));
    if (typeof state.pdpl_category === 'string') parts.push(t(`labels:pdpl.${state.pdpl_category}`));
    if (typeof state.ndmo_level === 'string') parts.push(t(`labels:ndmo.${state.ndmo_level}`));
    return parts.join(' · ');
  };

  return (
    <div className="flex flex-col gap-5">
      <Section title={t('drawer.classification')} icon={<ScanEye aria-hidden />}>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <PdplBadge value={column.pdpl_category} />
          <NdmoBadge value={column.ndmo_level} />
          <BasisBadge value={column.basis} />
          <ReviewStatusBadge value={column.review_status} />
          <FlagBadges flags={column.special_flags} max={6} />
        </div>
        <div className="mb-3 flex flex-wrap gap-4">
          <Link to={`/m/discovery/map?source=${column.source_id}&focus=${column.table_id}`} className={buttonClasses({ variant: 'link', className: 'text-sm' })}>
            <Waypoints aria-hidden className="size-4" />
            {t('map.show_on_map')}
          </Link>
          {column.identifier_strength === 'direct' && column.pdpl_category !== 'non_personal' && (
            <Link to={`/m/discovery/map?source=${column.source_id}&trace=${column.id}`} className={buttonClasses({ variant: 'link', className: 'text-sm' })}>
              <Fingerprint aria-hidden className="size-4" />
              {t('map.trace_on_map')}
            </Link>
          )}
        </div>
        <KeyValueList
          items={[
            { key: 'type', label: t('drawer.type'), value: f.l10n(column.type_name) || names.typeName(column.type_key) },
            { key: 'meaning', label: t('drawer.meaning'), value: column.meaning ? f.l10n(column.meaning) : '—' },
            { key: 'identifier', label: t('drawer.identifier'), value: t(`identifier.${column.identifier_strength}`, { defaultValue: column.identifier_strength }) },
            { key: 'domain', label: t('drawer.domain'), value: names.domainName(column.domain_key) },
            {
              key: 'contains',
              label: t('drawer.contains'),
              value: column.contains.length ? f.list(column.contains.map((c) => names.typeName(c))) : '—',
            },
            { key: 'data_type', label: t('drawer.data_type'), value: <code dir="ltr">{column.data_type || '—'}</code> },
            {
              key: 'keys',
              label: t('drawer.keys'),
              value: (
                <span className="flex flex-wrap gap-1">
                  {column.is_primary_key && <Badge size="sm" icon={<KeyRound aria-hidden />}>{t('drawer.primary_key')}</Badge>}
                  {column.is_foreign_key && <Badge size="sm">{t('drawer.foreign_key')}</Badge>}
                  {column.references && (
                    <code dir="ltr" className="text-xs">
                      → {column.references}
                    </code>
                  )}
                  {!column.is_primary_key && !column.is_foreign_key && !column.references && '—'}
                </span>
              ),
            },
            ...(column.comment ? [{ key: 'comment', label: t('drawer.comment'), value: column.comment }] : []),
          ]}
        />
      </Section>

      <Section title={t('drawer.certainty')}>
        <CertaintyMeter value={column.certainty} band={column.band} calibrated={column.calibrated} thresholds={{ review: 0.5, high: 0.9 }} />
        <p className="mt-2 text-sm text-fg-muted">{t(`band_help.${column.band}`)}</p>
        <p className="mt-1 text-xs text-fg-subtle">
          {column.calibrated_for
            ? column.calibrated_for === 'rules'
              ? t('ai.calibrated_rules')
              : t('ai.calibrated_for', { model: column.calibrated_for })
            : t('ai.uncalibrated')}
        </p>
        {moduleReasons.length > 0 && (
          <ul className="mt-2 flex flex-col gap-1 text-sm text-fg-muted">
            {moduleReasons.map((r, i) => (
              <li key={`${r.key}-${i}`} className="flex gap-2">
                <span aria-hidden className="mt-2 size-1 shrink-0 rounded-full bg-fg-subtle" />
                {reasonText(r)}
              </li>
            ))}
          </ul>
        )}
      </Section>

      {column.memory && (
        <Banner tone="info" title={t('drawer.memory_title')}>
          {t('drawer.memory_body', {
            by: column.memory.corrected_by ?? '—',
            at: f.dateTime(column.memory.corrected_at ?? null),
            reason: column.memory.reason ?? '—',
          })}
        </Banner>
      )}

      <Section title={t('drawer.evidence')} icon={<Brain aria-hidden />}>
        <SignalList signals={column.signals} />
        {column.alternatives.length > 1 && (
          <div className="mt-4">
            <h4 className="mb-2 text-xs font-semibold tracking-wide text-fg-muted uppercase">{t('drawer.alternatives')}</h4>
            <ul className="flex flex-col gap-1.5 text-sm">
              {column.alternatives.map((alt) => (
                <li key={alt.type_key} className="grid grid-cols-[minmax(0,1fr)_auto_4rem] items-center gap-3">
                  <span className="truncate text-fg">{names.typeName(alt.type_key)}</span>
                  <PdplBadge value={alt.pdpl} size="sm" />
                  <span className="num text-end text-fg-muted">{f.percent(alt.score)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Section>

      <Section title={t('drawer.samples')}>
        {column.masked_samples.length ? (
          <ul className="flex flex-wrap gap-1.5">
            {column.masked_samples.map((s, i) => (
              <li key={`${s}-${i}`}>
                <code dir="ltr" className="inline-block rounded-xs border border-line bg-surface-2 px-1.5 py-0.5 font-mono text-xs text-fg">
                  {s}
                </code>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-fg-muted">{t('drawer.no_samples')}</p>
        )}
        <p className="mt-2 text-xs text-fg-subtle">{t('drawer.samples_help')}</p>
      </Section>

      <Section title={t('drawer.profile')}>
        <ProfilePanel profile={column.profile} />
      </Section>

      <Section title={t('drawer.quality')}>
        <QualityBars quality={column.quality} compact />
        <div className="mt-3">
          <IssueList quality={column.quality} />
        </div>
      </Section>

      <Section title={t('drawer.history')} icon={<History aria-hidden />}>
        {column.history.length ? (
          <Timeline
            items={column.history.map((h) => ({
              id: h.id,
              tone: historyTone(h.action),
              title: t(`history.${h.action}`, { defaultValue: h.action }),
              description: [summarize(h.before) && `${summarize(h.before)} →`, summarize(h.after), h.reason].filter(Boolean).join(' '),
              meta: `${f.dateTime(h.at)}${h.actor ? ` · ${h.actor}` : ''}`,
            }))}
          />
        ) : (
          <p className="text-sm text-fg-muted">{t('drawer.no_history')}</p>
        )}
      </Section>

      <section className="border-t border-line pt-4">
        <NotesPanel key={column.id} objectRef={noteRef('discovery', 'column', column.id)} bare />
      </section>
    </div>
  );
}

/** Column detail: signals and reasons with their basis, masked samples, quality, history, review. */
export function ColumnDrawer({ columnId, onClose }: { columnId: string | null; onClose: () => void }) {
  const { t } = useTranslation('discovery');
  const { can } = useAuth();
  const column = useColumn(columnId ?? undefined);
  const [dialog, setDialog] = useState<'confirm' | 'correct' | null>(null);
  const data = column.data;
  const canReview = can('discovery.review');

  return (
    <>
      <Drawer
        open={!!columnId}
        onOpenChange={(open) => {
          if (!open) onClose();
        }}
        size="lg"
        title={
          data ? (
            <span dir="ltr" className="font-mono text-base">
              {data.schema_name ? `${data.schema_name}.` : ''}
              {data.table_name}.<span className="text-primary">{data.column_name}</span>
            </span>
          ) : (
            t('drawer.loading')
          )
        }
        description={data ? data.source_name : undefined}
        footer={
          data && canReview ? (
            <>
              <Button variant="secondary" icon={<PencilLine aria-hidden />} onClick={() => setDialog('correct')}>
                {t('actions.correct')}
              </Button>
              <Button icon={<BadgeCheck aria-hidden />} onClick={() => setDialog('confirm')} disabled={data.review_status === 'confirmed'}>
                {data.review_status === 'confirmed' ? t('review_status.confirmed') : t('actions.confirm')}
              </Button>
            </>
          ) : undefined
        }
      >
        {column.isPending || !data ? (
          <div className="flex flex-col gap-3">
            <Skeleton className="h-6 w-1/2" />
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-40 w-full" />
          </div>
        ) : (
          <DrawerBody column={data} />
        )}
      </Drawer>
      {data && (
        <>
          <ConfirmColumnDialog column={data} open={dialog === 'confirm'} onOpenChange={(o) => setDialog(o ? 'confirm' : null)} />
          <CorrectColumnDialog column={data} open={dialog === 'correct'} onOpenChange={(o) => setDialog(o ? 'correct' : null)} />
        </>
      )}
    </>
  );
}
