import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Network, Pencil, RotateCcw, Sparkles } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { NotesButton, noteRef } from '@/components/notes';
import { Badge, BasisBadge, Button, Card, CardBody, CardHeader, Dialog, EmptyState, FormField, IconButton, Input, PageHeader, Select, Skeleton, Textarea, toast } from '@/components/ui';
import type { L10n } from '@/app/api/types';
import { useAiStatus, useDomains, useDraftDomains, useSources, useUpdateDomain } from '../api';
import { ModuleNav } from '../components/ModuleNav';
import { useErrorText, useTaxonomyNames } from '../lib/text';
import type { Domain, DomainDescription } from '../types';

const SECTIONS = ['meaning', 'contents', 'boundaries', 'relations'] as const;
type Section = (typeof SECTIONS)[number];

function text(l: L10n | undefined, lang: 'en' | 'ar'): string {
  return l?.[lang] ?? '';
}

function EditDomainDialog({ domain, open, onOpenChange }: { domain: Domain; open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation('discovery');
  const update = useUpdateDomain();
  const errorText = useErrorText();
  const [name, setName] = useState({ en: '', ar: '' });
  const [desc, setDesc] = useState<Record<Section, { en: string; ar: string }>>({
    meaning: { en: '', ar: '' },
    contents: { en: '', ar: '' },
    boundaries: { en: '', ar: '' },
    relations: { en: '', ar: '' },
  });
  useEffect(() => {
    if (!open) return;
    setName({ en: text(domain.name, 'en'), ar: text(domain.name, 'ar') });
    setDesc({
      meaning: { en: text(domain.description.meaning, 'en'), ar: text(domain.description.meaning, 'ar') },
      contents: { en: text(domain.description.contents, 'en'), ar: text(domain.description.contents, 'ar') },
      boundaries: { en: text(domain.description.boundaries, 'en'), ar: text(domain.description.boundaries, 'ar') },
      relations: { en: text(domain.description.relations, 'en'), ar: text(domain.description.relations, 'ar') },
    });
  }, [open, domain]);

  const save = async () => {
    try {
      await update.mutateAsync({ id: domain.id, body: { name, description: desc as DomainDescription } });
      toast.success(t('domains.saved'));
      onOpenChange(false);
    } catch (err) {
      toast.error(errorText(err));
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      size="lg"
      title={t('domains.edit_title')}
      description={t('domains.edit_description')}
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            {t('actions.cancel')}
          </Button>
          <Button onClick={save} loading={update.isPending}>
            {t('actions.save_changes')}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-5">
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label={t('domains.name_ar')}>
            <Input dir="rtl" lang="ar" value={name.ar} onChange={(e) => setName({ ...name, ar: e.target.value })} />
          </FormField>
          <FormField label={t('domains.name_en')}>
            <Input dir="ltr" lang="en" value={name.en} onChange={(e) => setName({ ...name, en: e.target.value })} />
          </FormField>
        </div>
        {SECTIONS.map((section) => (
          <fieldset key={section} className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-semibold text-fg">{t(`domains.sections.${section}`)}</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              <Textarea
                dir="rtl"
                lang="ar"
                aria-label={`${t(`domains.sections.${section}`)} (${t('domains.lang_ar')})`}
                rows={3}
                value={desc[section].ar}
                onChange={(e) => setDesc({ ...desc, [section]: { ...desc[section], ar: e.target.value } })}
              />
              <Textarea
                dir="ltr"
                lang="en"
                aria-label={`${t(`domains.sections.${section}`)} (${t('domains.lang_en')})`}
                rows={3}
                value={desc[section].en}
                onChange={(e) => setDesc({ ...desc, [section]: { ...desc[section], en: e.target.value } })}
              />
            </div>
          </fieldset>
        ))}
      </div>
    </Dialog>
  );
}

function DomainCard({ domain, highlighted = false }: { domain: Domain; highlighted?: boolean }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const names = useTaxonomyNames();
  const { can } = useAuth();
  const update = useUpdateDomain();
  const errorText = useErrorText();
  const [editing, setEditing] = useState(false);
  const stats = domain.stats;
  // Deep link (?domain=<id>, e.g. from a note or an assistant citation): bring the card into view.
  useEffect(() => {
    if (highlighted) document.getElementById(`domain-${domain.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [highlighted, domain.id]);
  const title = f.l10n(domain.name) || names.domainName(domain.key);

  const reset = async () => {
    try {
      await update.mutateAsync({ id: domain.id, body: { reset: true } });
      toast.success(t('domains.reset_done'));
    } catch (err) {
      toast.error(errorText(err));
    }
  };

  return (
    <Card id={`domain-${domain.id}`} className={highlighted ? 'scroll-mt-24 ring-2 ring-primary' : 'scroll-mt-24'}>
      <CardHeader
        title={title}
        description={t('domains.card_meta', {
          source: domain.source_name,
          tables: f.number(stats.tables ?? domain.tables.length),
          columns: f.number(stats.columns ?? 0),
          personal: f.number(stats.personal ?? 0),
          sensitive: f.number(stats.sensitive ?? 0),
        })}
        actions={
          <>
            <BasisBadge value={domain.basis} />
            <NotesButton objectRef={noteRef('discovery', 'domain', domain.id)} title={title} />
            {can('discovery.review') && (
              <>
                <Button variant="ghost" size="sm" icon={<Pencil aria-hidden />} onClick={() => setEditing(true)}>
                  {t('actions.edit')}
                </Button>
                {(domain.basis === 'specialist_confirmed' || domain.basis === 'ai_suggested') && (
                  <IconButton size="sm" label={t('domains.reset')} icon={<RotateCcw aria-hidden />} onClick={reset} disabled={update.isPending} />
                )}
              </>
            )}
          </>
        }
      />
      <CardBody className="flex flex-col gap-4">
        <dl className="grid gap-4 md:grid-cols-2">
          {SECTIONS.map((section) => (
            <div key={section}>
              <dt className="text-xs font-semibold tracking-wide text-fg-muted uppercase">{t(`domains.sections.${section}`)}</dt>
              <dd className="mt-1 text-sm leading-relaxed text-fg">{f.l10n(domain.description[section]) || '—'}</dd>
            </div>
          ))}
        </dl>
        {domain.tables.length > 0 && (
          <div>
            <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-fg-muted uppercase">{t('domains.tables')}</h4>
            <div className="flex flex-wrap gap-1.5">
              {domain.tables.map((table, i) => (
                <Link
                  key={table.id ?? `${table.schema}.${table.name}-${i}`}
                  to={table.id ? `/m/discovery/catalog?source_id=${domain.source_id}&table_id=${table.id}` : `/m/discovery/catalog?source_id=${domain.source_id}`}
                >
                  <Badge tone="neutral" variant="outline">
                    <span dir="ltr" className="font-mono">
                      {table.schema ? `${table.schema}.` : ''}
                      {table.name}
                    </span>
                    {table.columns != null && <span className="num ms-1 text-fg-subtle">{f.number(table.columns)}</span>}
                  </Badge>
                </Link>
              ))}
            </div>
          </div>
        )}
        {domain.related.length > 0 && (
          <div>
            <h4 className="mb-1.5 text-xs font-semibold tracking-wide text-fg-muted uppercase">{t('domains.related')}</h4>
            <ul className="flex flex-wrap gap-1.5">
              {domain.related.map((r) => (
                <li key={r.key} className="max-w-full min-w-0" title={r.via ? `${names.domainName(r.key)} · ${r.via}` : undefined}>
                  <Badge tone="info" variant="outline">
                    {names.domainName(r.key)}
                    {r.via && <span className="ms-1 text-fg-subtle">· <span dir="ltr">{r.via}</span></span>}
                  </Badge>
                </li>
              ))}
            </ul>
          </div>
        )}
        {domain.basis === 'ai_suggested' && (
          <p className="text-xs text-fg-subtle">{t('domains.ai_drafted', { model: domain.ai_model ?? '—' })}</p>
        )}
        {domain.edited_by && domain.basis === 'specialist_confirmed' && (
          <p className="text-xs text-fg-subtle">{t('domains.edited', { by: domain.edited_by, at: f.dateTime(domain.edited_at) })}</p>
        )}
      </CardBody>
      <EditDomainDialog domain={domain} open={editing} onOpenChange={setEditing} />
    </Card>
  );
}

function DraftWithAiButton({ sourceId }: { sourceId: string }) {
  const { t } = useTranslation('discovery');
  const { can } = useAuth();
  const ai = useAiStatus();
  const draft = useDraftDomains();
  const errorText = useErrorText();
  if (!can('discovery.review')) return null;
  const connected = !!ai.data?.connected;
  const run = async () => {
    try {
      await draft.mutateAsync({ source_id: sourceId });
      toast.success(t('domains.ai_queued'));
    } catch (err) {
      toast.error(errorText(err));
    }
  };
  return (
    <Button
      variant="secondary"
      icon={<Sparkles aria-hidden className="text-ai" />}
      onClick={run}
      loading={draft.isPending}
      disabled={!sourceId || !connected}
      title={!connected ? t('domains.ai_unavailable') : !sourceId ? t('domains.ai_pick_source') : t('domains.ai_draft_help')}
    >
      {t('domains.ai_draft')}
    </Button>
  );
}

export default function DomainsPage() {
  const { t } = useTranslation('discovery');
  const sources = useSources();
  const [params] = useSearchParams();
  const focusDomain = params.get('domain');
  const [sourceId, setSourceId] = useState('');
  const domains = useDomains(sourceId || undefined);
  const onlySource = (sources.data ?? []).length === 1 ? sources.data?.[0]?.id ?? '' : '';
  return (
    <div>
      <PageHeader
        icon={<Network />}
        title={t('domains.title')}
        description={t('domains.description')}
        actions={
          <>
            <DraftWithAiButton sourceId={sourceId || onlySource} />
            <Select
              aria-label={t('filters.source')}
              className="w-56"
              value={sourceId}
              onChange={(e) => setSourceId(e.target.value)}
              placeholder={t('catalog.all_sources')}
              options={(sources.data ?? []).map((x) => ({ value: x.id, label: x.name }))}
            />
          </>
        }
      />
      <ModuleNav />
      {domains.isPending ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Skeleton className="h-64" />
          <Skeleton className="h-64" />
        </div>
      ) : (domains.data ?? []).length === 0 ? (
        <Card>
          <EmptyState icon={<Network />} title={t('domains.empty_title')} description={t('domains.empty_body')} />
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          {(domains.data ?? []).map((d) => (
            <DomainCard key={d.id} domain={d} highlighted={d.id === focusDomain} />
          ))}
        </div>
      )}
    </div>
  );
}
