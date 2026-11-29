import { useId, useMemo, useState, type KeyboardEvent } from 'react';
import { Columns3, Search, Table2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Input, cn } from '@/components/ui';
import type { DataMap } from '../../types';
import { searchMap, type SearchHit } from './mapModel';

/** Search box for tables and columns (an ARIA combobox). */
export function MapSearch({
  map,
  value,
  onChange,
  onPick,
  label,
  placeholder,
}: {
  map: DataMap;
  value: string;
  onChange: (value: string) => void;
  onPick: (hit: SearchHit) => void;
  label: string;
  placeholder: string;
}) {
  const { t } = useTranslation('discovery');
  const id = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const hits = useMemo(() => searchMap(map, value), [map, value]);
  const show = open && value.trim().length > 0;
  const pick = (hit: SearchHit | undefined) => {
    if (!hit) return;
    onPick(hit);
    setOpen(false);
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      setOpen(true);
      setActive((i) => Math.min(i + 1, Math.max(hits.length - 1, 0)));
    } else if (e.key === 'ArrowUp') setActive((i) => Math.max(i - 1, 0));
    else if (e.key === 'Enter') pick(hits[active]);
    else if (e.key === 'Escape') setOpen(false);
    else return;
    e.preventDefault();
  };
  return (
    <div className="relative w-full min-w-0 sm:w-72">
      <Input
        role="combobox"
        aria-label={label}
        aria-expanded={show}
        aria-controls={`${id}-list`}
        aria-autocomplete="list"
        aria-activedescendant={show && hits[active] ? `${id}-opt-${active}` : undefined}
        leading={<Search aria-hidden />}
        value={value}
        placeholder={placeholder}
        onChange={(e) => {
          onChange(e.target.value);
          setActive(0);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 120)}
        onKeyDown={onKey}
        className="bg-surface"
      />
      {show && (
        <ul id={`${id}-list`} role="listbox" aria-label={label} className="absolute inset-x-0 top-full z-20 mt-1 max-h-72 overflow-y-auto rounded-lg border border-line bg-surface p-1 shadow-pop">
          {hits.length === 0 ? (
            <li className="px-2 py-1.5 text-sm text-fg-muted">{t('map.search_none')}</li>
          ) : (
            hits.map((hit, i) => (
              <li
                key={`${hit.kind}-${hit.columnId ?? hit.tableId}`}
                id={`${id}-opt-${i}`}
                role="option"
                aria-selected={i === active}
                onMouseDown={(e) => {
                  e.preventDefault();
                  pick(hit);
                }}
                onMouseEnter={() => setActive(i)}
                className={cn('flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm', i === active ? 'bg-primary-soft text-primary-strong' : 'text-fg')}
              >
                {hit.kind === 'table' ? <Table2 aria-hidden className="size-3.5 shrink-0 text-fg-subtle" /> : <Columns3 aria-hidden className="size-3.5 shrink-0 text-fg-subtle" />}
                <span dir="ltr" className="truncate font-mono text-xs">
                  {hit.label}
                </span>
                <span className="ms-auto shrink-0 text-2xs text-fg-subtle">{t(`map.search_${hit.kind}`)}</span>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
