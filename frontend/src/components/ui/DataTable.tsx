import { useMemo, useState, type ReactNode } from 'react';
import { ArrowDown, ArrowUp, ChevronsUpDown, Inbox, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Checkbox } from './Checkbox';
import { cn } from './cn';
import { EmptyState } from './EmptyState';
import { Pagination, type PaginationProps } from './Pagination';
import { Skeleton } from './Skeleton';

export interface Column<T> {
  id: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  sortable?: boolean;
  /** Value used for client-side sorting (defaults to nothing: column not sortable client-side). */
  sortValue?: (row: T) => string | number | boolean | null | undefined;
  align?: 'start' | 'end' | 'center';
  /** Numeric data: tabular figures, end-aligned. */
  numeric?: boolean;
  width?: string;
  /** Hide the column on narrow screens. */
  hideBelow?: 'sm' | 'md' | 'lg';
  className?: string;
}

export type SortState = { id: string; direction: 'asc' | 'desc' } | null;

export interface DataTableProps<T> {
  columns: Column<T>[];
  rows: T[] | undefined;
  getRowId: (row: T) => string;
  /** Accessible table caption (visually hidden). */
  caption: string;
  loading?: boolean;
  /** Rendered instead of rows when there are none. */
  empty?: ReactNode;
  /** Controlled sort. With manualSorting, rows are expected to arrive sorted (server-side). */
  sort?: SortState;
  onSortChange?: (sort: SortState) => void;
  defaultSort?: SortState;
  manualSorting?: boolean;
  selectable?: boolean;
  selectedIds?: ReadonlySet<string>;
  onSelectionChange?: (ids: Set<string>) => void;
  /** Actions shown in the bulk bar while rows are selected. */
  bulkActions?: (selectedIds: string[], clear: () => void) => ReactNode;
  isRowSelectable?: (row: T) => boolean;
  pagination?: PaginationProps;
  /** Scroll container height; the header stays sticky inside it. */
  maxHeight?: string;
  onRowClick?: (row: T) => void;
  rowClassName?: (row: T) => string | undefined;
  dense?: boolean;
  className?: string;
}

const hideClasses = { sm: 'max-sm:hidden', md: 'max-md:hidden', lg: 'max-lg:hidden' };
const alignClasses = { start: 'text-start', end: 'text-end', center: 'text-center' };

function compare(a: unknown, b: unknown): number {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  if (typeof a === 'boolean' && typeof b === 'boolean') return Number(a) - Number(b);
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' });
}

