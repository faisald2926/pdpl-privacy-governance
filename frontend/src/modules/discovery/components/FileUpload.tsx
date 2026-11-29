import { useRef, useState } from 'react';
import { FileUp } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Button, cn, toast } from '@/components/ui';
import { MAX_UPLOAD_BYTES, useUploadFile } from '../api';
import { useErrorText } from '../lib/text';

const ACCEPT = '.csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';

/** Uploads a CSV/XLSX for a file source. The server keeps it encrypted only until its scan has run. */
export function FileUpload({ sourceId, onUploaded }: { sourceId: string; onUploaded?: () => void }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const upload = useUploadFile(sourceId);
  const errorText = useErrorText();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  const choose = (next: File | undefined) => {
    setError(null);
    if (!next) return;
    if (!/\.(csv|xlsx)$/i.test(next.name)) {
      setError(t('errors.discovery_file_unreadable'));
      return;
    }
    if (next.size > MAX_UPLOAD_BYTES) {
      setError(t('errors.discovery_file_too_large'));
      return;
    }
    setFile(next);
  };

  const send = async () => {
    if (!file) return;
    try {
      await upload.mutateAsync(file);
      toast.success(t('upload.done', { name: file.name }));
      setFile(null);
      onUploaded?.();
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          choose(e.dataTransfer.files[0]);
        }}
        className={cn(
          'flex flex-col items-center gap-2 rounded-xl border border-dashed px-6 py-8 text-center transition-colors',
          dragging ? 'border-primary bg-primary-soft' : 'border-line-strong bg-surface-2',
        )}
      >
        <FileUp aria-hidden className="size-6 text-fg-subtle" />
        <p className="text-sm text-fg">{t('upload.drop')}</p>
        <p className="text-xs text-fg-muted">{t('upload.limits')}</p>
        <input ref={input} type="file" accept={ACCEPT} className="sr-only" onChange={(e) => choose(e.target.files?.[0])} aria-label={t('upload.choose')} />
        <Button variant="secondary" size="sm" onClick={() => input.current?.click()}>
          {t('upload.choose')}
        </Button>
      </div>
      {file && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-line px-4 py-2.5">
          <span dir="ltr" className="font-mono text-sm text-fg">
            {file.name}
          </span>
          <span className="num text-xs text-fg-muted">{f.bytes(file.size)}</span>
          <Button className="ms-auto" size="sm" onClick={send} loading={upload.isPending}>
            {t('upload.send')}
          </Button>
        </div>
      )}
      {error && <p className="text-sm font-medium text-danger-strong">{error}</p>}
      <p className="text-xs text-fg-subtle">{t('upload.privacy')}</p>
    </div>
  );
}
