import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, Save, Settings2, ThumbsDown, ThumbsUp } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { isApiError } from '@/app/apiClient';
import { useAuth } from '@/app/auth/AuthProvider';
import { PERMISSIONS } from '@/app/auth/permissions';
import { useFormat } from '@/app/i18n/format';
import {
  Banner,
  Button,
  Card,
  CardBody,
  CardFooter,
  CardHeader,
  EmptyState,
  FormField,
  Input,
  PageHeader,
  SegmentedControl,
  Skeleton,
  buttonClasses,
  toast,
} from '@/components/ui';
import { useAssistantMeta, useAssistantSettings, useFeedbackSummary, useUpdateAssistantSettings } from '../api';

type RetentionMode = 'platform' | 'custom';

interface Form {
  mode: RetentionMode;
  days: number;
  maxSteps: number;
  budget: number;
}

const LIMITS = { days: [1, 3650], steps: [2, 10], budget: [15, 300] } as const;
const within = (v: number, [min, max]: readonly [number, number]) => Number.isInteger(v) && v >= min && v <= max;

/** Administrators: how long conversations are kept and how far the AI may go per question; ratings. */
export default function AssistantSettingsPage() {
  const { t } = useTranslation('assistant');
  const f = useFormat();
  const { can } = useAuth();
  const meta = useAssistantMeta();
  const settings = useAssistantSettings();
  const feedback = useFeedbackSummary();
  const save = useUpdateAssistantSettings();
  const [form, setForm] = useState<Form | null>(null);
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    if (settings.data && !form) {
      setForm({
        mode: settings.data.retention_days == null ? 'platform' : 'custom',
        days: settings.data.retention_days ?? settings.data.effective_retention_days,
        maxSteps: settings.data.max_steps,
        budget: settings.data.time_budget_s,
      });
    }
  }, [settings.data, form]);

  const errors = form
    ? {
        days:
          form.mode === 'custom' && !within(form.days, LIMITS.days)
            ? t('settings.range', {
                min: f.number(LIMITS.days[0]),
                max: f.number(LIMITS.days[1]),
              })
            : undefined,
        steps: !within(form.maxSteps, LIMITS.steps)
          ? t('settings.range', {
              min: f.number(LIMITS.steps[0]),
              max: f.number(LIMITS.steps[1]),
            })
          : undefined,
        budget: !within(form.budget, LIMITS.budget)
          ? t('settings.range', {
              min: f.number(LIMITS.budget[0]),
              max: f.number(LIMITS.budget[1]),
            })
          : undefined,
      }
    : {};
  const invalid = Object.values(errors).some(Boolean);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (!form || invalid) return;
    save.mutate(
      {
        retention_days: form.mode === 'custom' ? form.days : null,
        max_steps: form.maxSteps,
        time_budget_s: form.budget,
      },
      {
        onSuccess: () => toast.success(t('settings.saved')),
        onError: (err) => toast.error(isApiError(err) ? t('settings.save_failed_code', { code: err.code }) : t('settings.save_failed')),
      },
    );
  };

  const back = (
    <Link to="/m/assistant" className={buttonClasses({ variant: 'secondary', size: 'md' })}>
      <ArrowLeft aria-hidden className="flip-rtl size-4" />
      {t('settings.back')}
    </Link>
  );

  return (
    <div>
      <PageHeader icon={<Settings2 />} title={t('settings.title')} description={t('settings.description')} actions={back} />
      {settings.isError ? (
        <Banner tone="danger" title={t('settings.load_failed')} />
      ) : !form || !settings.data ? (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <Skeleton className="h-96" />
          <Skeleton className="h-64" />
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <form onSubmit={submit} noValidate>
            <Card>
              <CardHeader title={t('settings.limits_title')} description={t('settings.limits_description')} />
              <CardBody className="flex flex-col gap-6">
                <fieldset className="flex flex-col gap-3">
                  <legend className="mb-1 text-sm font-medium text-fg">{t('settings.retention')}</legend>
                  <div className="w-fit max-w-full">
                    <SegmentedControl<RetentionMode>
                      label={t('settings.retention')}
                      value={form.mode}
                      onChange={(mode) => setForm({ ...form, mode })}
                      options={[
                        {
                          value: 'platform',
                          label: t('settings.retention_platform'),
                        },
                        {
                          value: 'custom',
                          label: t('settings.retention_custom'),
                        },
                      ]}
                    />
                  </div>
                  {form.mode === 'platform' ? (
                    <p className="text-sm text-fg-muted">
                      {settings.data.retention_days == null
                        ? t('settings.retention_platform_help', {
                            days: f.number(settings.data.effective_retention_days),
                          })
                        : t('settings.retention_platform_help_generic')}
                    </p>
                  ) : (
                    <FormField
                      label={t('settings.retention_days')}
                      required
                      help={t('settings.retention_days_help')}
                      error={submitted ? errors.days : undefined}
                    >
                      <Input
                        type="number"
                        inputMode="numeric"
                        min={LIMITS.days[0]}
                        max={LIMITS.days[1]}
                        value={form.days}
                        onChange={(e) => setForm({ ...form, days: Number(e.target.value) })}
                        trailing={<span className="pe-2 text-xs">{t('settings.days')}</span>}
                        className="max-w-48"
                      />
                    </FormField>
                  )}
                </fieldset>
                <div className="grid gap-5 sm:grid-cols-2">
                  <FormField label={t('settings.max_steps')} required help={t('settings.max_steps_help')} error={submitted ? errors.steps : undefined}>
                    <Input
                      type="number"
                      inputMode="numeric"
                      min={LIMITS.steps[0]}
                      max={LIMITS.steps[1]}
                      value={form.maxSteps}
                      onChange={(e) => setForm({ ...form, maxSteps: Number(e.target.value) })}
                    />
                  </FormField>
                  <FormField label={t('settings.time_budget')} required help={t('settings.time_budget_help')} error={submitted ? errors.budget : undefined}>
                    <Input
                      type="number"
                      inputMode="numeric"
                      min={LIMITS.budget[0]}
                      max={LIMITS.budget[1]}
                      value={form.budget}
                      onChange={(e) => setForm({ ...form, budget: Number(e.target.value) })}
                      trailing={<span className="pe-2 text-xs">{t('settings.seconds')}</span>}
                    />
                  </FormField>
                </div>
                <div className="rounded-md bg-surface-2 px-3 py-2.5 text-sm text-fg-muted">
                  <p>
                    {t('settings.model_line')}{' '}
                    <span dir="ltr" className="font-mono text-fg">
                      {meta.data?.model ?? '—'}
                    </span>
                  </p>
                  <p className="mt-1">
                    {can(PERMISSIONS.settingsManage) ? (
                      <Link to="/admin/settings" className="text-primary hover:underline">
                        {t('settings.model_where')}
                      </Link>
                    ) : (
                      t('settings.model_where')
                    )}
                  </p>
                </div>
              </CardBody>
              <CardFooter className="justify-end">
                <Button type="submit" icon={<Save aria-hidden />} loading={save.isPending} disabled={submitted && invalid}>
                  {t('settings.save')}
                </Button>
              </CardFooter>
            </Card>
          </form>

          <Card className="h-fit">
            <CardHeader title={t('settings.feedback_title')} description={t('settings.feedback_description')} />
            <CardBody>
              {feedback.isPending ? (
                <Skeleton className="h-24" />
              ) : !feedback.data || feedback.data.total === 0 ? (
                <EmptyState compact title={t('settings.feedback_empty')} className="py-4" />
              ) : (
                <div className="flex flex-col gap-4">
                  <dl className="grid grid-cols-3 gap-2 text-center">
                    {[
                      ['total', feedback.data.total],
                      ['up', feedback.data.up],
                      ['down', feedback.data.down],
                    ].map(([key, value]) => (
                      <div key={key} className="rounded-md bg-surface-2 px-2 py-1.5">
                        <dt className="text-2xs text-fg-muted">{t(`settings.feedback_${key}`)}</dt>
                        <dd className="num text-base font-semibold text-fg">{f.number(Number(value))}</dd>
                      </div>
                    ))}
                  </dl>
                  <ul className="flex flex-col divide-y divide-line text-sm">
                    {feedback.data.by_engine.map((b) => (
                      <li key={`${b.engine}-${b.model}`} className="flex items-center gap-3 py-2">
                        <span className="min-w-0 flex-1 truncate">
                          {b.engine === 'ai' ? t('settings.engine_ai') : t('settings.engine_fallback')}
                          {b.model && (
                            <span dir="ltr" className="ms-1.5 font-mono text-xs text-fg-muted">
                              {b.model}
                            </span>
                          )}
                        </span>
                        <span className="num inline-flex items-center gap-1 text-success-strong">
                          <ThumbsUp aria-hidden className="size-3.5" />
                          {f.number(b.up)}
                          <span className="sr-only">{t('settings.feedback_up')}</span>
                        </span>
                        <span className="num inline-flex items-center gap-1 text-danger-strong">
                          <ThumbsDown aria-hidden className="size-3.5" />
                          {f.number(b.down)}
                          <span className="sr-only">{t('settings.feedback_down')}</span>
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </CardBody>
          </Card>
        </div>
      )}
    </div>
  );
}
