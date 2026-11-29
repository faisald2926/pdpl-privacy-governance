import { useEffect, useState } from 'react';
import { Database, Search } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import {
  Badge,
  Button,
  Checkbox,
  Dialog,
  Drawer,
  EmptyState,
  FormField,
  Input,
  NdmoBadge,
  PdplBadge,
  Select,
  Skeleton,
} from '@/components/ui';
import { useCatalogElements, useRiskMeta, type ManualElementIn } from '../api';

/** Element picker over `catalog.query`: classifications are carried in and marked observed. */
export function CatalogPicker({
  open,
  onOpenChange,
  onAdd,
  exclude = [],
  pending = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAdd: (ids: string[]) => void;
  exclude?: string[];
  pending?: boolean;
}) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const [q, setQ] = useState('');
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const catalog = useCatalogElements(q, open);
  const meta = useRiskMeta();

  useEffect(() => {
    if (open) setChosen(new Set());
  }, [open]);

  const items = (catalog.data?.items ?? []).filter((e) => !exclude.includes(e.id));
  const typeLabel = (key: string | null) => f.l10n(meta.data?.data_types.find((d) => d.key === key)?.label) || key || '';

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      size="lg"
      title={t('elements.picker.title')}
      description={t('elements.picker.description')}
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            {t('common.cancel')}
          </Button>
          <Button disabled={chosen.size === 0} loading={pending} onClick={() => onAdd([...chosen])}>
            {t('elements.picker.add', { count: chosen.size, formatted: f.number(chosen.size) })}
          </Button>
        </>
      }
    >
      <Input
        leading={<Search aria-hidden className="size-4" />}
        placeholder={t('elements.picker.search')}
        aria-label={t('elements.picker.search')}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        className="mb-4"
      />
      {catalog.isLoading ? (
        <div className="flex flex-col gap-2">
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-12" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <EmptyState compact icon={<Database />} title={t('elements.picker.empty')} />
      ) : (
        <ul className="flex flex-col divide-y divide-line rounded-md border border-line">
          {items.map((e) => (
            <li key={e.id} className="flex items-start gap-3 px-3 py-2.5">
              <Checkbox
                checked={chosen.has(e.id)}
                onCheckedChange={(v) =>
                  setChosen((prev) => {
                    const next = new Set(prev);
                    if (v === true) next.add(e.id);
                    else next.delete(e.id);
                    return next;
                  })
                }
                aria-label={`${e.table}.${e.column}`}
              />
              <div className="min-w-0 flex-1">
                <p className="truncate font-mono text-sm text-fg" dir="ltr">
                  {e.system}.{e.table}.{e.column}
                </p>
                <p className="text-xs text-fg-muted">{typeLabel(e.type_key)}</p>
              </div>
              <div className="flex shrink-0 flex-wrap items-center justify-end gap-1">
                <PdplBadge value={e.pdpl_category} size="sm" />
                <NdmoBadge value={e.ndmo_level} size="sm" />
                {e.special_flags.map((flag) => (
                  <Badge key={flag} size="sm" tone="sev2" variant="outline">
                    {f.l10n(meta.data?.flags[flag]) || flag}
                  </Badge>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Drawer>
  );
}

/** Degraded mode (or data outside the catalog): one data category entered by hand, declared. */
export function ManualElementDialog({
  open,
  onOpenChange,
  onAdd,
  pending = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAdd: (item: ManualElementIn) => void;
  pending?: boolean;
}) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const meta = useRiskMeta();
  const [type, setType] = useState('');
  const [label, setLabel] = useState('');
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    if (open) {
      setType('');
      setLabel('');
      setSubmitted(false);
    }
  }, [open]);

  const types = (meta.data?.data_types ?? []).filter((d) => d.pdpl !== 'non_personal' || d.key === 'unknown');
  const selected = meta.data?.data_types.find((d) => d.key === type);
  const options = types.map((d) => ({
    value: d.key,
    label: `${f.l10n(meta.data?.domains[d.domain]) || d.domain} — ${f.l10n(d.label)}`,
  }));

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t('elements.manual.title')}
      description={t('elements.manual.description')}
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            {t('common.cancel')}
          </Button>
          <Button
            loading={pending}
            onClick={() => {
              setSubmitted(true);
              if (type) onAdd({ type, label: label.trim() || undefined });
            }}
          >
            {t('elements.manual.add')}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <FormField label={t('elements.manual.type')} required error={submitted && !type ? t('form.required') : undefined}>
          <Select options={options} placeholder={t('elements.manual.choose')} value={type} onChange={(e) => setType(e.target.value)} />
        </FormField>
        {selected && (
          <div className="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
            {t('elements.manual.defaults')}
            <PdplBadge value={selected.pdpl as 'personal'} size="sm" />
            {selected.flags.map((flag) => (
              <Badge key={flag} size="sm" tone="sev2" variant="outline">
                {f.l10n(meta.data?.flags[flag]) || flag}
              </Badge>
            ))}
          </div>
        )}
        <FormField label={t('elements.manual.label')} optional help={t('elements.manual.label_help')}>
          <Input value={label} onChange={(e) => setLabel(e.target.value)} />
        </FormField>
      </div>
    </Dialog>
  );
}
