import { useState, type ReactNode } from 'react';
import { ArrowRight, BadgeCheck, CheckCircle2, CircleAlert, CircleDashed, Lock, Plus, Send, Undo2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Badge, Banner, Button, Card, CardBody, CardHeader, Dialog, FormField, KeyValueList, Textarea, Tooltip, cn, toast } from '@/components/ui';
import {
  useApproveAssessment,
  useReturnAssessment,
  useSubmitAssessment,
  type AssessmentDetail,
  type Comparison,
  type Factor,
  type Risk,
} from '../api';
import { BasisTag, ChangeBadge, CitationChip, LevelBadge, WorkflowBadge } from './common';

/* Pieces of the assessment workspace (and the printable report). */

export function BeforeAfter({ comparison }: { comparison: Comparison }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { before, after } = comparison;
  const row = (label: string, b: ReactNode, a: ReactNode) => (
    <div className="grid grid-cols-[8rem_1fr_auto_1fr] items-center gap-2 text-sm">
      <span className="text-fg-muted">{label}</span>
      <span>{b}</span>
      <ArrowRight aria-hidden className="flip-rtl size-4 text-fg-subtle" />
      <span>{a}</span>
    </div>
  );
  return (
    <article className="rounded-lg border border-line bg-surface p-4">
      <header className="mb-3 flex flex-wrap items-center gap-2">
        <ChangeBadge change={comparison.change} />
        <span className="font-medium text-fg">
          {comparison.mitigation_title ? f.l10n(comparison.mitigation_title) : t(`trigger.${comparison.trigger}`, { defaultValue: comparison.trigger })}
        </span>
        <span className="ms-auto text-xs text-fg-muted">
          {t('compare.meta', { from: comparison.from_version, to: comparison.to_version, when: f.dateTime(comparison.created_at), who: comparison.actor ?? '' })}
        </span>
      </header>
      <div className="flex flex-col gap-1.5">
        {row(t('compare.inherent'), <LevelBadge level={before.inherent_level} size="sm" />, <LevelBadge level={after.inherent_level} size="sm" />)}
        {row(t('compare.residual'), <LevelBadge level={before.residual_level} size="sm" />, <LevelBadge level={after.residual_level} size="sm" />)}
        {row(
          t('compare.scores'),
          <span className="num text-xs">{t('score.formula_points', { severity: before.severity_after, likelihood: before.likelihood_after, points: before.likelihood_points_after })}</span>,
          <span className="num text-xs">{t('score.formula_points', { severity: after.severity_after, likelihood: after.likelihood_after, points: after.likelihood_points_after })}</span>,
        )}
      </div>
      <p className="mt-3 text-sm text-fg">{f.l10n(comparison.explanation)}</p>
      {comparison.details.length > 0 && (
        <ul className="mt-2 flex list-inside list-disc flex-col gap-0.5 text-sm text-fg-muted">
          {comparison.details.map((d, i) => (
            <li key={i}>{f.l10n(d)}</li>
          ))}
        </ul>
      )}
    </article>
  );
}

