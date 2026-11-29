import { RefreshCw, ServerCrash } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button, EmptyState, Spinner } from '@/components/ui';
import { useAuth } from '../auth/AuthProvider';
import { AtharMark } from './Logo';

export function FullPageStatus({ kind }: { kind: 'loading' | 'unreachable' }) {
  if (kind === 'loading') {
    return (
      <div className="grid min-h-dvh place-items-center bg-canvas">
        <div className="flex flex-col items-center gap-4 ">
          <AtharMark className="size-12" />
          <Spinner className="text-fg-subtle" />
        </div>
      </div>
    );
  }
  return <Unreachable />;
}

function Unreachable() {
  const { t } = useTranslation();
  const { retry } = useAuth();
  return (
    <div className="grid min-h-dvh place-items-center bg-canvas px-4">
      <EmptyState
        icon={<ServerCrash />}
        title={t('common:unreachable.title')}
        description={t('common:unreachable.body')}
        action={
          <Button variant="secondary" icon={<RefreshCw aria-hidden className="size-4" />} onClick={retry}>
            {t('common:actions.retry')}
          </Button>
        }
      />
    </div>
  );
}
