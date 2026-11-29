import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, GitBranch, Search } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Badge, Button, Card, CardBody, CardHeader, Input, Skeleton, cn } from '@/components/ui';
import { useLineage, type RiskLevel } from '../api';
import { useCatalogLinks } from '../catalogLinks';
import { CatalogElementLink, DataMapLink } from './CatalogElementLink';

const LIMIT = 8;
const DOT: Record<RiskLevel, string> = { low: 'bg-success', medium: 'bg-sev1', high: 'bg-sev2', very_high: 'bg-sev3' };

/**
 * Catalog -> activities lineage: every catalog field the register uses and the activities that
 * use it. When the catalog raises a field, these are the assessments that go back for review.
 */
export function LineagePanel() {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const links = useCatalogLinks();
  const [q, setQ] = useState('');
  const [debounced, setDebounced] = useState('');
  const [all, setAll] = useState(false);
  useEffect(() => {
    const id = window.setTimeout(() => setDebounced(q.trim()), 250);
    return () => window.clearTimeout(id);
  }, [q]);
  const lineage = useLineage(debounced);
  const data = lineage.data;
  const shown = data ? (all ? data.elements : data.elements.slice(0, LIMIT)) : [];

  return (
    <Card>
      <CardHeader
        icon={<GitBranch />}
        title={t('lineage.title')}
        description={t('lineage.description')}
        actions={
          data && data.shared > 0 ? (
            <Badge tone="info" variant="outline">
              {t('lineage.shared', { count: data.shared })}
            </Badge>
          ) : undefined
        }
      />
      <CardBody className="flex flex-col gap-3">
        <Input
          className="w-72 max-w-full"
          leading={<Search aria-hidden className="size-4" />}
          placeholder={t('lineage.search')}
          aria-label={t('lineage.search')}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        {!data ? (
          <Skeleton className="h-40 w-full" />
        ) : data.elements.length === 0 ? (
          <p className="py-4 text-center text-sm text-fg-muted">{debounced ? t('lineage.no_match') : data.catalog_available ? t('lineage.empty') : t('lineage.degraded')}</p>
        ) : (
          <>
            <ul className="-mx-5 divide-y divide-line">
              {shown.map((e) => (
                <li key={e.catalog_element_id} className="grid gap-2 px-5 py-2.5 md:grid-cols-[minmax(0,2fr)_auto_minmax(0,3fr)] md:items-center">
                  <div className="min-w-0">
                    <CatalogElementLink links={links} elementId={e.linked ? e.catalog_element_id : null} className="max-w-full text-sm">
                      <span dir="ltr" className="font-mono text-xs">
                        {e.table && e.column ? `${e.table}.${e.column}` : e.label}
                      </span>
                    </CatalogElementLink>
                    <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-fg-muted">
                      <span>{f.l10n(e.type_label) || e.type_key}</span>
                      <Badge size="sm" tone={e.pdpl_category === 'sensitive' ? 'sev3' : e.pdpl_category === 'personal' ? 'sev1' : 'neutral'}>
                        {t(`flow.pdpl.${e.pdpl_category}`)}
                      </Badge>
                      {!e.linked && <span className="text-fg-subtle">{t('lineage.not_linked')}</span>}
                      <DataMapLink links={links} elementId={e.linked ? e.catalog_element_id : null} />
                    </p>
                  </div>
                  <ArrowRight aria-hidden className="flip-rtl hidden size-4 text-fg-subtle md:block" />
                  <ul className="flex flex-wrap gap-1.5">
                    {e.activities.map((a) => (
                      <li key={a.activity_id}>
                        <Link
                          to={`/m/risk/activities/${a.activity_id}?tab=flow`}
                          className={cn(
                            'inline-flex max-w-[16rem] items-center gap-1.5 rounded-sm border px-2 py-0.5 text-xs hover:border-primary hover:text-primary',
                            a.needs_re_review ? 'border-warning-line bg-warning-soft text-warning-strong' : 'border-line bg-surface-2 text-fg',
                          )}
                        >
                          <span aria-hidden className={cn('size-2 shrink-0 rounded-full', a.residual_level ? DOT[a.residual_level] : 'bg-neutral')} />
                          <span className="truncate">{f.l10n(a.name)}</span>
                          {a.needs_re_review && <span className="sr-only">{t('lineage.re_review')}</span>}
                        </Link>
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap items-center gap-3 text-xs text-fg-muted">
              <span className="inline-flex items-center gap-1.5">
                <span aria-hidden className="size-2 rounded-full bg-sev2" />
                {t('lineage.legend_dot')}
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span aria-hidden className="inline-block h-3 w-5 rounded-sm border border-warning-line bg-warning-soft" />
                {t('lineage.legend_review')}
              </span>
              {data.elements.length > LIMIT && (
                <Button size="sm" variant="link" className="ms-auto" onClick={() => setAll((v) => !v)}>
                  {all ? t('lineage.show_less') : t('lineage.show_all', { count: data.elements.length })}
                </Button>
              )}
            </div>
          </>
        )}
      </CardBody>
    </Card>
  );
}
