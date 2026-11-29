import type { ReactNode } from 'react';
import { ArrowLeftRight, Fingerprint, KeyRound, Network, Table2, Unlink } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { GraphLegend, SwatchBox, SwatchLine } from '@/components/graph/GraphLegend';
import { LevelPips, cn } from '@/components/ui';
import type { DataMap } from '../../types';
import { tableLabel } from './mapModel';

function Tile({ icon, label, children, className }: { icon: ReactNode; label: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-1 rounded-lg border border-line bg-surface px-3 py-2', className)}>
      <span className="flex items-center gap-1.5 text-xs text-fg-muted [&_svg]:size-3.5">
        {icon}
        {label}
      </span>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

const chip = 'inline-flex max-w-full items-center gap-1 rounded-sm border border-line bg-surface-2 px-1.5 py-0.5 text-xs text-fg hover:border-primary-line hover:bg-primary-soft';

/** The headline facts of the map, each one a shortcut into the canvas. */
export function MapInsights({
  map,
  spotlight,
  onFocus,
  onSpotlight,
  onTrace,
}: {
  map: DataMap;
  spotlight: string | null;
  onFocus: (tableId: string) => void;
  onSpotlight: (key: 'isolated' | 'no_pk' | null) => void;
  onTrace: (columnId: string) => void;
}) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const ins = map.insights;
  const names = new Map(map.nodes.map((n) => [n.id, tableLabel(n)] as const));
  const most = ins.most_linkable;
  const mostColumn = most ? map.columns.find((c) => c.id === most.column_id) : undefined;
  const toggle = (key: 'isolated' | 'no_pk') => onSpotlight(spotlight === key ? null : key);
  return (
    <section aria-label={t('map.insights_label')} className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
      <Tile icon={<Table2 aria-hidden />} label={t('map.ins_tables')}>
        <p className="num text-lg font-semibold text-fg">{f.number(ins.tables)}</p>
      </Tile>
      <Tile icon={<ArrowLeftRight aria-hidden />} label={t('map.ins_relationships')}>
        <p className="num flex flex-wrap items-baseline gap-x-3 text-sm text-fg-muted">
          <span className="whitespace-nowrap">
            <span className="text-lg font-semibold text-fg">{f.number(ins.declared)}</span> {t('map.ins_declared')}
          </span>
          <span className="whitespace-nowrap">
            <span className="text-lg font-semibold text-fg">{f.number(ins.inferred)}</span> {t('map.ins_inferred')}
          </span>
        </p>
      </Tile>
      <Tile icon={<Network aria-hidden />} label={t('map.ins_hubs')}>
        {ins.hubs.length ? (
          <span className="flex flex-wrap gap-1">
            {ins.hubs.slice(0, 3).map((h) => (
              <button key={h.table_id} type="button" onClick={() => onFocus(h.table_id)} className={chip} title={t('map.ins_hub_title', { count: h.degree, formatted: f.number(h.degree) })}>
                <span dir="ltr" className="truncate font-mono">
                  {names.get(h.table_id)?.split('.').pop()}
                </span>
                <span className="num text-fg-muted">{f.number(h.degree)}</span>
              </button>
            ))}
          </span>
        ) : (
          <p className="text-sm text-fg-muted">—</p>
        )}
      </Tile>
      <Tile icon={<Unlink aria-hidden />} label={t('map.ins_isolated')}>
        <button type="button" aria-pressed={spotlight === 'isolated'} disabled={!ins.isolated.length} onClick={() => toggle('isolated')} className={cn(chip, 'disabled:opacity-50', spotlight === 'isolated' && 'border-primary bg-primary-soft')}>
          <span className="num font-semibold">{f.number(ins.isolated.length)}</span>
          <span className="text-fg-muted">· {t('map.ins_show')}</span>
        </button>
      </Tile>
      <Tile icon={<KeyRound aria-hidden />} label={t('map.ins_no_pk')}>
        <button type="button" aria-pressed={spotlight === 'no_pk'} disabled={!ins.personal_without_pk.length} onClick={() => toggle('no_pk')} className={cn(chip, 'disabled:opacity-50', spotlight === 'no_pk' && 'border-primary bg-primary-soft')}>
          <span className="num font-semibold">{f.number(ins.personal_without_pk.length)}</span>
          <span className="text-fg-muted">· {t('map.ins_show')}</span>
        </button>
      </Tile>
      <Tile icon={<Fingerprint aria-hidden />} label={t('map.ins_most_linkable')}>
        {most && mostColumn ? (
          <button type="button" onClick={() => onTrace(most.column_id)} className={cn(chip, 'flex-col items-start')}>
            <span dir="ltr" className="max-w-full truncate font-mono">
              {names.get(most.table_id)}.{mostColumn.name}
            </span>
            <span className="num text-2xs text-fg-muted">
              {t('map.ins_most_linkable_value', {
                tables: f.number(most.totals.direct.tables + most.totals.value_match.tables),
                personal: f.number(most.totals.direct.personal + most.totals.value_match.personal),
              })}
            </span>
          </button>
        ) : (
          <p className="text-sm text-fg-muted">—</p>
        )}
      </Tile>
    </section>
  );
}

/** Legend and the short "how to read this map" note. */
export function MapLegend() {
  const { t } = useTranslation('discovery');
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h2 className="mb-1 text-sm font-semibold text-fg">{t('map.howto_title')}</h2>
        <ul className="flex list-disc flex-col gap-1 ps-5 text-sm text-fg-muted">
          {(t('map.howto', { returnObjects: true }) as string[]).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </div>
      <GraphLegend
        sections={[
          {
            key: 'pdpl',
            title: t('map.legend_pdpl'),
            items: [
              { key: 'sensitive', swatch: <SwatchBox className="bg-sev3" />, label: t('labels:pdpl.sensitive') },
              { key: 'personal', swatch: <SwatchBox className="bg-info" />, label: t('labels:pdpl.personal') },
              { key: 'non_personal', swatch: <SwatchBox className="bg-neutral" />, label: t('labels:pdpl.non_personal') },
            ],
          },
          {
            key: 'ndmo',
            title: t('map.legend_ndmo'),
            items: (['public', 'confidential', 'secret', 'top_secret'] as const).map((level, i) => ({
              key: level,
              swatch: <LevelPips level={i + 1} max={4} className={['text-neutral', 'text-sev1', 'text-sev2', 'text-sev3'][i]} />,
              label: t(`labels:ndmo.${level}`),
            })),
          },
          {
            key: 'edges',
            title: t('map.legend_edges'),
            items: [
              { key: 'declared', swatch: <SwatchLine />, label: t('map.legend_declared') },
              { key: 'inferred', swatch: <SwatchLine dashed />, label: t('map.legend_inferred') },
              { key: 'card', swatch: <KeyRound className="size-3 text-warning" />, label: t('map.legend_no_pk') },
            ],
          },
          {
            key: 'trace',
            title: t('map.legend_trace'),
            items: [
              { key: 'direct', swatch: <SwatchBox className="bg-sev3" />, label: t('map.legend_tier_direct') },
              { key: 'value', swatch: <SwatchBox className="border border-dashed border-warning bg-warning-soft" />, label: t('map.legend_tier_value') },
              { key: 'indirect', swatch: <SwatchBox className="bg-info" />, label: t('map.legend_tier_indirect') },
            ],
          },
        ]}
      />
    </div>
  );
}
