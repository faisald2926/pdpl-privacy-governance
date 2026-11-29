import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { IconButton } from './Button';
import { cn } from './cn';
import { Select } from './Select';

export interface PaginationProps {
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
  onPageSizeChange?: (size: number) => void;
  pageSizeOptions?: number[];
  className?: string;
}

/** Server- or client-side pagination footer. Pages are 1-based, matching the API. */
export function Pagination({ page, pageSize, total, onPageChange, onPageSizeChange, pageSizeOptions = [10, 25, 50, 100], className }: PaginationProps) {
  const { t } = useTranslation();
  const f = useFormat();
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);

  return (
    <nav
      aria-label={t('ui.pagination')}
      className={cn('flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-2.5 text-sm text-fg-muted', className)}
    >
      <p className="num">{t('ui.showing_range', { from: f.number(from), to: f.number(to), total: f.number(total) })}</p>
      <div className="flex items-center gap-3">
        {onPageSizeChange && (
          <label className="flex items-center gap-2">
            <span className="hidden sm:inline">{t('ui.rows_per_page')}</span>
            <Select
              size="sm"
              className="w-20"
              value={String(pageSize)}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              options={pageSizeOptions.map((n) => ({ value: String(n), label: f.number(n) }))}
            />
          </label>
        )}
        <div className="flex items-center gap-1">
          <IconButton
            size="sm"
            label={t('ui.previous_page')}
            icon={<ChevronLeft className="flip-rtl" />}
            disabled={page <= 1}
            onClick={() => onPageChange(page - 1)}
          />
          <span className="num min-w-16 text-center">{t('ui.page_of', { page: f.number(page), pages: f.number(pages) })}</span>
          <IconButton
            size="sm"
            label={t('ui.next_page')}
            icon={<ChevronRight className="flip-rtl" />}
            disabled={page >= pages}
            onClick={() => onPageChange(page + 1)}
          />
        </div>
      </div>
    </nav>
  );
}
