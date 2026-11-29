import { Link, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Printer } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Logo } from '@/app/layout/Logo';
import { Button, EmptyState, NdmoBadge, PdplBadge, Skeleton, buttonClasses } from '@/components/ui';
import { useReport } from '../api';
import { FlagBadges, ReviewStatusBadge } from '../components/Badges';
import { RestrictionList } from '../components/Restrictions';
import type { ColumnSummary } from '../types';

// Print: hide the application shell (sidebar, top bar, module nav) and let the report use the page.
const PRINT_CSS = `
@media print {
  aside, header.sticky, .no-print { display: none !important; }
  main, main > div { padding: 0 !important; margin: 0 !important; max-width: none !important; }
  body { background: #fff !important; }
  * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .report-table { break-inside: auto; }
  .report-section { break-inside: avoid-page; }
}
`;

function num(value: unknown): number {
  return typeof value === 'number' ? value : 0;
}

function ColumnRows({ columns }: { columns: ColumnSummary[] }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  return (
    <table className="report-table w-full border-collapse text-sm">
      <thead>
        <tr className="border-b border-line-strong text-start text-xs text-fg-muted">
          <th className="py-1.5 pe-3 text-start font-medium">{t('columns.column')}</th>
          <th className="py-1.5 pe-3 text-start font-medium">{t('columns.type')}</th>
          <th className="py-1.5 pe-3 text-start font-medium">{t('columns.pdpl')}</th>
          <th className="py-1.5 pe-3 text-start font-medium">{t('columns.ndmo')}</th>
          <th className="py-1.5 pe-3 text-start font-medium">{t('columns.certainty')}</th>
          <th className="py-1.5 text-start font-medium">{t('columns.status')}</th>
        </tr>
      </thead>
      <tbody>
        {columns.map((c) => (
          <tr key={c.id} className="border-b border-line align-top">
            <td className="py-1.5 pe-3">
              <code dir="ltr" className="text-xs">
                {c.column_name}
              </code>
            </td>
            <td className="py-1.5 pe-3">
              {f.l10n(c.type_name) || c.type_key}
              <div className="mt-0.5">
                <FlagBadges flags={c.special_flags} max={4} />
              </div>
            </td>
            <td className="py-1.5 pe-3">
              <PdplBadge value={c.pdpl_category} size="sm" />
            </td>
            <td className="py-1.5 pe-3">
              <NdmoBadge value={c.ndmo_level} size="sm" />
            </td>
            <td className="num py-1.5 pe-3">{f.percent(c.certainty)}</td>
            <td className="py-1.5">
              <ReviewStatusBadge value={c.review_status} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Printable catalog report (browser print to PDF). */
export default function ReportPage() {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const [params] = useSearchParams();
  const sourceId = params.get('source_id') ?? undefined;
  const report = useReport(sourceId);
  const data = report.data;
  const summary = data?.summary ?? {};
  const byPdpl = (summary.by_pdpl ?? {}) as Record<string, number>;
  const byNdmo = (summary.by_ndmo ?? {}) as Record<string, number>;

  return (
    <div className="mx-auto max-w-5xl">
      <style>{PRINT_CSS}</style>
      <div className="no-print mb-6 flex items-center justify-between gap-3">
        <Link to="/m/discovery/export" className={buttonClasses({ variant: 'ghost' })}>
          <ArrowLeft aria-hidden className="flip-rtl size-4" />
          {t('report.back')}
        </Link>
        <Button icon={<Printer aria-hidden />} onClick={() => window.print()} disabled={!data}>
          {t('report.print')}
        </Button>
      </div>
      {report.isPending ? (
        <Skeleton className="h-96 w-full" />
      ) : !data ? (
        <EmptyState title={t('report.unavailable')} />
      ) : (
        <article className="flex flex-col gap-6 rounded-xl border border-line bg-surface p-8 print:border-0 print:p-0">
          <header className="border-b-2 border-brand pb-4">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-fg-muted">{t('report.kicker')}</p>
              <Logo descriptor />
            </div>
            <h1 className="mt-1 text-2xl font-semibold text-fg">{data.source ? t('report.title_source', { name: data.source.name }) : t('report.title_all')}</h1>
            <p className="num mt-1 text-sm text-fg-muted">{t('report.generated', { at: f.dateTime(data.generated_at ?? new Date()) })}</p>
            {data.source && (
              <dl className="mt-3 grid gap-x-8 gap-y-1 text-sm sm:grid-cols-2">
                <div className="flex gap-2">
                  <dt className="text-fg-muted">{t('form.owner')}:</dt>
                  <dd className="text-fg">{data.source.owner || '—'}</dd>
                </div>
                <div className="flex gap-2">
                  <dt className="text-fg-muted">{t('form.environment')}:</dt>
                  <dd className="text-fg">{t(`environments.${data.source.environment}`)}</dd>
                </div>
                <div className="flex gap-2 sm:col-span-2">
                  <dt className="text-fg-muted">{t('form.access_limits')}:</dt>
                  <dd className="text-fg">{data.source.access_limits || '—'}</dd>
                </div>
              </dl>
            )}
          </header>

          <section className="report-section grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {(['tables', 'columns', 'personal', 'sensitive', 'pending_review', 'confirmed'] as const).map((key) => (
              <div key={key} className="rounded-lg border border-line px-3 py-2">
                <p className="text-xs text-fg-muted">{t(`report.kpi.${key}`)}</p>
                <p className="num text-xl font-semibold text-fg">{f.number(num(summary[key]))}</p>
              </div>
            ))}
          </section>

          <section className="report-section grid gap-6 sm:grid-cols-2">
            <div>
              <h2 className="mb-2 text-md font-semibold text-fg">{t('report.by_pdpl')}</h2>
              <ul className="flex flex-col gap-1 text-sm">
                {['non_personal', 'personal', 'sensitive'].map((k) => (
                  <li key={k} className="flex justify-between border-b border-line py-1">
                    <span>{t(`labels:pdpl.${k}`)}</span>
                    <span className="num font-medium">{f.number(byPdpl[k] ?? 0)}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <h2 className="mb-2 text-md font-semibold text-fg">{t('report.by_ndmo')}</h2>
              <ul className="flex flex-col gap-1 text-sm">
                {['public', 'confidential', 'secret', 'top_secret'].map((k) => (
                  <li key={k} className="flex justify-between border-b border-line py-1">
                    <span>{t(`labels:ndmo.${k}`)}</span>
                    <span className="num font-medium">{f.number(byNdmo[k] ?? 0)}</span>
                  </li>
                ))}
              </ul>
            </div>
          </section>

          {(data.tables ?? []).map((table) => (
            <section key={table.id} className="report-section flex flex-col gap-2 border-t border-line pt-4">
              <div className="flex flex-wrap items-center gap-2">
                <h2 dir="ltr" className="font-mono text-md font-semibold text-fg">
                  {table.schema_name ? `${table.schema_name}.` : ''}
                  {table.table_name}
                </h2>
                <PdplBadge value={table.pdpl_max} size="sm" />
                <NdmoBadge value={table.ndmo_max} size="sm" />
                {table.value?.score != null && (
                  <span className="num ms-auto text-sm text-fg-muted">{t('report.value_score', { value: f.number(table.value.score) })}</span>
                )}
              </div>
              {table.value?.statement && <p className="text-sm text-fg">{f.l10n(table.value.statement)}</p>}
              {(table.restrictions ?? []).length > 0 && <RestrictionList restrictions={table.restrictions ?? []} />}
              {(table.columns ?? []).length > 0 && <ColumnRows columns={table.columns ?? []} />}
            </section>
          ))}
          <footer className="border-t border-line pt-3 text-xs text-fg-subtle">{t('report.footer')}</footer>
        </article>
      )}
    </div>
  );
}
