import { useEffect, useState, type FormEvent } from 'react';
import { Cpu, Save } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAiStatus, useAiTasks } from '@/app/api/hooks';
import type { PlatformSettings } from '@/app/api/types';
import { useFormat } from '@/app/i18n/format';
import { useModuleName, useResolvedModules } from '@/app/useModules';
import { Badge, Banner, Button, Card, CardBody, CardFooter, CardHeader, EmptyState, FormField, Input, PageHeader, Select, Skeleton, toast } from '@/components/ui';
import { useSaveSettings, useSettings } from './api';

export default function SettingsPage() {
  const { t } = useTranslation('admin');
  const f = useFormat();
  const settings = useSettings();
  const ai = useAiStatus();
  const tasks = useAiTasks();
  const save = useSaveSettings();
  const { modules } = useResolvedModules();
  const moduleName = useModuleName();
  const [form, setForm] = useState<PlatformSettings | null>(null);
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    if (settings.data) setForm(structuredClone(settings.data));
  }, [settings.data]);

  if (settings.isPending || !form) {
    return (
      <div>
        <PageHeader title={t('settings.title')} description={t('settings.description')} />
        {settings.isError ? <Banner tone="danger">{t('settings.load_error')}</Banner> : <Skeleton className="h-96 w-full rounded-xl" />}
      </div>
    );
  }

  const models = ai.data?.models_available ?? [];
  const modelOptions = models.map((m) => ({
    value: m.name,
    label: [m.name, m.parameter_size, m.quantization].filter(Boolean).join('  '),
  }));
  const dirty = JSON.stringify(form) !== JSON.stringify(settings.data);
  const errors = {
    baseUrl: !/^https?:\/\/[^\s]+$/.test(form.ai.base_url) ? t('settings.errors.url') : undefined,
    timeout: !(form.ai.timeout_s >= 1 && form.ai.timeout_s <= 600) ? t('settings.errors.range', { min: 1, max: 600 }) : undefined,
    samples: !(form.retention.samples_days >= 1 && form.retention.samples_days <= 3650) ? t('settings.errors.range', { min: 1, max: 3650 }) : undefined,
    audit: !(form.retention.audit_days >= 30 && form.retention.audit_days <= 7300) ? t('settings.errors.range', { min: 30, max: 7300 }) : undefined,
    notes: !(form.retention.notes_days >= 30 && form.retention.notes_days <= 36500) ? t('settings.errors.range', { min: 30, max: 36500 }) : undefined,
    notesDeleted: !(form.retention.notes_deleted_days >= 1 && form.retention.notes_deleted_days <= 3650)
      ? t('settings.errors.range', { min: 1, max: 3650 })
      : undefined,
  };
  const valid = Object.values(errors).every((e) => !e);

  const update = (fn: (draft: PlatformSettings) => void) =>
    setForm((prev) => {
      if (!prev) return prev;
      const next = structuredClone(prev);
      fn(next);
      return next;
    });

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (!valid) return;
    save.mutate(form, { onSuccess: () => toast.success(t('settings.saved')) });
  };

  const moduleLabel = (key: string) => {
    const m = modules.find((x) => x.key === key);
    // Core services (e.g. notes) register AI tasks too; they are not modules.
    return m ? moduleName(m) : t(`settings.core_services.${key}`, { defaultValue: key });
  };

  return (
    <form onSubmit={onSubmit} noValidate>
      <PageHeader
        title={t('settings.title')}
        description={t('settings.description')}
        actions={
          <>
            <Button variant="secondary" disabled={!dirty || save.isPending} onClick={() => settings.data && setForm(structuredClone(settings.data))}>
              {t('settings.reset')}
            </Button>
            <Button type="submit" icon={<Save aria-hidden className="size-4" />} disabled={!dirty} loading={save.isPending}>
              {t('common:actions.save')}
            </Button>
          </>
        }
      />

      <div className="grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader
            icon={<Cpu />}
            title={t('settings.ai.title')}
            description={t('settings.ai.description')}
            actions={
              <Badge tone={ai.data?.connected ? 'success' : 'neutral'} dot>
                {ai.data?.connected ? t('settings.ai.connected') : t('settings.ai.not_connected')}
              </Badge>
            }
          />
          <CardBody className="flex flex-col gap-5">
            {ai.data && !ai.data.connected && (
              <Banner tone="info">
                {ai.data.error === 'ai_disabled' ? t('settings.ai.switched_off') : t('settings.ai.rules_only')}
                {ai.data.error && ai.data.error !== 'ai_disabled' && (
                  <span dir="ltr" className="mt-1 block font-mono text-xs opacity-80">
                    {ai.data.error}
                  </span>
                )}
              </Banner>
            )}
            <div className="grid gap-5 sm:grid-cols-[2fr_1fr]">
              <FormField label={t('settings.ai.base_url')} required help={t('settings.ai.base_url_help')} error={submitted ? errors.baseUrl : undefined}>
                <Input dir="ltr" value={form.ai.base_url} onChange={(e) => update((d) => void (d.ai.base_url = e.target.value))} spellCheck={false} />
              </FormField>
              <FormField label={t('settings.ai.timeout')} required error={submitted ? errors.timeout : undefined}>
                <Input
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={600}
                  value={form.ai.timeout_s}
                  onChange={(e) => update((d) => void (d.ai.timeout_s = Number(e.target.value)))}
                  trailing={<span className="pe-2 text-xs">{t('settings.seconds')}</span>}
                />
              </FormField>
            </div>

            <div>
              <h3 className="text-sm font-semibold text-fg">{t('settings.ai.models_title')}</h3>
              <p className="mt-0.5 text-sm text-fg-muted">{t('settings.ai.models_help')}</p>
              {tasks.isPending ? (
                <Skeleton className="mt-3 h-24" />
              ) : (tasks.data ?? []).length === 0 ? (
                <EmptyState compact title={t('settings.ai.no_tasks')} description={t('settings.ai.no_tasks_hint')} className="py-6" />
              ) : (
                <ul className="mt-3 divide-y divide-line rounded-lg border border-line">
                  {(tasks.data ?? []).map((task) => {
                    const current = form.ai.models[task.key] ?? '';
                    const missing = current && !models.some((m) => m.name === current);
                    return (
                      <li key={task.key} className="grid items-center gap-3 px-4 py-3 sm:grid-cols-[1fr_minmax(14rem,20rem)]">
                        <div className="min-w-0">
                          <p className="text-base text-fg">{f.l10n(task.name) || task.key}</p>
                          <p className="text-xs text-fg-muted">
                            {moduleLabel(task.module)}
                            <span dir="ltr" className="ms-2 text-fg-subtle">
                              {task.key}
                            </span>
                          </p>
                        </div>
                        <Select
                          aria-label={t('settings.ai.model_for', { task: f.l10n(task.name) || task.key })}
                          value={current}
                          onChange={(e) =>
                            update((d) => {
                              // "Default" removes the task from the map, so it runs on its own default model.
                              const { [task.key]: _removed, ...rest } = d.ai.models;
                              d.ai.models = e.target.value ? { ...rest, [task.key]: e.target.value } : rest;
                            })
                          }
                          placeholder={t('settings.ai.default_option', { model: task.default_model })}
                          options={[...(missing ? [{ value: current, label: t('settings.ai.unavailable_model', { name: current }) }] : []), ...modelOptions]}
                        />
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </CardBody>
        </Card>

        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader title={t('settings.retention.title')} description={t('settings.retention.description')} />
            <CardBody className="flex flex-col gap-5">
              <FormField label={t('settings.retention.samples')} required help={t('settings.retention.samples_help')} error={submitted ? errors.samples : undefined}>
                <Input
                  type="number"
                  inputMode="numeric"
                  min={1}
                  value={form.retention.samples_days}
                  onChange={(e) => update((d) => void (d.retention.samples_days = Number(e.target.value)))}
                  trailing={<span className="pe-2 text-xs">{t('settings.days')}</span>}
                />
              </FormField>
              <FormField label={t('settings.retention.audit')} required help={t('settings.retention.audit_help')} error={submitted ? errors.audit : undefined}>
                <Input
                  type="number"
                  inputMode="numeric"
                  min={30}
                  value={form.retention.audit_days}
                  onChange={(e) => update((d) => void (d.retention.audit_days = Number(e.target.value)))}
                  trailing={<span className="pe-2 text-xs">{t('settings.days')}</span>}
                />
              </FormField>
              <FormField label={t('settings.retention.notes')} required help={t('settings.retention.notes_help')} error={submitted ? errors.notes : undefined}>
                <Input
                  type="number"
                  inputMode="numeric"
                  min={30}
                  value={form.retention.notes_days}
                  onChange={(e) => update((d) => void (d.retention.notes_days = Number(e.target.value)))}
                  trailing={<span className="pe-2 text-xs">{t('settings.days')}</span>}
                />
              </FormField>
              <FormField
                label={t('settings.retention.notes_deleted')}
                required
                help={t('settings.retention.notes_deleted_help')}
                error={submitted ? errors.notesDeleted : undefined}
              >
                <Input
                  type="number"
                  inputMode="numeric"
                  min={1}
                  value={form.retention.notes_deleted_days}
                  onChange={(e) => update((d) => void (d.retention.notes_deleted_days = Number(e.target.value)))}
                  trailing={<span className="pe-2 text-xs">{t('settings.days')}</span>}
                />
              </FormField>
            </CardBody>
          </Card>
          <Card>
            <CardHeader title={t('settings.locale.title')} />
            <CardBody>
              <FormField label={t('settings.locale.default')} help={t('settings.locale.help')}>
                <Select
                  value={form.locale_default}
                  onChange={(e) => update((d) => void (d.locale_default = e.target.value === 'en' ? 'en' : 'ar'))}
                  options={[
                    { value: 'ar', label: 'العربية' },
                    { value: 'en', label: 'English' },
                  ]}
                />
              </FormField>
            </CardBody>
            <CardFooter>
              <p className="text-xs text-fg-muted">{t('settings.saved_note')}</p>
            </CardFooter>
          </Card>
        </div>
      </div>
    </form>
  );
}
