import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';
import { Building2, Hourglass, KeyRound, MessageSquareText, ShieldAlert, UserRound } from 'lucide-react';
import { noteRef, useNoteCount } from '@/components/notes';
import { LevelPips, cn } from '@/components/ui';
import type { Emphasis, GroupFlowNode, TableFlowNode } from './mapModel';

/* Cards drawn on the data map: a table (coloured by its highest PDPL category, with the NDMO level as pips)
 * and a domain or source box. */

const PDPL_STRIPE = { non_personal: 'bg-neutral', personal: 'bg-info', sensitive: 'bg-sev3' } as const;
const PDPL_TEXT = { non_personal: 'text-neutral-strong', personal: 'text-info-strong', sensitive: 'text-sev3-strong' } as const;
const NDMO_LEVEL = { public: 1, confidential: 2, secret: 3, top_secret: 4 } as const;
const NDMO_TEXT = { public: 'text-neutral', confidential: 'text-sev1', secret: 'text-sev2', top_secret: 'text-sev3' } as const;

const EMPHASIS: Record<Emphasis, string> = {
  normal: 'border-line-strong',
  dim: 'border-line opacity-25',
  focus: 'border-primary ring-2 ring-primary shadow-md',
  near: 'border-primary-line',
  path: 'border-primary ring-2 ring-primary',
  direct: 'border-sev3 ring-2 ring-sev3 bg-sev3-soft',
  value: 'border-warning outline-2 outline-dashed outline-offset-2 outline-warning bg-warning-soft',
  indirect: 'border-info ring-1 ring-info',
  spot: 'border-primary ring-2 ring-primary',
  match: 'border-info ring-2 ring-info',
};

function Icon({ pdpl }: { pdpl: keyof typeof PDPL_STRIPE }) {
  const cls = cn('size-3.5 shrink-0', PDPL_TEXT[pdpl]);
  if (pdpl === 'sensitive') return <ShieldAlert aria-hidden className={cls} />;
  if (pdpl === 'personal') return <UserRound aria-hidden className={cls} />;
  return <Building2 aria-hidden className={cls} />;
}

const hidden = 'pointer-events-none !min-h-0 !min-w-0 !border-0 !bg-transparent opacity-0';

/** Notes on the table (count; dashed while AI drafts wait for review). Counts are batched per page. */
function NoteCount({ tableId, label }: { tableId: string; label: (total: number, unconfirmed: number) => string }) {
  const count = useNoteCount(noteRef('discovery', 'table', tableId)).data;
  if (!count || count.total === 0) return null;
  return (
    <span
      title={label(count.total, count.unconfirmed)}
      className={cn(
        'inline-flex items-center gap-0.5 rounded-xs px-1',
        count.unconfirmed ? 'border border-dashed border-line-strong text-fg-muted' : 'bg-surface-3 text-fg',
      )}
    >
      <MessageSquareText className="size-3" />
      {count.total}
    </span>
  );
}

export const TableNode = memo(function TableNode({ data }: NodeProps<TableFlowNode>) {
  const t = data.table;
  const l = data.labels;
  return (
    <div
      className={cn(
        'flex h-full w-full cursor-pointer overflow-hidden rounded-lg border bg-surface text-start shadow-xs transition-opacity',
        EMPHASIS[data.emphasis],
        data.selected && 'ring-[3px] ring-primary',
      )}
    >
      {/* Edges float between card borders; these handles only satisfy React Flow. */}
      <Handle type="target" position={Position.Left} isConnectable={false} className={hidden} />
      <Handle type="source" position={Position.Right} isConnectable={false} className={hidden} />
      <span aria-hidden className={cn('w-1.5 shrink-0', PDPL_STRIPE[t.pdpl_max])} />
      <div aria-hidden className="flex min-w-0 flex-1 flex-col justify-center gap-1 px-2.5 py-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <Icon pdpl={t.pdpl_max} />
          <span className="truncate font-mono text-[13px] leading-5 font-semibold text-fg">{t.table_name}</span>
          {!t.has_primary_key && <KeyRound className="size-3 shrink-0 text-warning" aria-hidden />}
          <span title={l.ndmo} className={cn('ms-auto shrink-0', NDMO_TEXT[t.ndmo_max])}>
            <LevelPips level={NDMO_LEVEL[t.ndmo_max]} max={4} />
          </span>
        </div>
        <div className="graph-lod-mid truncate text-2xs text-fg-muted">
          {t.schema_name && <span className="font-mono">{t.schema_name}</span>}
          {t.schema_name && ' · '}
          <span dir="auto">{l.rows}</span>
        </div>
        <div className="graph-lod-mid num flex items-center gap-2.5 text-2xs text-fg-muted">
          <span title={l.personal} className="inline-flex items-center gap-0.5">
            <UserRound className="size-3 text-info" />
            {t.personal_columns}
          </span>
          <span title={l.sensitive} className="inline-flex items-center gap-0.5">
            <ShieldAlert className="size-3 text-sev3" />
            {t.sensitive_columns}
          </span>
          <span title={l.pending} className="inline-flex items-center gap-0.5">
            <Hourglass className="size-3 text-warning" />
            {t.pending_review}
          </span>
          <span className="ms-auto inline-flex items-center gap-1.5">
            <NoteCount tableId={t.id} label={l.notes} />
            {t.value_score != null && (
              <span title={l.value} className="rounded-xs bg-surface-3 px-1 font-medium text-fg">
                {l.value}
              </span>
            )}
          </span>
        </div>
      </div>
    </div>
  );
});

export const GroupNode = memo(function GroupNode({ data }: NodeProps<GroupFlowNode>) {
  return (
    <div
      className={cn(
        'h-full w-full rounded-xl border transition-opacity',
        data.level === 'source' ? 'border-line-strong bg-surface-3/40' : 'border-line bg-surface/70',
        data.dim && 'opacity-40',
      )}
    >
      <div className="flex items-baseline gap-2 px-3 pt-2.5">
        <span dir="auto" className={cn('truncate font-semibold text-fg', data.level === 'source' ? 'text-base' : 'text-sm')}>
          {data.title}
        </span>
        <span dir="auto" className="num truncate text-2xs text-fg-muted">
          {data.subtitle}
        </span>
      </div>
    </div>
  );
});

