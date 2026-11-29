import { useEffect, useState } from 'react';
import { Pencil, Plus, ShieldCheck, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import {
  Badge,
  Button,
  ConfirmDialog,
  DataTable,
  Dialog,
  EmptyState,
  FormField,
  IconButton,
  Input,
  Select,
  Textarea,
  Tooltip,
  toast,
  type Column,
} from '@/components/ui';
import {
  useAddMitigation,
  useDeleteMitigation,
  useUpdateMitigation,
  type AssessmentDetail,
  type Mitigation,
  type MitigationIn,
  type MitigationState,
} from '../api';
import { CitationChip, MitigationStatusBadge } from './common';

const STATES: MitigationState[] = ['planned', 'in_progress', 'implemented'];

export interface MitigationDraft {
  mode: 'create' | 'edit';
  mitigation?: Mitigation;
  ruleId?: string;
}

/** Add or change a safeguard: owner, due date, status and evidence. Lowers risk only when evidenced. */
export function MitigationDialog({ detail, draft, onClose }: { detail: AssessmentDetail; draft: MitigationDraft | null; onClose: () => void }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const add = useAddMitigation(detail.summary.id);
  const update = useUpdateMitigation();
  const editing = draft?.mode === 'edit' ? draft.mitigation : undefined;
  const [ruleId, setRuleId] = useState('');
  const [titleEn, setTitleEn] = useState('');
  const [titleAr, setTitleAr] = useState('');
  const [owner, setOwner] = useState('');
  const [due, setDue] = useState('');
  const [status, setStatus] = useState<MitigationState>('planned');
  const [evidence, setEvidence] = useState('');
  const [notes, setNotes] = useState('');
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    if (!draft) return;
    const m = draft.mitigation;
    setRuleId(m?.rule_id ?? draft.ruleId ?? '');
    setTitleEn(m && !m.rule_id ? (m.title.en ?? '') : '');
    setTitleAr(m && !m.rule_id ? (m.title.ar ?? '') : '');
    setOwner(m?.owner ?? '');
    setDue(m?.due_date ?? '');
    setStatus(m?.status ?? 'planned');
    setEvidence(m?.evidence_ref ?? '');
    setNotes(m?.notes ?? '');
    setSubmitted(false);
  }, [draft]);

  const custom = ruleId === 'custom';
  const rule = detail.mitigation_catalogue.find((m) => m.id === ruleId);
  const errors = {
    rule: !editing && !ruleId ? t('form.required') : undefined,
    title: custom && !titleEn.trim() && !titleAr.trim() ? t('form.required') : undefined,
    owner: !owner.trim() ? t('form.required') : undefined,
  };
  const valid = Object.values(errors).every((e) => !e);
  const willApply = status === 'implemented' && evidence.trim().length > 0;

  const save = () => {
    setSubmitted(true);
    if (!valid) return;
    const body: MitigationIn = {
      owner: owner.trim(),
      due_date: due || null,
      status,
      evidence_ref: evidence.trim() || null,
      notes: notes.trim() || null,
    };
    if (editing) {
      update.mutate(
        { id: editing.id, body: { ...body, ...(editing.rule_id ? {} : { title: { en: titleEn.trim(), ar: titleAr.trim() } }) } },
        {
          onSuccess: () => {
            toast.success(t('mitigations.saved'));
            onClose();
          },
        },
      );
    } else {
      add.mutate(
        { ...body, rule_id: custom ? null : ruleId, title: custom ? { en: titleEn.trim(), ar: titleAr.trim() } : null },
        {
          onSuccess: () => {
            toast.success(t('mitigations.added'));
            onClose();
          },
        },
      );
    }
  };

  const options = [
    ...[...detail.mitigation_catalogue]
      .sort((a, b) => Number(b.relevant) - Number(a.relevant))
      .map((m) => ({
        value: m.id,
        label: `${f.l10n(m.title)}${m.relevant ? '' : ` — ${t('mitigations.not_relevant')}`}`,
        disabled: !m.relevant,
      })),
    { value: 'custom', label: t('mitigations.custom') },
  ];

  return (
    <Dialog
      open={!!draft}
      onOpenChange={(o) => !o && onClose()}
      size="lg"
      title={editing ? t('mitigations.edit_title') : t('mitigations.add_title')}
      description={t('mitigations.dialog_description')}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button loading={add.isPending || update.isPending} onClick={save}>
            {editing ? t('common.save') : t('mitigations.add')}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {!editing ? (
          <FormField label={t('mitigations.safeguard')} required error={submitted ? errors.rule : undefined}>
            <Select options={options} placeholder={t('mitigations.choose')} value={ruleId} onChange={(e) => setRuleId(e.target.value)} />
          </FormField>
        ) : (
          <p className="font-medium text-fg">{f.l10n(editing.title)}</p>
        )}
        {rule && (
          <div className="rounded-md border border-line bg-surface-2 p-3 text-sm">
            <p className="text-fg">{f.l10n(rule.explanation)}</p>
            <p className="mt-1 flex flex-wrap items-center gap-3 text-xs text-fg-muted">
              <span>{t(`reduces.${rule.reduces}`, { count: rule.amount })}</span>
              <CitationChip citation={rule.citation} />
            </p>
          </div>
        )}
        {(custom || (editing && !editing.rule_id)) && (
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label={t('mitigations.title_ar')} error={submitted ? errors.title : undefined}>
              <Input dir="rtl" value={titleAr} onChange={(e) => setTitleAr(e.target.value)} />
            </FormField>
            <FormField label={t('mitigations.title_en')}>
              <Input dir="ltr" value={titleEn} onChange={(e) => setTitleEn(e.target.value)} />
            </FormField>
            <p className="text-xs text-fg-muted sm:col-span-2">{t('mitigations.custom_note')}</p>
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-3">
          <FormField label={t('mitigations.owner')} required error={submitted ? errors.owner : undefined}>
            <Input value={owner} onChange={(e) => setOwner(e.target.value)} />
          </FormField>
          <FormField label={t('mitigations.due')} optional>
            <Input type="date" dir="ltr" value={due} onChange={(e) => setDue(e.target.value)} />
          </FormField>
          <FormField label={t('mitigations.status')}>
            <Select value={status} options={STATES.map((s) => ({ value: s, label: t(`mitigation_status.${s}`) }))} onChange={(e) => setStatus(e.target.value as MitigationState)} />
          </FormField>
        </div>
        <FormField label={t('mitigations.evidence')} optional help={t('mitigations.evidence_help')}>
          <Input value={evidence} onChange={(e) => setEvidence(e.target.value)} />
        </FormField>
        <FormField label={t('mitigations.notes')} optional>
          <Textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </FormField>
        <p className={willApply ? 'text-sm text-success-strong' : 'text-sm text-fg-muted'}>{willApply ? t('mitigations.will_apply') : t('mitigations.will_not_apply')}</p>
      </div>
    </Dialog>
  );
}

export function MitigationsTable({ detail, onEdit, onAdd }: { detail: AssessmentDetail; onEdit: (m: Mitigation) => void; onAdd: () => void }) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const remove = useDeleteMitigation();
  const [deleting, setDeleting] = useState<Mitigation | null>(null);
  const canEdit = detail.permissions.can_edit;

  const columns: Column<Mitigation>[] = [
    {
      id: 'title',
      header: t('mitigations.col.safeguard'),
      cell: (m) => (
        <div className="min-w-0">
          <p className="font-medium text-fg">{f.l10n(m.title)}</p>
          <p className="flex flex-wrap items-center gap-2 text-xs text-fg-muted">
            {m.rule_id ? <span dir="ltr">{m.rule_id}</span> : t('mitigations.custom_short')}
            {m.reduces && m.amount && <span>{t(`reduces.${m.reduces}`, { count: m.amount })}</span>}
            <CitationChip citation={m.citation} />
          </p>
        </div>
      ),
    },
    { id: 'owner', header: t('mitigations.col.owner'), cell: (m) => <span className="text-sm">{m.owner}</span> },
    {
      id: 'due',
      header: t('mitigations.col.due'),
      cell: (m) =>
        m.due_date ? (
          <span className={m.overdue ? 'text-sm font-medium text-danger-strong' : 'text-sm'}>
            {f.date(m.due_date)}
            {m.overdue && <span className="ms-1 text-xs">({t('mitigations.overdue')})</span>}
          </span>
        ) : (
          <span className="text-sm text-fg-subtle">{t('common.none')}</span>
        ),
    },
    { id: 'status', header: t('mitigations.col.status'), cell: (m) => <MitigationStatusBadge status={m.status} /> },
    {
      id: 'effect',
      header: t('mitigations.col.effect'),
      cell: (m) =>
        m.applied ? (
          <Badge tone="success" icon={<ShieldCheck aria-hidden />}>
            {t('mitigations.applied')}
          </Badge>
        ) : (
          <Tooltip content={m.evidence_ref ? m.evidence_ref : t('mitigations.no_evidence_hint')}>
            <Badge tone="neutral" variant="provisional">
              {t(`ignored.${m.ignored_reason ?? 'no_evidence'}`)}
            </Badge>
          </Tooltip>
        ),
    },
    {
      id: 'actions',
      header: <span className="sr-only">{t('common.actions')}</span>,
      align: 'end',
      cell: (m) =>
        canEdit ? (
          <span className="inline-flex gap-1">
            <IconButton label={t('common.edit')} size="sm" variant="ghost" icon={<Pencil />} onClick={() => onEdit(m)} />
            <IconButton label={t('common.remove')} size="sm" variant="ghost" icon={<Trash2 />} onClick={() => setDeleting(m)} />
          </span>
        ) : null,
    },
  ];

  return (
    <>
      <DataTable
        caption={t('mitigations.title')}
        columns={columns}
        rows={detail.mitigations}
        getRowId={(m) => m.id}
        empty={
          <EmptyState
            compact
            icon={<ShieldCheck />}
            title={t('mitigations.empty.title')}
            description={t('mitigations.empty.body')}
            action={
              canEdit ? (
                <Button size="sm" icon={<Plus aria-hidden />} onClick={onAdd}>
                  {t('mitigations.add')}
                </Button>
              ) : undefined
            }
          />
        }
      />
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={t('mitigations.remove_title')}
        description={t('mitigations.remove_body')}
        confirmLabel={t('common.remove')}
        tone="danger"
        onConfirm={() => deleting && remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })}
      />
    </>
  );
}