export function RiskCard({ risk, detail, onAddMitigation }: { risk: Risk; detail: AssessmentDetail; onAddMitigation?: (ruleId: string) => void }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const factors = new Map(detail.factors.map((x) => [x.id, x]));
  const catalogue = new Map(detail.mitigation_catalogue.map((m) => [m.id, m]));
  const linked = detail.mitigations.filter((m) => (m.rule_id && risk.applied_mitigations.includes(m.rule_id)) || m.risk_keys.includes(risk.key));
  return (
    <Card as="article">
      <CardBody className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            <h3 className="text-md font-semibold text-fg">{f.l10n(risk.title)}</h3>
            <p className="text-sm text-fg-muted">{f.l10n(risk.description)}</p>
          </div>
          <div className="flex items-center gap-2">
            <div className="text-center">
              <p className="text-2xs text-fg-subtle">{t('risk.inherent')}</p>
              <LevelBadge level={risk.inherent_level} />
            </div>
            <ArrowRight aria-hidden className="flip-rtl mt-3 size-4 text-fg-subtle" />
            <div className="text-center">
              <p className="text-2xs text-fg-subtle">{t('risk.residual')}</p>
              <LevelBadge level={risk.residual_level} />
            </div>
          </div>
        </div>
        <p className="text-sm text-fg">{f.l10n(risk.explanation)}</p>
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-fg-muted">{t('risk.factors')}</span>
          {[...risk.likelihood_factors, ...risk.severity_factors].map((id) => {
            const factor = factors.get(id);
            return (
              <Tooltip key={id} content={factor ? f.l10n(factor.explanation) : id}>
                <span>
                  <Badge size="sm" variant={factor?.assumed ? 'provisional' : 'outline'} tone={factor?.kind === 'likelihood' ? 'info' : 'sev2'}>
                    <span dir="ltr">{id}</span>
                  </Badge>
                </span>
              </Tooltip>
            );
          })}
          <span className="ms-auto flex items-center gap-2">
            <BasisTag basis={risk.basis} />
            <CitationChip citation={risk.citation} />
          </span>
        </div>
        {linked.length > 0 && (
          <div className="text-sm">
            <span className="text-xs text-fg-muted">{t('risk.mitigations')}</span>
            <ul className="mt-1 flex flex-col gap-1">
              {linked.map((m) => (
                <li key={m.id} className="flex items-center gap-2">
                  {m.applied ? <CheckCircle2 aria-hidden className="size-4 text-success" /> : <CircleDashed aria-hidden className="size-4 text-fg-subtle" />}
                  <span>{f.l10n(m.title)}</span>
                  <span className="text-xs text-fg-muted">
                    · {m.owner}
                    {m.due_date && ` · ${f.date(m.due_date)}`}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {risk.suggested_mitigations.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-line pt-3">
            <span className="text-xs text-fg-muted">{t('risk.suggested')}</span>
            {risk.suggested_mitigations.map((id) => (
              <Button key={id} size="sm" variant="ghost" icon={<Plus aria-hidden />} disabled={!onAddMitigation} onClick={() => onAddMitigation?.(id)}>
                {f.l10n(catalogue.get(id)?.title) || id}
              </Button>
            ))}
          </div>
        )}
      </CardBody>
    </Card>
  );
}

export function FactorRow({ factor }: { factor: Factor }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const weight =
    factor.kind === 'likelihood'
      ? t('factor.points', { count: factor.points ?? 0 })
      : factor.kind === 'aggravating'
        ? t('factor.add', { count: factor.add ?? 0 })
        : factor.kind === 'severity_floor'
          ? t('factor.floor', { level: factor.level ?? 0 })
          : '';
  return (
    <li className={cn('flex flex-wrap items-start gap-3 px-4 py-2.5', !factor.present && 'opacity-60')}>
      <span className="w-16 shrink-0 font-mono text-xs text-fg-muted" dir="ltr">
        {factor.id}
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm text-fg">{f.l10n(factor.explanation)}</p>
        <p className="mt-0.5 flex flex-wrap items-center gap-3 text-xs text-fg-muted">
          <span>{t(`factor_kind.${factor.kind}`)}</span>
          {weight && <span className="num">{weight}</span>}
          <CitationChip citation={factor.citation} />
          {factor.sources.length > 0 && <span>{t('factor.from', { sources: f.list(factor.sources.map((s) => f.l10n(s.label))) })}</span>}
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {factor.present ? (
          factor.assumed ? (
            <Badge size="sm" tone="warning" variant="provisional">
              {t('factor.assumed')}
            </Badge>
          ) : (
            <Badge size="sm" tone="primary">
              {t('factor.present')}
            </Badge>
          )
        ) : (
          <Badge size="sm" tone="neutral" variant="outline">
            {t('factor.absent')}
          </Badge>
        )}
        {factor.present && <BasisTag basis={factor.basis} />}
      </div>
    </li>
  );
}

/** Submit (owner), approve or return (privacy officer). Approval is tied to the input hash. */
export function ApprovalPanel({ detail }: { detail: AssessmentDetail }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const id = detail.summary.id;
  const submit = useSubmitAssessment(id);
  const approve = useApproveAssessment(id);
  const ret = useReturnAssessment(id);
  const [dialog, setDialog] = useState<'submit' | 'approve' | 'return' | null>(null);
  const [comment, setComment] = useState('');
  const s = detail.summary;
  const p = detail.permissions;
  const blocked = !detail.completeness.can_finalise;
  const shortHash = (h: string | null) => (h ? h.slice(0, 12) : t('common.none'));

  const run = () => {
    const done = (msg: string) => () => {
      toast.success(msg);
      setDialog(null);
      setComment('');
    };
    if (dialog === 'submit') submit.mutate(comment.trim() || null, { onSuccess: done(t('approval.submitted')) });
    if (dialog === 'approve') approve.mutate({ version: s.version, comment: comment.trim() || null }, { onSuccess: done(t('approval.approved')) });
    if (dialog === 'return' && comment.trim().length >= 3) ret.mutate(comment.trim(), { onSuccess: done(t('approval.returned')) });
  };

  return (
    <Card>
      <CardHeader icon={<BadgeCheck />} title={t('approval.title')} />
      <CardBody className="flex flex-col gap-4">
        <KeyValueList
          items={[
            { key: 'status', label: t('approval.status'), value: <WorkflowBadge status={s.status} stale={s.stale} /> },
            { key: 'version', label: t('approval.version'), value: <span className="num">{s.version}</span> },
            { key: 'hash', label: t('approval.input_hash'), value: <code className="text-xs" dir="ltr">{shortHash(detail.input_hash)}</code> },
            {
              key: 'approved',
              label: t('approval.approved_hash'),
              value: detail.approved_input_hash ? (
                <span className="flex flex-col">
                  <code className="text-xs" dir="ltr">
                    {shortHash(detail.approved_input_hash)}
                  </code>
                  <span className="text-xs text-fg-muted">{t('approval.approved_meta', { who: detail.approved_by ?? '', when: f.date(s.approved_at), version: detail.approved_version ?? '' })}</span>
                </span>
              ) : (
                t('common.none')
              ),
            },
          ]}
        />
        {s.stale && <Banner tone="warning">{t('approval.stale_note')}</Banner>}
        {detail.returned_comment && s.status === 'returned' && (
          <Banner tone="warning" title={t('approval.returned_title')}>
            {detail.returned_comment}
          </Banner>
        )}
        {blocked && (p.can_submit || p.can_approve) && (
          <p className="flex items-start gap-2 text-sm text-warning-strong">
            <Lock aria-hidden className="mt-0.5 size-4 shrink-0" />
            {t('approval.blocked', { missing: detail.completeness.missing_count, unconfirmed: detail.completeness.unconfirmed_count })}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          {p.can_submit && (
            <Button icon={<Send aria-hidden />} disabled={blocked} onClick={() => setDialog('submit')}>
              {s.stale ? t('approval.resubmit') : t('approval.submit')}
            </Button>
          )}
          {p.can_approve && (
            <Button icon={<BadgeCheck aria-hidden />} disabled={blocked} onClick={() => setDialog('approve')}>
              {t('approval.approve')}
            </Button>
          )}
          {p.can_return && (
            <Button variant="secondary" icon={<Undo2 aria-hidden />} onClick={() => setDialog('return')}>
              {t('approval.return')}
            </Button>
          )}
        </div>
        {!p.can_submit && !p.can_approve && !p.can_return && (
          <p className="flex items-start gap-2 text-sm text-fg-muted">
            <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            {t(`approval.waiting.${s.status}`)}
          </p>
        )}
        <p className="text-xs text-fg-subtle">{t('approval.note')}</p>
      </CardBody>
      <Dialog
        open={!!dialog}
        onOpenChange={(o) => !o && setDialog(null)}
        title={dialog ? t(`approval.dialog.${dialog}.title`) : ''}
        description={dialog ? t(`approval.dialog.${dialog}.body`, { version: s.version }) : undefined}
        footer={
          <>
            <Button variant="secondary" onClick={() => setDialog(null)}>
              {t('common.cancel')}
            </Button>
            <Button
              variant={dialog === 'return' ? 'danger' : 'primary'}
              loading={submit.isPending || approve.isPending || ret.isPending}
              disabled={dialog === 'return' && comment.trim().length < 3}
              onClick={run}
            >
              {dialog ? t(`approval.dialog.${dialog}.confirm`) : ''}
            </Button>
          </>
        }
      >
        <FormField label={t('approval.comment')} required={dialog === 'return'} optional={dialog !== 'return'}>
          <Textarea rows={3} value={comment} onChange={(e) => setComment(e.target.value)} />
        </FormField>
      </Dialog>
    </Card>
  );
}
