import { useState, type FormEvent, type ReactNode } from 'react';
import { Database, FileSpreadsheet, PlugZap } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button, Checkbox, FormField, Input, SegmentedControl, Select, Textarea } from '@/components/ui';
import { useTaxonomy, useTestConnection } from '../api';
import { useErrorText } from '../lib/text';
import { connectionFrom, type SourceFormValues } from '../lib/sourceForm';
import type { ConnectionCheck, Environment, SourceKind, SslMode } from '../types';
import { ConnectionCheckResult } from './ConnectionCheckResult';

const ENVIRONMENTS: Environment[] = ['production', 'staging', 'development', 'test', 'other'];
const ENGINES: SourceKind[] = ['postgresql', 'mysql', 'mssql', 'oracle'];
const SSL: SslMode[] = ['prefer', 'require', 'verify-ca', 'verify-full', 'disable', 'allow'];
const DEFAULT_PORTS: Record<string, string> = { postgresql: '5432', mysql: '3306', mssql: '1433', oracle: '1521' };

function Group({ title, children }: { title: ReactNode; children: ReactNode }) {
  return (
    <fieldset className="flex flex-col gap-4 rounded-xl border border-line bg-surface p-5">
      <legend className="px-1 text-md font-semibold text-fg">{title}</legend>
      {children}
    </fieldset>
  );
}

export interface SourceFormProps {
  initial: SourceFormValues;
  mode: 'create' | 'edit';
  submitting?: boolean;
  submitLabel: string;
  serverError?: string | null;
  onSubmit: (values: SourceFormValues) => void;
  onCancel?: () => void;
}

