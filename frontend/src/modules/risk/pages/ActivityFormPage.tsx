import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ClipboardPen, Database, Plus, Sparkles, Trash2, Wand2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import {
  Badge,
  Banner,
  Button,
  Card,
  CardBody,
  CardHeader,
  Checkbox,
  FormField,
  IconButton,
  Input,
  PageHeader,
  PdplBadge,
  SegmentedControl,
  Select,
  Skeleton,
  Textarea,
  buttonClasses,
  toast,
} from '@/components/ui';
import {
  useActivity,
  useCreateActivity,
  useExtractFacts,
  useRiskMeta,
  useUpdateActivity,
  type ActivityCreate,
  type ExtractResult,
  type FactKey,
  type Facts,
  type ManualElementIn,
  type Recipient,
} from '../api';
import { CatalogPicker, ManualElementDialog } from '../components/ElementPickers';

const PURPOSES = ['service_delivery', 'account_management', 'marketing', 'advertising_awareness', 'analytics', 'profiling_personalisation', 'research_statistics', 'security_fraud_prevention', 'legal_compliance', 'employment_hr', 'health_care', 'other'];
const BASES = ['consent', 'previous_agreement', 'another_law', 'actual_interest', 'vital_interest', 'public_entity_security_judicial', 'public_interest', 'legitimate_interest', 'undetermined'];
const CONTROLLERS = ['private_entity', 'public_entity', 'natural_person'];
const SUBJECTS = ['customers', 'employees', 'job_applicants', 'patients', 'students', 'minors', 'website_visitors', 'business_contacts', 'public', 'other'];
const SOURCES = ['data_subject', 'legal_guardian', 'third_party', 'publicly_available', 'other_internal_system'];
const ROLES: Recipient['role'][] = ['processor', 'sub_processor', 'independent_controller', 'public_entity', 'other'];
const AUTOMATED = ['none', 'assistive', 'solely_automated'];
const ACCESS = ['need_to_know', 'team', 'organisation_wide'];
const RETENTION_PRESETS = ['P30D', 'P6M', 'P1Y', 'P2Y', 'P3Y', 'P5Y', 'P10Y', 'until_purpose_ends', 'indefinite'];
const RETENTION_RE = /^(P(?=\d)(\d+Y)?(\d+M)?(\d+W)?(\d+D)?|indefinite|until_purpose_ends)$/;

type RecipientsMode = 'unknown' | 'none' | 'list';

interface FormState {
  name_en: string;
  name_ar: string;
  purpose_en: string;
  purpose_ar: string;
  description_en: string;
  description_ar: string;
  owner: string;
  department: string;
  systems: string;
  internal: string;
  measures: string;
  facts: Facts;
  recipientsMode: RecipientsMode;
  recipients: Recipient[];
  retentionCustom: boolean;
  aiSuggested: Set<string>;
  aiModel: string | null;
  manual: ManualElementIn[];
  catalogIds: string[];
}

const EMPTY: FormState = {
  name_en: '',
  name_ar: '',
  purpose_en: '',
  purpose_ar: '',
  description_en: '',
  description_ar: '',
  owner: '',
  department: '',
  systems: '',
  internal: '',
  measures: '',
  facts: {},
  recipientsMode: 'unknown',
  recipients: [],
  retentionCustom: false,
  aiSuggested: new Set(),
  aiModel: null,
  manual: [],
  catalogIds: [],
};

const splitList = (text: string, sep = /[,،\n]/) =>
  text
    .split(sep)
    .map((s) => s.trim())
    .filter(Boolean);

function TriSelect({ value, onChange, id }: { value: boolean | null | undefined; onChange: (v: boolean | null) => void; id?: string }) {
  const { t } = useTranslation('risk');
  return (
    <Select
      id={id}
      value={value === true ? 'yes' : value === false ? 'no' : ''}
      onChange={(e) => onChange(e.target.value === 'yes' ? true : e.target.value === 'no' ? false : null)}
      placeholder={t('tri.unknown')}
      options={[
        { value: 'yes', label: t('tri.yes') },
        { value: 'no', label: t('tri.no') },
      ]}
    />
  );
}