export function DataTable<T>({
  columns,
  rows,
  getRowId,
  caption,
  loading = false,
  empty,
  sort: sortProp,
  onSortChange,
  defaultSort = null,
  manualSorting = false,
  selectable = false,
  selectedIds: selectedProp,
  onSelectionChange,
  bulkActions,
  isRowSelectable,
  pagination,
  maxHeight,
  onRowClick,
  rowClassName,
  dense = false,
  className,
}: DataTableProps<T>) {
  const { t } = useTranslation();
  const f = useFormat();
  const [sortState, setSortState] = useState<SortState>(defaultSort);
  const [selectedState, setSelectedState] = useState<Set<string>>(new Set());
  const sort = sortProp !== undefined ? sortProp : sortState;
  const selected = selectedProp ?? selectedState;

  const setSort = (next: SortState) => {
    if (sortProp === undefined) setSortState(next);
    onSortChange?.(next);
  };
  const setSelected = (next: Set<string>) => {
    if (selectedProp === undefined) setSelectedState(next);
    onSelectionChange?.(next);
  };

  const sortedRows = useMemo(() => {
    if (!rows) return [];
    if (manualSorting || !sort) return rows;
    const col = columns.find((c) => c.id === sort.id);
    if (!col?.sortValue) return rows;
    const getValue = col.sortValue;
    const out = [...rows].sort((a, b) => compare(getValue(a), getValue(b)));
    return sort.direction === 'desc' ? out.reverse() : out;
  }, [rows, columns, sort, manualSorting]);

  const selectableRows = sortedRows.filter((r) => (isRowSelectable ? isRowSelectable(r) : true));
  const selectableIds = selectableRows.map(getRowId);
  const selectedOnPage = selectableIds.filter((id) => selected.has(id));
  const allChecked = selectableIds.length > 0 && selectedOnPage.length === selectableIds.length;
  const someChecked = selectedOnPage.length > 0 && !allChecked;
  const selectedList = [...selected];
  const clearSelection = () => setSelected(new Set());

  const toggleAll = () => {
    const next = new Set(selected);
    if (allChecked) selectableIds.forEach((id) => next.delete(id));
    else selectableIds.forEach((id) => next.add(id));
    setSelected(next);
  };
  const toggleOne = (id: string) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  };

  const cycleSort = (id: string) => {
    if (!sort || sort.id !== id) setSort({ id, direction: 'asc' });
    else if (sort.direction === 'asc') setSort({ id, direction: 'desc' });
    else setSort(null);
  };

  const cellPad = dense ? 'px-3 py-2' : 'px-4 py-3';
  const colCount = columns.length + (selectable ? 1 : 0);
  const showEmpty = !loading && sortedRows.length === 0;

  return (
    <div className={cn('overflow-hidden rounded-xl border border-line bg-surface shadow-xs', className)}>
      {selectable && selectedList.length > 0 && (
        <div
          role="region"
          aria-label={t('ui.bulk_actions')}
          className="flex flex-wrap items-center gap-3 border-b border-primary-line bg-primary-soft px-4 py-2 text-sm text-primary-strong"
        >
          <span aria-live="polite" className="num font-medium">
            {t('ui.selected_count', { count: selectedList.length, formatted: f.number(selectedList.length) })}
          </span>
          <div className="flex flex-wrap items-center gap-2">{bulkActions?.(selectedList, clearSelection)}</div>
          <button
            type="button"
            onClick={clearSelection}
            className="ms-auto inline-flex items-center gap-1 rounded-md px-2 py-1 text-sm font-medium hover:bg-primary-line/40"
          >
            <X aria-hidden className="size-3.5" />
            {t('ui.clear_selection')}
          </button>
        </div>
      )}
      <div className="overflow-auto" style={maxHeight ? { maxHeight } : undefined}>
        <table className="w-full border-separate border-spacing-0 text-base">
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr>
              {selectable && (
                <th scope="col" className="sticky top-0 z-10 w-10 border-b border-line bg-surface-2 ps-4 pe-1">
                  <Checkbox
                    aria-label={t('ui.select_all')}
                    checked={allChecked ? true : someChecked ? 'indeterminate' : false}
                    onCheckedChange={toggleAll}
                    disabled={loading || selectableIds.length === 0}
                  />
                </th>
              )}
              {columns.map((col) => {
                const active = sort?.id === col.id;
                const ariaSort = active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : col.sortable ? 'none' : undefined;
                const align = col.align ?? (col.numeric ? 'end' : 'start');
                return (
                  <th
                    key={col.id}
                    scope="col"
                    aria-sort={ariaSort}
                    style={col.width ? { width: col.width } : undefined}
                    className={cn(
                      'sticky top-0 z-10 border-b border-line bg-surface-2 text-xs font-medium whitespace-nowrap text-fg-muted',
                      dense ? 'px-3 py-2' : 'px-4 py-2.5',
                      alignClasses[align],
                      col.hideBelow && hideClasses[col.hideBelow],
                    )}
                  >
                    {col.sortable ? (
                      <button
                        type="button"
                        onClick={() => cycleSort(col.id)}
                        className={cn(
                          '-mx-1 inline-flex items-center gap-1 rounded-sm px-1 hover:text-fg',
                          active && 'text-fg',
                          align === 'end' && 'flex-row-reverse',
                        )}
                      >
                        {col.header}
                        {active ? (
                          sort.direction === 'asc' ? (
                            <ArrowUp aria-hidden className="size-3.5" />
                          ) : (
                            <ArrowDown aria-hidden className="size-3.5" />
                          )
                        ) : (
                          <ChevronsUpDown aria-hidden className="size-3.5 opacity-50" />
                        )}
                      </button>
                    ) : (
                      col.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {loading &&
              Array.from({ length: 5 }, (_, i) => (
                <tr key={`sk${i}`}>
                  {Array.from({ length: colCount }, (_, j) => (
                    <td key={j} className={cn(cellPad, 'border-b border-line')}>
                      <Skeleton className={cn('h-4', j === 0 && selectable ? 'w-4' : 'w-3/4')} />
                    </td>
                  ))}
                </tr>
              ))}
            {showEmpty && (
              <tr>
                <td colSpan={colCount} className="p-0">
                  {empty ?? <EmptyState icon={<Inbox />} title={t('ui.no_results')} description={t('ui.no_results_hint')} compact />}
                </td>
              </tr>
            )}
            {!loading &&
              sortedRows.map((row) => {
                const id = getRowId(row);
                const isSelected = selected.has(id);
                const canSelect = isRowSelectable ? isRowSelectable(row) : true;
                return (
                  <tr
                    key={id}
                    aria-selected={selectable ? isSelected : undefined}
                    onClick={onRowClick ? () => onRowClick(row) : undefined}
                    className={cn(
                      'group transition-colors',
                      isSelected ? 'bg-primary-soft/60' : 'hover:bg-surface-2',
                      onRowClick && 'cursor-pointer',
                      rowClassName?.(row),
                    )}
                  >
                    {selectable && (
                      <td className="w-10 border-b border-line ps-4 pe-1" onClick={(e) => e.stopPropagation()}>
                        <Checkbox
                          aria-label={t('ui.select_row')}
                          checked={isSelected}
                          disabled={!canSelect}
                          onCheckedChange={() => toggleOne(id)}
                        />
                      </td>
                    )}
                    {columns.map((col) => {
                      const align = col.align ?? (col.numeric ? 'end' : 'start');
                      return (
                        <td
                          key={col.id}
                          className={cn(
                            cellPad,
                            'border-b border-line align-middle text-fg group-last:border-b-0',
                            alignClasses[align],
                            col.numeric && 'num',
                            col.hideBelow && hideClasses[col.hideBelow],
                            col.className,
                          )}
                        >
                          {col.cell(row)}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
          </tbody>
        </table>
      </div>
      {pagination && !showEmpty && <Pagination {...pagination} />}
    </div>
  );
}
