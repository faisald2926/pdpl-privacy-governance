import { Link } from 'react-router-dom';
import { Compass } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { EmptyState, buttonClasses } from '@/components/ui';

export default function NotFoundPage() {
  const { t } = useTranslation();
  return (
    <EmptyState
      icon={<Compass />}
      title={t('not_found.title')}
      description={t('not_found.body')}
      action={
        <Link to="/" className={buttonClasses({ variant: 'secondary' })}>
          {t('not_found.home')}
        </Link>
      }
    />
  );
}
