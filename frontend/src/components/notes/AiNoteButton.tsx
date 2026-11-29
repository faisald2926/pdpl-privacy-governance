import { useEffect, useState } from 'react';
import { ChevronDown, Layers, Sparkles } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAiStatus } from '@/app/api/hooks';
import { useFormat } from '@/app/i18n/format';
import { Button, DropdownItem, DropdownMenu, Tooltip, toast, type ButtonProps } from '@/components/ui';
import { parseNoteRef, useBulkDraft, useDraftNote, useJob, useNoteTargets, type Note } from './api';
import { useNoteLabels } from './labels';
import { useQueryClient } from '@tanstack/react-query';

export interface AiNoteButtonProps {
  /** `<module>:<kind>:<id>`, e.g. "discovery:table:6f1c…". */
  objectRef: string;
  size?: ButtonProps['size'];
  variant?: ButtonProps['variant'];
  /** Called with the stored (unconfirmed) draft. */
  onDrafted?: (note: Note) => void;
}

/**
 * "Draft an AI note" for one object. Hidden when the user may not draft there. On a source it
 * also offers drafting a note for every table (a background job; drafts are never confirmed).
 */
export function AiNoteButton({ objectRef, size = 'sm', variant = 'secondary', onDrafted }: AiNoteButtonProps) {
  const { t } = useTranslation('notes');
  const f = useFormat();
  const labels = useNoteLabels();
  const qc = useQueryClient();
  const targets = useNoteTargets();
  const ai = useAiStatus();
  const draft = useDraftNote();
  const bulk = useBulkDraft();
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId);
  const parsed = parseNoteRef(objectRef);

  const status = job.data?.status;
  useEffect(() => {
    if (!jobId || !status) return;
    if (status === 'succeeded') {
      const result = job.data?.result ?? {};
      toast.success(t('ai.bulk_done', { drafted: Number(result.drafted ?? 0), skipped: Number(result.skipped_open_draft ?? 0) }));
      void qc.invalidateQueries({ queryKey: ['notes'] });
      setJobId(null);
    } else if (status === 'failed') {
      toast.error(t('ai.bulk_failed'));
      setJobId(null);
    }
  }, [jobId, status, job.data?.result, qc, t]);

  const target = targets.data?.find((x) => x.module === parsed?.module && x.kind === parsed?.kind);
  if (!parsed || !target?.can_draft) return null;

  const model = ai.data?.active['notes.draft'];
  const help = ai.data?.connected && model ? t('ai.help_model', { model }) : t('ai.help_off');

  const run = () =>
    draft.mutate(
      { ref: objectRef },
      {
        onSuccess: (out) => {
          if (out.draft.generator === 'template') toast.info(t('ai.drafted_template', { reason: labels.fallback(out.draft.fallback_reason) }));
          else toast.success(t('ai.drafted'));
          onDrafted?.(out.note);
        },
      },
    );
  const runBulk = () =>
    bulk.mutate(
      { ref: objectRef },
      {
        onSuccess: ({ job_id }) => {
          setJobId(job_id);
          toast.info(t('ai.bulk_started'));
        },
      },
    );

  const running = !!jobId;
  const label = running
    ? t('ai.bulk_running', { percent: job.data?.progress != null ? f.percent(job.data.progress) : '' })
    : draft.isPending
      ? t('ai.drafting')
      : t('ai.draft');
  const icon = <Sparkles aria-hidden className="size-4 text-ai" />;

  if (parsed.kind === 'source') {
    return (
      <DropdownMenu
        align="end"
        trigger={
          <Button size={size} variant={variant} icon={icon} iconEnd={<ChevronDown aria-hidden className="size-3.5" />} loading={draft.isPending || running}>
            {label}
          </Button>
        }
        label={help}
        className="max-w-80"
      >
        <DropdownItem icon={<Sparkles aria-hidden />} onSelect={run}>
          {t('ai.draft_source')}
        </DropdownItem>
        <DropdownItem icon={<Layers aria-hidden />} onSelect={runBulk} disabled={running}>
          {t('ai.draft_tables')}
        </DropdownItem>
      </DropdownMenu>
    );
  }
  return (
    <Tooltip content={help}>
      <Button size={size} variant={variant} icon={icon} loading={draft.isPending} onClick={run}>
        {label}
      </Button>
    </Tooltip>
  );
}
