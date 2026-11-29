import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { BasisBadge, CertaintyMeter, NdmoBadge, PdplBadge, type Column } from '@/components/ui';
import { useReasonText } from '../lib/text';
import type { ColumnSummary } from '../types';
import { FlagBadges, ReviewStatusBadge } from './Badges';

type ColumnId = 'column' | 'table' | 'type' | 'pdpl' | 'flags' | 'ndmo' | 'certainty' | 'basis' | 'status' | 'reason';

/** Column definitions for tables of catalogued columns (catalog explorer, review queue, home preview). */
export function useColumnTableColumns(show: ColumnId[]): Column<ColumnSummary>[] {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const reasonText = useReasonText();
  const all: Record<ColumnId, Column<ColumnSummary>> = {
    column: {
      id: 'column',
      header: t('columns.column'),
      cell: (c) => (
        <span className="flex min-w-0 flex-col">
          <span dir="ltr" className="truncate text-start font-mono text-sm font-medium text-fg">
            {c.column_name}
          </span>
          <span dir="ltr" className="truncate text-start font-mono text-xs text-fg-subtle">
            {c.data_type}
          </span>
        </span>
      ),
    },
    table: {
      id: 'table',
      header: t('columns.table'),
      hideBelow: 'md',
      cell: (c) => (
        <span className="flex min-w-0 flex-col">
          <span dir="ltr" className="truncate text-start font-mono text-xs text-fg">
            {c.schema_name ? `${c.schema_name}.` : ''}
            {c.table_name}
          </span>
          <span className="truncate text-xs text-fg-subtle">{c.source_name}</span>
        </span>
      ),
    },
    type: {
      id: 'type',
      header: t('columns.type'),
      cell: (c) => {
        const name = f.l10n(c.type_name) || c.type_key;
        return (
          <span className="block max-w-48 truncate text-sm text-fg" title={name}>
            {name}
          </span>
        );
      },
    },
    pdpl: { id: 'pdpl', header: t('columns.pdpl'), cell: (c) => <PdplBadge value={c.pdpl_category} /> },
    flags: { id: 'flags', header: t('columns.flags'), hideBelow: 'lg', cell: (c) => <FlagBadges flags={c.special_flags} max={2} /> },
    ndmo: { id: 'ndmo', header: t('columns.ndmo'), hideBelow: 'md', cell: (c) => <NdmoBadge value={c.ndmo_level} /> },
    certainty: {
      id: 'certainty',
      header: t('columns.certainty'),
      cell: (c) => <CertaintyMeter value={c.certainty} band={c.band} calibrated={c.calibrated} variant="compact" />,
    },
    basis: { id: 'basis', header: t('columns.basis'), hideBelow: 'lg', cell: (c) => <BasisBadge value={c.basis} size="sm" /> },
    status: { id: 'status', header: t('columns.status'), hideBelow: 'sm', cell: (c) => <ReviewStatusBadge value={c.review_status} /> },
    reason: {
      id: 'reason',
      header: t('columns.top_reason'),
      hideBelow: 'lg',
      cell: (c) => <span className="line-clamp-2 max-w-80 text-xs text-fg-muted">{reasonText(c.top_reason)}</span>,
    },
  };
  return show.map((id) => all[id]);
}
