import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CircleCheck, Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Banner, Card, CardBody, CardHeader, PageHeader, buttonClasses } from '@/components/ui';
import { useCreateSource } from '../api';
import { FileUpload } from '../components/FileUpload';
import { ModuleNav } from '../components/ModuleNav';
import { SourceForm } from '../components/SourceForm';
import { initialValues, toSourceIn } from '../lib/sourceForm';
import { useErrorText } from '../lib/text';
import type { Source } from '../types';

export default function SourceNewPage() {
  const { t } = useTranslation('discovery');
  const navigate = useNavigate();
  const create = useCreateSource();
  const errorText = useErrorText();
  const [serverError, setServerError] = useState<string | null>(null);
  const [created, setCreated] = useState<Source | null>(null);

  return (
    <div>
      <PageHeader icon={<Plus />} title={t('form.create_title')} description={t('form.create_description')} />
      <ModuleNav />
      {created?.kind === 'file' ? (
        <Card className="max-w-3xl">
          <CardHeader title={t('upload.title')} description={t('upload.description', { name: created.name })} />
          <CardBody>
            <Banner tone="success" className="mb-4">
              <span className="inline-flex items-center gap-2">
                <CircleCheck aria-hidden className="size-4" />
                {t('form.created', { name: created.name })}
              </span>
            </Banner>
            <FileUpload sourceId={created.id} onUploaded={() => navigate(`/m/discovery/sources/${created.id}`)} />
            <div className="mt-4">
              <Link to={`/m/discovery/sources/${created.id}`} className={buttonClasses({ variant: 'link' })}>
                {t('upload.later')}
              </Link>
            </div>
          </CardBody>
        </Card>
      ) : (
        <div className="max-w-3xl">
          <SourceForm
            mode="create"
            initial={initialValues()}
            submitLabel={t('actions.save_source')}
            submitting={create.isPending}
            serverError={serverError}
            onCancel={() => navigate('/m/discovery/sources')}
            onSubmit={async (values) => {
              setServerError(null);
              try {
                const source = await create.mutateAsync(toSourceIn(values));
                if (source.kind === 'file') setCreated(source);
                else navigate(`/m/discovery/sources/${source.id}`);
              } catch (err) {
                setServerError(errorText(err));
              }
            }}
          />
        </div>
      )}
    </div>
  );
}
