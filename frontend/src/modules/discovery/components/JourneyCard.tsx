import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { BookOpenText, ClipboardCheck, Database, FileQuestion, Gauge, Network, Shapes, SearchCheck, Waypoints } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Card, CardBody, CardHeader, cn } from '@/components/ui';
import type { JourneyKey } from '../types';

/* The six steps from a registered source to a reviewed catalog, each with its live count and a way in, and the
 * three checks a reviewer can run (a cryptic field, an uncertain label, data of limited value). */

interface Step {
  key: string;
  icon: ReactNode;
  to: string;
  done: boolean;
  fact: string;
}

export function JourneyCard({ journey }: { journey: Partial<Record<JourneyKey, number>> }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const n = (k: JourneyKey) => journey[k] ?? 0;
  const v = (k: JourneyKey) => f.number(n(k));
  const steps: Step[] = [
    {
      key: 'asset',
      icon: <Database aria-hidden />,
      to: '/m/discovery/sources',
      done: n('sources') > 0 && n('sources_with_owner') === n('sources') && n('sources_with_limits') === n('sources'),
      fact: t('journey.asset_fact', { sources: v('sources'), owner: v('sources_with_owner'), limits: v('sources_with_limits') }),
    },
    {
      key: 'explore',
      icon: <Waypoints aria-hidden />,
      to: '/m/discovery/map',
      done: n('tables') > 0,
      fact: t('journey.explore_fact', { tables: v('tables'), columns: v('columns'), declared: v('relationships_declared'), inferred: v('relationships_inferred') }),
    },
    {
      key: 'domains',
      icon: <Network aria-hidden />,
      to: '/m/discovery/domains',
      done: n('domains') > 0,
      fact: t('journey.domains_fact', { domains: v('domains') }),
    },
    {
      key: 'describe',
      icon: <BookOpenText aria-hidden />,
      to: '/m/discovery/domains',
      done: n('domains') > 0 && n('domains_described') === n('domains'),
      fact: t('journey.describe_fact', { described: v('domains_described'), ai: v('domains_ai_suggested'), confirmed: v('domains_confirmed') }),
    },
    {
      key: 'value',
      icon: <Gauge aria-hidden />,
      to: '/m/discovery/value',
      done: n('tables_valued') > 0,
      fact: t('journey.value_fact', { reduced: v('tables_reduced_value'), restricted: v('tables_restricted') }),
    },
    {
      key: 'review',
      icon: <ClipboardCheck aria-hidden />,
      to: '/m/discovery/review',
      done: n('columns') > 0 && n('pending') === 0,
      fact: t('journey.review_fact', { pending: v('pending'), corrected: v('corrected'), memory: v('corrections_in_memory') }),
    },
  ];
  const checks = [
    { key: 'q1', icon: <FileQuestion aria-hidden />, to: '/m/discovery/catalog?q=col_' },
    { key: 'q2', icon: <SearchCheck aria-hidden />, to: '/m/discovery/review' },
    { key: 'q3', icon: <Shapes aria-hidden />, to: '/m/discovery/value' },
  ];
  return (
    <Card>
      <CardHeader title={t('journey.title')} description={t('journey.description')} />
      <CardBody className="flex flex-col gap-5">
        <ol className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {steps.map((s, i) => (
            <li key={s.key}>
              <Link to={s.to} className="group flex h-full gap-3 rounded-lg border border-line bg-surface p-3 hover:border-primary-line hover:bg-primary-soft/40">
                <span className={cn('num grid size-7 shrink-0 place-items-center rounded-full text-xs font-semibold', s.done ? 'bg-success-soft text-success-strong' : 'bg-surface-3 text-fg-muted')}>
                  {i + 1}
                </span>
                <span className="flex min-w-0 flex-col gap-1">
                  <span className="flex items-center gap-1.5 text-sm font-semibold text-fg [&_svg]:size-4 [&_svg]:text-fg-muted">
                    {s.icon}
                    {t(`journey.${s.key}_title`)}
                  </span>
                  <span className="text-xs text-fg-muted">{t(`journey.${s.key}_body`)}</span>
                  <span className="num text-xs font-medium text-fg">{s.fact}</span>
                </span>
              </Link>
            </li>
          ))}
        </ol>
        <div>
          <h3 className="mb-2 text-sm font-semibold text-fg">{t('journey.checks_title')}</h3>
          <ul className="grid gap-2 md:grid-cols-3">
            {checks.map((c) => (
              <li key={c.key}>
                <Link to={c.to} className="flex h-full items-start gap-2 rounded-md border border-dashed border-line px-3 py-2 text-sm hover:border-primary-line hover:bg-surface-2 [&_svg]:mt-0.5 [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-fg-muted">
                  {c.icon}
                  <span className="flex flex-col">
                    <span className="font-medium text-fg">{t(`journey.${c.key}_title`)}</span>
                    <span className="text-xs text-fg-muted">{t(`journey.${c.key}_body`)}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      </CardBody>
    </Card>
  );
}