function CheckGroup({ group, options, values, onChange }: { group: string; options: string[]; values: string[] | null | undefined; onChange: (v: string[] | null) => void }) {
  const { t } = useTranslation('risk');
  const current = values ?? [];
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      {options.map((o) => (
        <Checkbox
          key={o}
          checked={current.includes(o)}
          label={t(`enum.${group}.${o}`)}
          onCheckedChange={(v) => {
            const next = v === true ? [...current, o] : current.filter((x) => x !== o);
            onChange(next.length ? next : null);
          }}
        />
      ))}
    </div>
  );
}

function AiMark({ show }: { show: boolean }) {
  const { t } = useTranslation('risk');
  if (!show) return null;
  return (
    <Badge size="sm" tone="ai" variant="provisional" icon={<Sparkles aria-hidden />} className="ms-2 align-middle">
      {t('form.ai_suggested')}
    </Badge>
  );
}

function Section({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <Card>
      <CardHeader title={title} description={description} />
      <CardBody className="flex flex-col gap-5">{children}</CardBody>
    </Card>
  );
}

export default function ActivityFormPage() {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const navigate = useNavigate();
  const { id } = useParams();
  const editing = !!id;
  const existing = useActivity(id);
  const meta = useRiskMeta();
  const create = useCreateActivity();
  const update = useUpdateActivity(id ?? '');
  const extract = useExtractFacts();
  const [form, setForm] = useState<FormState>(EMPTY);
  const [submitted, setSubmitted] = useState(false);
  const [aiText, setAiText] = useState('');
  const [suggestions, setSuggestions] = useState<ExtractResult | null>(null);
  const [accepted, setAccepted] = useState<Set<string>>(new Set());
  const [pickerOpen, setPickerOpen] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);
  const [loadedId, setLoadedId] = useState<string | null>(null);

  useEffect(() => {
    const a = existing.data;
    if (!editing || !a || loadedId === a.id) return;
    const answers = a.answers ?? {};
    setForm({
      ...EMPTY,
      name_en: a.name.en ?? '',
      name_ar: a.name.ar ?? '',
      purpose_en: a.purpose?.en ?? '',
      purpose_ar: a.purpose?.ar ?? '',
      description_en: a.description?.en ?? '',
      description_ar: a.description?.ar ?? '',
      owner: a.owner,
      department: a.department ?? '',
      systems: a.systems.join(', '),
      internal: a.internal_recipients.join(', '),
      measures: a.security_measures.join('\n'),
      facts: answers,
      recipientsMode: answers.recipients == null ? 'unknown' : answers.recipients.length === 0 ? 'none' : 'list',
      recipients: answers.recipients ?? [],
      retentionCustom: !!answers.retention_period && !RETENTION_PRESETS.includes(answers.retention_period),
      aiSuggested: new Set(a.facts.filter((x) => x.basis === 'ai_suggested').map((x) => x.path)),
      aiModel: a.facts.find((x) => x.basis === 'ai_suggested' && x.model)?.model ?? null,
    });
    setLoadedId(a.id);
  }, [editing, existing.data, loadedId]);

  const setFact = <K extends FactKey>(key: K, value: Facts[K]) =>
    setForm((prev) => {
      const ai = new Set(prev.aiSuggested);
      ai.delete(key);
      return { ...prev, facts: { ...prev.facts, [key]: value }, aiSuggested: ai };
    });
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((prev) => ({ ...prev, [key]: value }));

  const errors = {
    name: !form.name_en.trim() && !form.name_ar.trim() ? t('form.name_required') : undefined,
    owner: !form.owner.trim() ? t('form.required') : undefined,
    retention: form.facts.retention_period && !RETENTION_RE.test(form.facts.retention_period) ? t('form.retention_invalid') : undefined,
    countries: (form.facts.transfer_countries ?? []).some((c) => !/^[A-Z]{2}$/.test(c)) ? t('form.countries_invalid') : undefined,
    recipients:
      form.recipientsMode === 'list' && form.recipients.some((r) => !r.name.trim() || (r.country && !/^[A-Z]{2}$/.test(r.country))) ? t('form.recipients_invalid') : undefined,
  };
  const valid = Object.values(errors).every((e) => !e);
  const pending = create.isPending || update.isPending;

  /** A suggested value as a short, readable text (booleans translated, lists joined). */
  const suggestedValue = (value: unknown): string => {
    if (typeof value === 'boolean') return t(value ? 'tri.yes' : 'tri.no');
    if (Array.isArray(value)) {
      return value.map((v) => (typeof v === 'object' && v !== null ? String((v as { name?: string }).name ?? '') : String(v))).join(f.locale === 'ar' ? '، ' : ', ') || '—';
    }
    if (typeof value === 'number') return f.number(value);
    return String(value);
  };

  const typeLabel = useMemo(() => {
    const types = meta.data?.data_types ?? [];
    return (key: string) => f.l10n(types.find((d) => d.key === key)?.label) || key;
  }, [meta.data, f]);

  const runExtract = () => {
    extract.mutate(aiText, {
      onSuccess: (result) => {
        setSuggestions(result);
        setAccepted(new Set([...result.facts.map((s) => `fact:${s.path}`), ...result.data_types.map((d) => `type:${d.type}`)]));
      },
    });
  };

  const applySuggestions = () => {
    if (!suggestions) return;
    setForm((prev) => {
      const facts: Facts = { ...prev.facts };
      const ai = new Set(prev.aiSuggested);
      for (const s of suggestions.facts) {
        if (!accepted.has(`fact:${s.path}`)) continue;
        (facts as Record<string, unknown>)[s.path] = s.value;
        ai.add(s.path);
      }
      const manual = [...prev.manual];
      for (const d of suggestions.data_types) {
        if (accepted.has(`type:${d.type}`) && !manual.some((m) => m.type === d.type)) manual.push({ type: d.type, basis: 'ai_suggested' });
      }
      return {
        ...prev,
        facts,
        aiSuggested: ai,
        aiModel: suggestions.model ?? null,
        manual,
        retentionCustom: !!facts.retention_period && !RETENTION_PRESETS.includes(facts.retention_period),
        purpose_en: prev.purpose_en || (f.locale === 'en' ? aiText.slice(0, 300) : ''),
        purpose_ar: prev.purpose_ar || (f.locale === 'ar' ? aiText.slice(0, 300) : ''),
      };
    });
    setSuggestions(null);
    toast.info(t('form.ai.applied'));
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (!valid) return;
    const facts: Facts = { ...form.facts };
    facts.recipients = form.recipientsMode === 'unknown' ? null : form.recipientsMode === 'none' ? [] : form.recipients.map((r) => ({ ...r, country: r.country || null }));
    const sources = Object.fromEntries([...form.aiSuggested].map((p) => [p, 'ai_suggested' as const]));
    const text = (en: string, ar: string) => (en.trim() || ar.trim() ? { en: en.trim(), ar: ar.trim() } : null);
    const body: ActivityCreate = {
      name: { en: form.name_en.trim(), ar: form.name_ar.trim() },
      purpose: text(form.purpose_en, form.purpose_ar),
      description: text(form.description_en, form.description_ar),
      owner: form.owner.trim(),
      department: form.department.trim() || null,
      systems: splitList(form.systems),
      internal_recipients: splitList(form.internal),
      security_measures: splitList(form.measures, /\n/),
      facts,
      fact_sources: sources,
      ai_model: form.aiSuggested.size > 0 ? form.aiModel : null,
    };
    if (editing && id) {
      update.mutate(body, {
        onSuccess: () => {
          toast.success(t('form.saved'));
          navigate(`/m/risk/activities/${id}`);
        },
      });
    } else {
      create.mutate(
        { ...body, data_categories: form.manual, catalog_element_ids: form.catalogIds },
        {
          onSuccess: (created) => {
            toast.success(t('form.created'));
            navigate(`/m/risk/activities/${created.id}`);
          },
        },
      );
    }
  };

  if (editing && existing.isLoading) return <Skeleton className="h-96 w-full" />;

  const retentionValue = form.retentionCustom ? 'custom' : (form.facts.retention_period ?? '');
  const opt = (group: string, values: string[]) => values.map((v) => ({ value: v, label: t(`enum.${group}.${v}`) }));
  const ai = (path: string) => form.aiSuggested.has(path);

  return (
    <div>
      <PageHeader
        icon={<ClipboardPen />}
        title={editing ? t('form.edit_title') : t('form.create_title')}
        description={t('form.description')}
        actions={
          <Link to={editing ? `/m/risk/activities/${id}` : '/m/risk/activities'} className={buttonClasses({ variant: 'secondary' })}>
            {t('common.cancel')}
          </Link>
        }
      />
      <form onSubmit={onSubmit} noValidate className="grid gap-6 xl:grid-cols-3">
        <div className="flex flex-col gap-6 xl:col-span-2">
          <Banner tone="info">{t('form.unknown_note')}</Banner>

          <Section title={t('form.sections.general')}>
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField label={t('form.name_ar')} required error={submitted ? errors.name : undefined}>
                <Input dir="rtl" value={form.name_ar} onChange={(e) => set('name_ar', e.target.value)} />
              </FormField>
              <FormField label={t('form.name_en')}>
                <Input dir="ltr" value={form.name_en} onChange={(e) => set('name_en', e.target.value)} />
              </FormField>
              <FormField label={t('form.purpose_ar')} help={t('form.purpose_help')}>
                <Textarea dir="rtl" rows={2} value={form.purpose_ar} onChange={(e) => set('purpose_ar', e.target.value)} />
              </FormField>
              <FormField label={t('form.purpose_en')}>
                <Textarea dir="ltr" rows={2} value={form.purpose_en} onChange={(e) => set('purpose_en', e.target.value)} />
              </FormField>
              <FormField label={t('form.description_ar')} optional>
                <Textarea dir="rtl" rows={2} value={form.description_ar} onChange={(e) => set('description_ar', e.target.value)} />
              </FormField>
              <FormField label={t('form.description_en')} optional>
                <Textarea dir="ltr" rows={2} value={form.description_en} onChange={(e) => set('description_en', e.target.value)} />
              </FormField>
              <FormField label={t('form.owner')} required help={t('form.owner_help')} error={submitted ? errors.owner : undefined}>
                <Input value={form.owner} onChange={(e) => set('owner', e.target.value)} />
              </FormField>
              <FormField label={t('form.department')} optional>
                <Input value={form.department} onChange={(e) => set('department', e.target.value)} />
              </FormField>
              <FormField label={t('form.systems')} optional help={t('form.list_help')}>
                <Input value={form.systems} onChange={(e) => set('systems', e.target.value)} />
              </FormField>
              <FormField label={t('form.internal')} optional help={t('form.list_help')}>
                <Input value={form.internal} onChange={(e) => set('internal', e.target.value)} />
              </FormField>
            </div>
          </Section>

          <Section title={t('form.sections.purpose')} description={t('form.sections.purpose_hint')}>
            <div className="grid gap-4 sm:grid-cols-3">
              <FormField label={<>{t('form.purpose_category')}<AiMark show={ai('purpose_category')} /></>}>
                <Select value={form.facts.purpose_category ?? ''} placeholder={t('tri.unknown')} options={opt('purpose_category', PURPOSES)} onChange={(e) => setFact('purpose_category', e.target.value || null)} />
              </FormField>
              <FormField label={<>{t('form.legal_basis')}<AiMark show={ai('legal_basis')} /></>} help={t('form.legal_basis_help')}>
                <Select value={form.facts.legal_basis ?? ''} placeholder={t('tri.unknown')} options={opt('legal_basis', BASES)} onChange={(e) => setFact('legal_basis', e.target.value || null)} />
              </FormField>
              <FormField label={t('form.controller_type')}>
                <Select value={form.facts.controller_type ?? ''} placeholder={t('tri.unknown')} options={opt('controller_type', CONTROLLERS)} onChange={(e) => setFact('controller_type', e.target.value || null)} />
              </FormField>
            </div>
          </Section>

          <Section title={t('form.sections.subjects')}>
            <fieldset>
              <legend className="mb-2 text-sm font-medium text-fg">
                {t('form.subjects')}
                <AiMark show={ai('data_subject_categories')} />
              </legend>
              <CheckGroup group="subject" options={SUBJECTS} values={form.facts.data_subject_categories} onChange={(v) => setFact('data_subject_categories', v)} />
            </fieldset>
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField label={<>{t('form.count')}<AiMark show={ai('data_subjects_count')} /></>} help={t('form.count_help', { threshold: f.number(meta.data?.large_volume_threshold ?? 100000) })}>
                <Input
                  type="number"
                  min={0}
                  dir="ltr"
                  value={form.facts.data_subjects_count ?? ''}
                  onChange={(e) => setFact('data_subjects_count', e.target.value === '' ? null : Math.max(0, Math.floor(Number(e.target.value))))}
                />
              </FormField>
              <FormField label={t('form.large_scale')}>
                <TriSelect value={form.facts.large_scale} onChange={(v) => setFact('large_scale', v)} />
              </FormField>
            </div>
            <fieldset>
              <legend className="mb-2 text-sm font-medium text-fg">{t('form.sources')}</legend>
              <CheckGroup group="source" options={SOURCES} values={form.facts.collection_sources} onChange={(v) => setFact('collection_sources', v)} />
            </fieldset>
          </Section>

          {!editing && (
            <Section title={t('form.sections.data')} description={meta.data?.catalog_available ? t('form.data_catalog_hint') : t('form.data_manual_hint')}>
              <div className="flex flex-wrap gap-2">
                <Button type="button" variant="secondary" icon={<Database aria-hidden />} disabled={!meta.data?.catalog_available} onClick={() => setPickerOpen(true)}>
                  {t('elements.pick')}
                </Button>
                <Button type="button" variant="secondary" icon={<Plus aria-hidden />} onClick={() => setManualOpen(true)}>
                  {t('elements.add_manual')}
                </Button>
              </div>
              {!meta.data?.catalog_available && <p className="text-sm text-fg-muted">{t('elements.catalog_unavailable')}</p>}
              {(form.manual.length > 0 || form.catalogIds.length > 0) && (
                <ul className="flex flex-col divide-y divide-line rounded-md border border-line">
                  {form.catalogIds.map((cid) => (
                    <li key={cid} className="flex items-center gap-3 px-3 py-2 text-sm">
                      <span className="flex-1 truncate font-mono" dir="ltr">
                        {cid}
                      </span>
                      <Badge size="sm" tone="info">
                        {t('basis_label.observed')}
                      </Badge>
                      <IconButton label={t('common.remove')} size="sm" variant="ghost" icon={<Trash2 />} onClick={() => set('catalogIds', form.catalogIds.filter((x) => x !== cid))} />
                    </li>
                  ))}
                  {form.manual.map((m) => {
                    const type = meta.data?.data_types.find((d) => d.key === m.type);
                    return (
                      <li key={`${m.type}-${m.label ?? ''}`} className="flex items-center gap-3 px-3 py-2 text-sm">
                        <span className="flex-1 truncate">{m.label || typeLabel(m.type)}</span>
                        {type && <PdplBadge size="sm" value={type.pdpl as 'personal'} />}
                        <Badge size="sm" variant={m.basis === 'ai_suggested' ? 'provisional' : 'soft'}>
                          {t(`basis_label.${m.basis ?? 'declared'}`)}
                        </Badge>
                        <IconButton label={t('common.remove')} size="sm" variant="ghost" icon={<Trash2 />} onClick={() => set('manual', form.manual.filter((x) => x !== m))} />
                      </li>
                    );
                  })}
                </ul>
              )}
            </Section>
          )}

          <Section title={t('form.sections.recipients')}>
            <SegmentedControl<RecipientsMode>
              label={t('form.recipients')}
              value={form.recipientsMode}
              onChange={(v) => {
                set('recipientsMode', v);
                if (v === 'list' && form.recipients.length === 0) set('recipients', [{ name: '', role: 'processor', country: 'SA' }]);
                setForm((prev) => {
                  const aiSet = new Set(prev.aiSuggested);
                  aiSet.delete('recipients');
                  return { ...prev, aiSuggested: aiSet };
                });
              }}
              options={[
                { value: 'unknown', label: t('form.recipients_unknown') },
                { value: 'none', label: t('form.recipients_none') },
                { value: 'list', label: t('form.recipients_list') },
              ]}
            />
            {form.recipientsMode === 'list' && (
              <div className="flex flex-col gap-3">
                {form.recipients.map((r, i) => (
                  <div key={i} className="grid items-end gap-3 sm:grid-cols-[1fr_12rem_6rem_auto]">
                    <FormField label={t('form.recipient_name')}>
                      <Input value={r.name} onChange={(e) => set('recipients', form.recipients.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
                    </FormField>
                    <FormField label={t('form.recipient_role')}>
                      <Select value={r.role} options={opt('recipient_role', ROLES)} onChange={(e) => set('recipients', form.recipients.map((x, j) => (j === i ? { ...x, role: e.target.value as Recipient['role'] } : x)))} />
                    </FormField>
                    <FormField label={t('form.country')}>
                      <Input dir="ltr" maxLength={2} value={r.country ?? ''} onChange={(e) => set('recipients', form.recipients.map((x, j) => (j === i ? { ...x, country: e.target.value.toUpperCase() } : x)))} />
                    </FormField>
                    <IconButton label={t('common.remove')} variant="ghost" icon={<Trash2 />} onClick={() => set('recipients', form.recipients.filter((_, j) => j !== i))} />
                  </div>
                ))}
                <Button type="button" variant="ghost" size="sm" icon={<Plus aria-hidden />} className="self-start" onClick={() => set('recipients', [...form.recipients, { name: '', role: 'processor', country: 'SA' }])}>
                  {t('form.add_recipient')}
                </Button>
                {submitted && errors.recipients && <p className="text-xs font-medium text-danger-strong">{errors.recipients}</p>}
              </div>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField label={<>{t('form.transfers')}<AiMark show={ai('transfers_outside_ksa')} /></>}>
                <TriSelect value={form.facts.transfers_outside_ksa} onChange={(v) => setFact('transfers_outside_ksa', v)} />
              </FormField>
              <FormField label={t('form.countries')} help={t('form.countries_help')} error={submitted ? errors.countries : undefined}>
                <Input
                  dir="ltr"
                  value={(form.facts.transfer_countries ?? []).join(', ')}
                  onChange={(e) => {
                    const list = splitList(e.target.value.toUpperCase());
                    setFact('transfer_countries', list.length ? list : null);
                  }}
                />
              </FormField>
            </div>
          </Section>

          <Section title={t('form.sections.processing')}>
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField label={<>{t('form.retention')}<AiMark show={ai('retention_period')} /></>} error={submitted ? errors.retention : undefined}>
                <Select
                  value={retentionValue}
                  placeholder={t('tri.unknown')}
                  options={[...RETENTION_PRESETS.map((p) => ({ value: p, label: t(`retention_preset.${p}`) })), { value: 'custom', label: t('retention_preset.custom') }]}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (v === 'custom') {
                      set('retentionCustom', true);
                    } else {
                      set('retentionCustom', false);
                      setFact('retention_period', v || null);
                    }
                  }}
                />
              </FormField>
              {form.retentionCustom && (
                <FormField label={t('form.retention_custom')} help={t('form.retention_help')}>
                  <Input dir="ltr" value={form.facts.retention_period ?? ''} onChange={(e) => setFact('retention_period', e.target.value.trim().toUpperCase().replace('INDEFINITE', 'indefinite') || null)} />
                </FormField>
              )}
              <FormField label={t('form.automated')}>
                <Select value={form.facts.automated_decisions ?? ''} placeholder={t('tri.unknown')} options={opt('automated', AUTOMATED)} onChange={(e) => setFact('automated_decisions', e.target.value || null)} />
              </FormField>
              <FormField label={t('form.access_scope')}>
                <Select value={form.facts.access_scope ?? ''} placeholder={t('tri.unknown')} options={opt('access_scope', ACCESS)} onChange={(e) => setFact('access_scope', e.target.value || null)} />
              </FormField>
              {(
                [
                  ['profiling', 'form.profiling'],
                  ['continuous_monitoring', 'form.monitoring'],
                  ['new_technology', 'form.new_technology'],
                  ['links_datasets_from_different_sources', 'form.linking'],
                  ['serious_harm_likely', 'form.serious_harm'],
                ] as const
              ).map(([key, label]) => (
                <FormField key={key} label={<>{t(label)}<AiMark show={ai(key)} /></>}>
                  <TriSelect value={form.facts[key]} onChange={(v) => setFact(key, v)} />
                </FormField>
              ))}
            </div>
            <FormField label={t('form.measures')} optional help={t('form.measures_help')}>
              <Textarea rows={3} value={form.measures} onChange={(e) => set('measures', e.target.value)} />
            </FormField>
          </Section>

          <div className="flex justify-end gap-2">
            <Link to={editing ? `/m/risk/activities/${id}` : '/m/risk/activities'} className={buttonClasses({ variant: 'secondary' })}>
              {t('common.cancel')}
            </Link>
            <Button type="submit" loading={pending}>
              {editing ? t('form.save') : t('form.create')}
            </Button>
          </div>
        </div>

        <aside className="flex flex-col gap-6">
          <Card className="xl:sticky xl:top-20">
            <CardHeader icon={<Wand2 />} title={t('form.ai.title')} description={t('form.ai.description')} />
            <CardBody className="flex flex-col gap-3">
              <Textarea rows={6} value={aiText} placeholder={t('form.ai.placeholder')} onChange={(e) => setAiText(e.target.value)} aria-label={t('form.ai.title')} />
              <Button type="button" variant="subtle" icon={<Sparkles aria-hidden className="text-ai" />} disabled={aiText.trim().length < 3} loading={extract.isPending} onClick={runExtract}>
                {t('form.ai.run')}
              </Button>
              {suggestions && (
                <div className="flex flex-col gap-3 border-t border-line pt-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge size="sm" tone="ai" variant="provisional" icon={<Sparkles aria-hidden />}>
                      {suggestions.model ? t('ai.by_model', { model: suggestions.model }) : t(`form.ai.engine.${suggestions.engine}`)}
                    </Badge>
                  </div>
                  {suggestions.fallback_reason && (
                    <p className="text-xs text-fg-subtle">{t('ai.fallback', { reason: t(`ai.reasons.${suggestions.fallback_reason}`, { defaultValue: suggestions.fallback_reason }) })}</p>
                  )}
                  {suggestions.facts.length === 0 && suggestions.data_types.length === 0 && <p className="text-sm text-fg-muted">{t('form.ai.nothing')}</p>}
                  {suggestions.facts.map((s) => (
                    <Checkbox
                      key={s.path}
                      checked={accepted.has(`fact:${s.path}`)}
                      onCheckedChange={(v) =>
                        setAccepted((prev) => {
                          const next = new Set(prev);
                          if (v === true) next.add(`fact:${s.path}`);
                          else next.delete(`fact:${s.path}`);
                          return next;
                        })
                      }
                      label={`${f.l10n(meta.data?.fact_labels[s.path]) || s.path}: ${suggestedValue(s.value)}`}
                      description={s.evidence ? t('form.ai.evidence', { evidence: s.evidence }) : t('ai.no_quote')}
                    />
                  ))}
                  {!editing && suggestions.data_types.map((d) => (
                    <Checkbox
                      key={d.type}
                      checked={accepted.has(`type:${d.type}`)}
                      onCheckedChange={(v) =>
                        setAccepted((prev) => {
                          const next = new Set(prev);
                          if (v === true) next.add(`type:${d.type}`);
                          else next.delete(`type:${d.type}`);
                          return next;
                        })
                      }
                      label={t('form.ai.data_type', { type: typeLabel(d.type) })}
                      description={d.evidence ? t('form.ai.evidence', { evidence: d.evidence }) : t('ai.no_quote')}
                    />
                  ))}
                  {!editing && suggestions.data_types.length > 0 && <p className="text-xs text-warning-strong">{t('ai.list_complete')}</p>}
                  {(suggestions.dropped?.length ?? 0) > 0 && (
                    <p className="text-xs text-fg-muted">{t('ai.dropped', { count: suggestions.dropped?.length ?? 0 })}</p>
                  )}
                  {suggestions.missing.length > 0 && (
                    <p className="text-xs text-fg-muted">
                      {t('form.ai.missing', { fields: f.list(suggestions.missing.map((p) => f.l10n(meta.data?.fact_labels[p]) || p)) })}
                    </p>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <Button type="button" size="sm" disabled={accepted.size === 0 || (editing && suggestions.facts.length === 0)} onClick={applySuggestions}>
                      {t('form.ai.apply')}
                    </Button>
                    <Button type="button" size="sm" variant="ghost" onClick={() => setSuggestions(null)}>
                      {t('ai.discard')}
                    </Button>
                  </div>
                  <p className="text-xs text-fg-subtle">{t('form.ai.confirm_note')}</p>
                </div>
              )}
            </CardBody>
          </Card>
        </aside>
      </form>

      <CatalogPicker
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        exclude={form.catalogIds}
        onAdd={(ids) => {
          set('catalogIds', [...form.catalogIds, ...ids]);
          setPickerOpen(false);
        }}
      />
      <ManualElementDialog
        open={manualOpen}
        onOpenChange={setManualOpen}
        onAdd={(item) => {
          set('manual', [...form.manual, { ...item, basis: 'declared' }]);
          setManualOpen(false);
        }}
      />
    </div>
  );
}
