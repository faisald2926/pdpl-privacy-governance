import type { ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Printer } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Logo } from '@/app/layout/Logo';
import { Badge, Button, Skeleton, buttonClasses } from '@/components/ui';
import { useActivity, useAssessment } from '../api';
import { BasisTag, CitationChip, FactValue, LevelBadge, MitigationStatusBadge, PriorityBadge, WorkflowBadge } from '../components/common';

/* Printing: only the report is printed (the shell is hidden); colours are kept for the badges. */
const PRINT_CSS = `
@media print {
  @page { size: A4; margin: 14mm; }
  body * { visibility: hidden !important; }
  #risk-report, #risk-report * { visibility: visible !important; }
  #risk-report { position: absolute; inset-inline: 0; top: 0; padding: 0 !important; border: 0 !important; box-shadow: none !important; }
  #risk-report .no-print { display: none !important; }
  #risk-report section { break-inside: avoid-page; }
  * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}`;

function Section({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <section className="mt-8">
      <h2 className="mb-3 border-b border-line pb-1.5 text-lg font-semibold text-fg">
        <span className="num me-2 text-fg-muted">{n}.</span>
        {title}
      </h2>
      {children}
    </section>
  );
}

function Th({ children }: { children?: ReactNode }) {
  return <th className="border-b border-line bg-surface-2 px-2 py-1.5 text-start text-xs font-semibold text-fg-muted">{children}</th>;
}

function Td({ children, className }: { children?: ReactNode; className?: string }) {
  return <td className={`border-b border-line px-2 py-1.5 align-top text-sm ${className ?? ''}`}>{children}</td>;
}