/** Information-asset register entry: identity, ownership, access limits and a read-only connection. */
export function SourceForm({ initial, mode, submitting, submitLabel, serverError, onSubmit, onCancel }: SourceFormProps) {
  const { t } = useTranslation('discovery');
  const taxonomy = useTaxonomy();
  const testConnection = useTestConnection();
  const errorText = useErrorText();
  const [v, setV] = useState<SourceFormValues>(initial);
  const [errors, setErrors] = useState<Partial<Record<keyof SourceFormValues, string>>>({});
  const [check, setCheck] = useState<ConnectionCheck | null>(null);
  const [testError, setTestError] = useState<string | null>(null);
  const isFile = v.kind === 'file';
  const set = <K extends keyof SourceFormValues>(key: K, value: SourceFormValues[K]) => {
    setV((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => ({ ...prev, [key]: undefined }));
  };

  const validate = (): boolean => {
    const next: typeof errors = {};
    if (v.name.trim().length < 2) next.name = t('form.errors.name');
    if (!isFile) {
      if (!v.host.trim()) next.host = t('form.errors.required');
      if (!v.database.trim()) next.database = t('form.errors.required');
      if (!v.username.trim()) next.username = t('form.errors.required');
      if (v.port && !/^\d{1,5}$/.test(v.port)) next.port = t('form.errors.port');
    }
    const sample = Number(v.sample_size);
    if (!Number.isFinite(sample) || sample < 50 || sample > 5000) next.sample_size = t('form.errors.sample_size');
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (validate()) onSubmit(v);
  };

  const runTest = async () => {
    setCheck(null);
    setTestError(null);
    if (!v.host.trim() || !v.database.trim() || !v.username.trim()) {
      validate();
      return;
    }
    try {
      setCheck(await testConnection.mutateAsync({ kind: v.kind, connection: connectionFrom(v, false) }));
    } catch (err) {
      setTestError(errorText(err));
    }
  };

  const roles = taxonomy.data?.roles ?? ['admin', 'privacy_officer', 'data_steward', 'product_manager', 'auditor'];

  return (
    <form onSubmit={submit} className="flex flex-col gap-6" noValidate>
      {mode === 'create' && (
        <Group title={t('form.kind_title')}>
          <SegmentedControl
            label={t('form.kind_title')}
            value={isFile ? 'file' : 'db'}
            onChange={(value) => set('kind', value === 'file' ? 'file' : 'postgresql')}
            options={[
              { value: 'db', label: t('form.kind_db'), icon: <Database aria-hidden /> },
              { value: 'file', label: t('form.kind_file'), icon: <FileSpreadsheet aria-hidden /> },
            ]}
          />
          {!isFile && (
            <FormField label={t('form.engine')} help={t('form.engine_help')}>
              <Select
                value={v.kind}
                onChange={(e) => set('kind', e.target.value as SourceKind)}
                options={ENGINES.map((k) => ({ value: k, label: k === 'postgresql' ? t(`kinds.${k}`) : t('form.needs_driver', { name: t(`kinds.${k}`) }) }))}
              />
            </FormField>
          )}
          {isFile && <p className="text-sm text-fg-muted">{t('form.file_help')}</p>}
        </Group>
      )}

      <Group title={t('form.asset_title')}>
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label={t('form.name')} required error={errors.name}>
            <Input value={v.name} onChange={(e) => set('name', e.target.value)} maxLength={120} />
          </FormField>
          <FormField label={t('form.owner')} help={t('form.owner_help')}>
            <Input value={v.owner} onChange={(e) => set('owner', e.target.value)} maxLength={160} />
          </FormField>
          <FormField label={t('form.environment')}>
            <Select
              value={v.environment}
              onChange={(e) => set('environment', e.target.value as Environment)}
              options={ENVIRONMENTS.map((x) => ({ value: x, label: t(`environments.${x}`) }))}
            />
          </FormField>
          <FormField label={t('form.sample_size')} help={t('form.sample_size_help')} error={errors.sample_size}>
            <Input type="number" min={50} max={5000} step={50} value={v.sample_size} onChange={(e) => set('sample_size', e.target.value)} />
          </FormField>
        </div>
        <FormField label={t('form.description')} help={t('form.description_help')}>
          <Textarea value={v.business_description} onChange={(e) => set('business_description', e.target.value)} rows={3} maxLength={4000} />
        </FormField>
        <FormField label={t('form.access_limits')} help={t('form.access_limits_help')}>
          <Textarea value={v.access_limits} onChange={(e) => set('access_limits', e.target.value)} rows={2} maxLength={4000} />
        </FormField>
        <fieldset>
          <legend className="text-sm font-medium text-fg">{t('form.visible_to')}</legend>
          <p className="mb-2 text-xs text-fg-muted">{t('form.visible_to_help')}</p>
          <div className="grid gap-2 sm:grid-cols-3">
            {roles.map((role) => (
              <Checkbox
                key={role}
                checked={v.visible_to_roles.includes(role)}
                onCheckedChange={(checked) =>
                  set('visible_to_roles', checked === true ? [...v.visible_to_roles, role] : v.visible_to_roles.filter((r) => r !== role))
                }
                label={t(`common:roles.${role}`, { defaultValue: role })}
              />
            ))}
          </div>
        </fieldset>
      </Group>

      {!isFile && (
        <Group title={t('form.connection_title')}>
          <p className="text-sm text-fg-muted">{t('form.connection_help')}</p>
          <div className="grid gap-4 sm:grid-cols-[1fr_8rem]">
            <FormField label={t('form.host')} required error={errors.host}>
              <Input dir="ltr" value={v.host} onChange={(e) => set('host', e.target.value)} autoComplete="off" />
            </FormField>
            <FormField label={t('form.port')} error={errors.port}>
              <Input dir="ltr" inputMode="numeric" value={v.port} placeholder={DEFAULT_PORTS[v.kind]} onChange={(e) => set('port', e.target.value)} />
            </FormField>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label={t('form.database')} required error={errors.database}>
              <Input dir="ltr" value={v.database} onChange={(e) => set('database', e.target.value)} autoComplete="off" />
            </FormField>
            <FormField label={t('form.schemas')} help={t('form.schemas_help')}>
              <Input dir="ltr" value={v.schemas} onChange={(e) => set('schemas', e.target.value)} placeholder="public, crm" />
            </FormField>
            <FormField label={t('form.username')} required error={errors.username}>
              <Input dir="ltr" value={v.username} onChange={(e) => set('username', e.target.value)} autoComplete="off" />
            </FormField>
            <FormField label={t('form.password')} help={mode === 'edit' ? t('form.password_keep') : t('form.password_help')}>
              <Input dir="ltr" type="password" value={v.password} onChange={(e) => set('password', e.target.value)} autoComplete="new-password" />
            </FormField>
            <FormField label={t('form.sslmode')}>
              <Select
                value={v.sslmode}
                onChange={(e) => set('sslmode', e.target.value as SslMode | '')}
                placeholder={t('form.sslmode_default')}
                options={SSL.map((s) => ({ value: s, label: s }))}
              />
            </FormField>
          </div>
          {mode === 'create' && (
            <div className="flex flex-col gap-3">
              <div>
                <Button variant="secondary" icon={<PlugZap aria-hidden />} onClick={runTest} loading={testConnection.isPending}>
                  {t('actions.test_connection')}
                </Button>
              </div>
              {check && <ConnectionCheckResult check={check} />}
              {testError && <p className="text-sm text-danger-strong">{testError}</p>}
            </div>
          )}
        </Group>
      )}

      {serverError && <p className="text-sm font-medium text-danger-strong">{serverError}</p>}
      <div className="flex items-center justify-end gap-2">
        {onCancel && (
          <Button variant="secondary" onClick={onCancel}>
            {t('actions.cancel')}
          </Button>
        )}
        <Button type="submit" loading={submitting}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
