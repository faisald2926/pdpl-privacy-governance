import { Bot, Cpu } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { Badge, Card, CardBody, CardHeader, KeyValueList, SegmentedControl, Skeleton, Switch, toast } from '@/components/ui';
import { useAiStatus, useUpdateAiSettings } from '../api';
import { useErrorText } from '../lib/text';
import type { AiSettings } from '../types';

/** The local model behind Discovery: connection, active model, calibration and how it is invoked. */
export function AiStatusCard() {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const { can } = useAuth();
  const status = useAiStatus();
  const update = useUpdateAiSettings();
  const errorText = useErrorText();
  const canEdit = can('discovery.manage_sources');

  const save = async (patch: Partial<AiSettings>) => {
    if (!status.data) return;
    try {
      await update.mutateAsync({ ...status.data.settings, ...patch });
      toast.success(t('ai.saved'));
    } catch (err) {
      toast.error(errorText(err));
    }
  };

  const data = status.data;
  return (
    <Card>
      <CardHeader
        icon={<Bot />}
        title={t('ai.title')}
        description={t('ai.description')}
        actions={
          data ? (
            <Badge tone={data.connected ? 'success' : 'neutral'} variant="soft">
              {data.connected ? t('ai.connected') : t('ai.not_connected')}
            </Badge>
          ) : null
        }
      />
      <CardBody className="flex flex-col gap-4">
        {status.isPending || !data ? (
          <Skeleton className="h-28" />
        ) : (
          <>
            <KeyValueList
              items={[
                {
                  key: 'model',
                  label: t('ai.model'),
                  value: (
                    <span className="inline-flex items-center gap-1.5">
                      <Cpu aria-hidden className="size-3.5 text-fg-muted" />
                      <code dir="ltr">{data.model}</code>
                    </span>
                  ),
                },
                {
                  key: 'state',
                  label: t('ai.state'),
                  value: data.connected ? t('ai.state_on') : t('ai.state_off', { reason: t(`ai_errors.${data.reason ?? 'ai_unreachable'}`) }),
                },
                {
                  key: 'calibration',
                  label: t('ai.calibration'),
                  value: data.calibrated_for
                    ? data.calibrated_for === 'rules'
                      ? t('ai.calibrated_rules')
                      : t('ai.calibrated_for', { model: data.calibrated_for })
                    : t('ai.uncalibrated'),
                },
                { key: 'strength', label: t('ai.strength'), value: <span className="num">{f.percent(data.strength)}</span> },
                {
                  key: 'fitted',
                  label: t('ai.fitted_models'),
                  value: data.fitted_models.length ? (
                    <span className="flex flex-wrap gap-1">
                      {data.fitted_models.map((m) => (
                        <Badge key={m} size="sm" tone="neutral" variant="outline">
                          <span dir="ltr">{m}</span>
                        </Badge>
                      ))}
                    </span>
                  ) : (
                    '—'
                  ),
                },
              ]}
            />
            <div className="flex flex-col gap-3 border-t border-line pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-medium text-fg">{t('ai.invocation')}</p>
                  <p className="text-xs text-fg-muted">{t(`ai.invocation_help_${data.settings.invocation}`)}</p>
                </div>
                <SegmentedControl
                  label={t('ai.invocation')}
                  value={data.settings.invocation}
                  onChange={(v) => canEdit && void save({ invocation: v })}
                  options={[
                    { value: 'selective', label: t('ai.invocation_selective') },
                    { value: 'all', label: t('ai.invocation_all') },
                  ]}
                />
              </div>
              <label className="flex items-center justify-between gap-3">
                <span>
                  <span className="block text-sm font-medium text-fg">{t('ai.describe_domains')}</span>
                  <span className="block text-xs text-fg-muted">{t('ai.describe_domains_help')}</span>
                </span>
                <Switch
                  checked={data.settings.describe_domains}
                  disabled={!canEdit || update.isPending}
                  onCheckedChange={(v) => void save({ describe_domains: v })}
                  aria-label={t('ai.describe_domains')}
                />
              </label>
              {!canEdit && <p className="text-xs text-fg-subtle">{t('ai.read_only')}</p>}
            </div>
          </>
        )}
      </CardBody>
    </Card>
  );
}
