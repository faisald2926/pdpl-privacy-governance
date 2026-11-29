import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Banner, Button, Checkbox, Dialog, FormField, Select, Textarea, toast } from '@/components/ui';
import { useConfirmColumn, useCorrectColumn, useTaxonomy } from '../api';
import { useErrorText } from '../lib/text';
import type { ColumnDetail, NdmoLevel, PdplCategory } from '../types';

const PDPL: PdplCategory[] = ['non_personal', 'personal', 'sensitive'];
const NDMO: NdmoLevel[] = ['public', 'confidential', 'secret', 'top_secret'];

export function ConfirmColumnDialog({ column, open, onOpenChange }: { column: ColumnDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation('discovery');
  const [note, setNote] = useState('');
  const confirm = useConfirmColumn();
  const errorText = useErrorText();
  useEffect(() => {
    if (open) setNote('');
  }, [open]);
  const submit = async () => {
    try {
      await confirm.mutateAsync({ id: column.id, reason: note.trim() || undefined });
      toast.success(t('review.confirmed_toast'));
      onOpenChange(false);
    } catch (err) {
      toast.error(errorText(err));
    }
  };
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      size="sm"
      title={t('review.confirm_title')}
      description={t('review.confirm_description')}
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            {t('actions.cancel')}
          </Button>
          <Button onClick={submit} loading={confirm.isPending}>
            {t('actions.confirm')}
          </Button>
        </>
      }
    >
      <FormField label={t('review.note')} optional>
        <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={1000} />
      </FormField>
    </Dialog>
  );
}

export function CorrectColumnDialog({ column, open, onOpenChange }: { column: ColumnDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const taxonomy = useTaxonomy();
  const correct = useCorrectColumn();
  const errorText = useErrorText();
  const [typeKey, setTypeKey] = useState(column.type_key);
  const [pdpl, setPdpl] = useState<string>('');
  const [ndmo, setNdmo] = useState<string>('');
  const [flags, setFlags] = useState<string[] | null>(null);
  const [reason, setReason] = useState('');
  const [remember, setRemember] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setTypeKey(column.type_key);
      setPdpl('');
      setNdmo('');
      setFlags(null);
      setReason('');
      setRemember(true);
      setError(null);
    }
  }, [open, column.type_key]);

  const types = useMemo(() => taxonomy.data?.types ?? [], [taxonomy.data]);
  const spec = types.find((x) => x.key === typeKey);
  const effectiveFlags = flags ?? spec?.flags ?? [];
  const typeOptions = useMemo(
    () =>
      [...types]
        .sort((a, b) => f.l10n({ en: a.en, ar: a.ar }).localeCompare(f.l10n({ en: b.en, ar: b.ar })))
        .map((x) => ({ value: x.key, label: f.l10n({ en: x.en, ar: x.ar }) })),
    [types, f],
  );

  const submit = async () => {
    if (reason.trim().length < 3) {
      setError(t('review.reason_required'));
      return;
    }
    try {
      await correct.mutateAsync({
        id: column.id,
        body: {
          type_key: typeKey,
          pdpl_category: (pdpl || null) as PdplCategory | null,
          ndmo_level: (ndmo || null) as NdmoLevel | null,
          special_flags: flags,
          reason: reason.trim(),
          remember,
        },
      });
      toast.success(t('review.corrected_toast'));
      onOpenChange(false);
    } catch (err) {
      toast.error(errorText(err));
    }
  };

  const toggleFlag = (key: string) => {
    const next = new Set(effectiveFlags);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setFlags([...next]);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      size="lg"
      title={t('review.correct_title')}
      description={t('review.correct_description')}
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            {t('actions.cancel')}
          </Button>
          <Button onClick={submit} loading={correct.isPending}>
            {t('actions.save_correction')}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <FormField label={t('review.type')} required>
          <Select
            value={typeKey}
            onChange={(e) => {
              setTypeKey(e.target.value);
              setFlags(null);
            }}
            options={typeOptions}
          />
        </FormField>
        {spec && (
          <p className="text-xs text-fg-muted">
            {t('review.type_defaults', {
              pdpl: t(`labels:pdpl.${spec.pdpl}`),
              ndmo: t(`labels:ndmo.${spec.ndmo}`),
            })}
          </p>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label={t('review.pdpl_override')} optional>
            <Select
              value={pdpl}
              onChange={(e) => setPdpl(e.target.value)}
              placeholder={t('review.use_type_default')}
              options={PDPL.map((p) => ({ value: p, label: t(`labels:pdpl.${p}`) }))}
            />
          </FormField>
          <FormField label={t('review.ndmo_override')} optional>
            <Select
              value={ndmo}
              onChange={(e) => setNdmo(e.target.value)}
              placeholder={t('review.use_type_default')}
              options={NDMO.map((n) => ({ value: n, label: t(`labels:ndmo.${n}`) }))}
            />
          </FormField>
        </div>
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-medium text-fg">{t('review.flags')}</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {(taxonomy.data?.flags ?? []).map((flag) => (
              <Checkbox
                key={flag.key}
                checked={effectiveFlags.includes(flag.key)}
                onCheckedChange={() => toggleFlag(flag.key)}
                label={f.l10n({ en: flag.en, ar: flag.ar })}
              />
            ))}
          </div>
        </fieldset>
        <FormField label={t('review.reason')} required error={error ?? undefined} help={t('review.reason_help')}>
          <Textarea
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setError(null);
            }}
            rows={3}
            maxLength={1000}
          />
        </FormField>
        <Checkbox checked={remember} onCheckedChange={(v) => setRemember(v === true)} label={t('review.remember')} description={t('review.remember_help')} />
        {pdpl && spec && PDPL.indexOf(pdpl as PdplCategory) < PDPL.indexOf(spec.pdpl) && (
          <Banner tone="warning">{t('review.lowering_warning')}</Banner>
        )}
      </div>
    </Dialog>
  );
}
