import { Link, isRouteErrorResponse, useRouteError } from 'react-router-dom';
import { CircleAlert, RefreshCw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button, EmptyState, buttonClasses, cn } from '@/components/ui';
import NotFoundPage from './NotFoundPage';

/** Error boundary for routes. Inside the shell it keeps navigation usable; `fullPage` is for errors outside it. */
export default function RouteErrorPage({ fullPage = false }: { fullPage?: boolean }) {
  const { t } = useTranslation();
  const error = useRouteError();
  if (isRouteErrorResponse(error) && error.status === 404) return <NotFoundPage />;
  if (import.meta.env.DEV) console.error(error);

  // A failed lazy chunk usually means a new version was deployed: reloading fetches it.
  const chunkError = error instanceof Error && /dynamically imported module|Loading chunk/i.test(error.message);

  return (
    <div className={cn(fullPage && 'grid min-h-dvh place-items-center bg-canvas px-4')}>
      <EmptyState
        icon={<CircleAlert />}
        title={chunkError ? t('crash.update_title') : t('crash.title')}
        description={chunkError ? t('crash.update_body') : t('crash.body')}
        action={
          <>
            <Button variant="primary" icon={<RefreshCw aria-hidden className="size-4" />} onClick={() => window.location.reload()}>
              {t('actions.reload')}
            </Button>
            <Link to="/" className={buttonClasses({ variant: 'secondary' })}>
              {t('not_found.home')}
            </Link>
          </>
        }
      />
    </div>
  );
}