export default function ReportPage() {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const { id = '' } = useParams();
  const assessment = useAssessment(id);
  const activity = useActivity(assessment.data?.activity.id);
  const d = assessment.data;
  const a = activity.data;
  if (!d || !a) return <Skeleton className="h-[40rem] w-full" />;
  const s = d.summary;
  const r = d.result;

  return (
    <div>
      <style>{PRINT_CSS}</style>
      <div className="no-print mb-4 flex flex-wrap items-center justify-between gap-2">
        <Link to={`/m/risk/assessments/${s.id}`} className={buttonClasses({ variant: 'ghost' })}>
          <ArrowLeft aria-hidden className="flip-rtl size-4" />
          {t('report.back')}
        </Link>
        <Button icon={<Printer aria-hidden />} onClick={() => window.print()}>
          {t('report.print')}
        </Button>
      </div>

      <article id="risk-report" className="mx-auto max-w-4xl rounded-xl border border-line bg-surface p-8 shadow-xs">
        <header className="flex flex-wrap items-start justify-between gap-4 border-b-2 border-brand pb-4">
          <div>
            <p className="text-xs font-semibold tracking-wide text-primary uppercase">{t('report.kind')}</p>
            <h1 className="mt-1 text-2xl font-semibold text-fg">{f.l10n(a.name)}</h1>
            <p className="mt-1 text-sm text-fg-muted">{f.l10n(a.purpose)}</p>
          </div>
          <div className="text-end text-xs text-fg-muted">
            <Logo descriptor className="mb-2 justify-end" />
            <p>{t('report.generated', { date: f.dateTime(new Date()) })}</p>
            <p>{t('report.version', { version: s.version, rules: d.rules_version })}</p>
            <p className="mt-1">
              <WorkflowBadge status={s.status} stale={s.stale} />
            </p>
          </div>
        </header>

        <Section n={1} title={t('report.s.summary')}>
          <div className="grid gap-3 sm:grid-cols-4">
            <div>
              <p className="text-xs text-fg-muted">{t('assessment.inherent')}</p>
              <LevelBadge level={r.inherent_level} />
            </div>
            <div>
              <p className="text-xs text-fg-muted">{t('assessment.residual')}</p>
              <LevelBadge level={r.residual_level} />
            </div>
            <div>
              <p className="text-xs text-fg-muted">{t('assessment.dpia')}</p>
              <p className="text-sm font-medium">{r.dpia_required ? t('assessment.dpia_required') : t('assessment.dpia_not_required')}</p>
            </div>
            <div>
              <p className="text-xs text-fg-muted">{t('assessment.priority')}</p>
              <PriorityBadge priority={s.review_priority} />
            </div>
          </div>
          <p className="mt-3 text-sm">{f.l10n(r.inherent_explanation)}</p>
          <p className="text-sm">{f.l10n(r.residual_explanation)}</p>
          {d.completeness.blocked_explanation && <p className="mt-2 text-sm font-medium text-danger-strong">{f.l10n(d.completeness.blocked_explanation)}</p>}
          {s.stale && <p className="mt-2 text-sm font-medium text-warning-strong">{t('approval.stale_note')}</p>}
        </Section>

        <Section n={2} title={t('report.s.description')}>
          <table className="w-full border-collapse">
            <tbody>
              {[
                [t('form.owner'), a.owner],
                [t('form.department'), a.department ?? t('common.none')],
                [t('activity.description_label'), f.l10n(a.description) || t('common.none')],
                [t('form.systems'), a.systems.length ? f.list(a.systems) : t('common.none')],
                [t('form.internal'), a.internal_recipients.length ? f.list(a.internal_recipients) : t('common.none')],
                [t('form.measures'), a.security_measures.length ? f.list(a.security_measures) : t('common.none')],
              ].map(([k, v]) => (
                <tr key={k}>
                  <Td className="w-48 text-fg-muted">{k}</Td>
                  <Td>{v}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>

        <Section n={3} title={t('report.s.facts')}>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <Th>{t('facts.col.fact')}</Th>
                <Th>{t('facts.col.value')}</Th>
                <Th>{t('facts.col.basis')}</Th>
              </tr>
            </thead>
            <tbody>
              {a.facts.map((x) => (
                <tr key={x.path}>
                  <Td>
                    {f.l10n(x.label)}
                    {x.citation && (
                      <div>
                        <CitationChip citation={x.citation} />
                      </div>
                    )}
                  </Td>
                  <Td>{x.path === 'data_categories' ? (x.answered ? t('facts.elements', { count: Number(x.value), formatted: f.number(Number(x.value)) }) : t('facts.unknown')) : <FactValue path={x.path} value={x.value} />}</Td>
                  <Td>
                    <BasisTag basis={x.basis} />
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
          <h3 className="mt-4 mb-2 text-sm font-semibold">{t('elements.title')}</h3>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <Th>{t('elements.col.element')}</Th>
                <Th>{t('elements.col.classification')}</Th>
                <Th>{t('elements.col.basis')}</Th>
              </tr>
            </thead>
            <tbody>
              {a.element_list.map((e) => (
                <tr key={e.id}>
                  <Td>
                    <span dir={e.catalog_element_id ? 'ltr' : undefined}>{e.label}</span>
                    <div className="text-xs text-fg-muted">{f.l10n(e.type_label) || e.type_key}</div>
                  </Td>
                  <Td>
                    {t(`labels:pdpl.${e.pdpl_category}`)}
                    {e.flags.length > 0 && ` · ${e.flags.join(', ')}`}
                  </Td>
                  <Td>
                    <BasisTag basis={e.basis} />
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>

        <Section n={4} title={t('report.s.assumptions')}>
          {d.assumptions.length === 0 ? (
            <p className="text-sm text-fg-muted">{t('facts.no_assumptions')}</p>
          ) : (
            <ul className="list-inside list-disc text-sm">
              {d.assumptions.map((x) => (
                <li key={x.factor_id}>{f.l10n(x.text)}</li>
              ))}
            </ul>
          )}
          {d.completeness.items.some((i) => i.state !== 'answered') && (
            <p className="mt-2 text-sm">
              {t('report.open_items', {
                items: f.list(d.completeness.items.filter((i) => i.state !== 'answered').map((i) => f.l10n(i.label))),
              })}
            </p>
          )}
        </Section>

        <Section n={5} title={t('report.s.screening')}>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <Th>{t('report.trigger')}</Th>
                <Th>{t('report.reference')}</Th>
                <Th>{t('report.result')}</Th>
              </tr>
            </thead>
            <tbody>
              {d.screening.triggers.map((trig) => (
                <tr key={trig.id}>
                  <Td>{f.l10n(trig.explanation)}</Td>
                  <Td>
                    <CitationChip citation={trig.citation} />
                  </Td>
                  <Td>{trig.present ? (trig.assumed ? t('screening.assumed') : t('screening.applies')) : t('screening.not_applicable')}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>

        <Section n={6} title={t('report.s.risks')}>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <Th>{t('report.risk')}</Th>
                <Th>{t('risk.inherent')}</Th>
                <Th>{t('risk.residual')}</Th>
                <Th>{t('report.explanation')}</Th>
              </tr>
            </thead>
            <tbody>
              {d.risks.map((risk) => (
                <tr key={risk.key}>
                  <Td className="w-52 font-medium">{f.l10n(risk.title)}</Td>
                  <Td>
                    <LevelBadge level={risk.inherent_level} size="sm" />
                  </Td>
                  <Td>
                    <LevelBadge level={risk.residual_level} size="sm" />
                  </Td>
                  <Td className="text-xs">{f.l10n(risk.explanation)}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>

        <Section n={7} title={t('report.s.mitigations')}>
          {d.mitigations.length === 0 ? (
            <p className="text-sm text-fg-muted">{t('mitigations.empty.title')}</p>
          ) : (
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <Th>{t('mitigations.col.safeguard')}</Th>
                  <Th>{t('mitigations.col.owner')}</Th>
                  <Th>{t('mitigations.col.due')}</Th>
                  <Th>{t('mitigations.col.status')}</Th>
                  <Th>{t('mitigations.col.effect')}</Th>
                </tr>
              </thead>
              <tbody>
                {d.mitigations.map((m) => (
                  <tr key={m.id}>
                    <Td>
                      {f.l10n(m.title)}
                      {m.evidence_ref && <div className="text-xs text-fg-muted">{t('report.evidence', { ref: m.evidence_ref })}</div>}
                    </Td>
                    <Td>{m.owner}</Td>
                    <Td>{m.due_date ? f.date(m.due_date) : t('common.none')}</Td>
                    <Td>
                      <MitigationStatusBadge status={m.status} />
                    </Td>
                    <Td>{m.applied ? t('mitigations.applied') : t(`ignored.${m.ignored_reason ?? 'no_evidence'}`)}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>

        <Section n={8} title={t('report.s.changes')}>
          {d.comparisons.length === 0 ? (
            <p className="text-sm text-fg-muted">{t('compare.empty.title')}</p>
          ) : (
            <ul className="flex flex-col gap-2 text-sm">
              {d.comparisons.map((c) => (
                <li key={c.id}>
                  <span className="text-fg-muted">{f.date(c.created_at)} · v{c.from_version}→v{c.to_version} · </span>
                  {f.l10n(c.explanation)}
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section n={9} title={t('report.s.trail')}>
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <Th>{t('history.col.when')}</Th>
                <Th>{t('report.action')}</Th>
                <Th>{t('history.col.actor')}</Th>
                <Th>{t('approval.comment')}</Th>
              </tr>
            </thead>
            <tbody>
              {d.history.map((h) => (
                <tr key={h.id}>
                  <Td className="whitespace-nowrap">{f.dateTime(h.created_at)}</Td>
                  <Td>{t(`history.action.${h.action}`, { defaultValue: h.action, version: h.version })}</Td>
                  <Td>{h.actor}</Td>
                  <Td>{h.comment ?? ''}</Td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.approved_input_hash && (
            <p className="mt-2 text-xs text-fg-muted">
              {t('report.hash', { hash: d.approved_input_hash.slice(0, 16), version: d.approved_version ?? '' })}
            </p>
          )}
        </Section>

        <footer className="mt-10 border-t border-line pt-3 text-xs text-fg-muted">
          <p>{t('report.disclaimer')}</p>
          <p className="mt-1">
            <Badge size="sm" variant="outline">
              {t('report.rules', { version: d.rules_version, approval: t(`rules_approval.${d.rules_approval}`, { defaultValue: d.rules_approval }) })}
            </Badge>
          </p>
        </footer>
      </article>
    </div>
  );
}
