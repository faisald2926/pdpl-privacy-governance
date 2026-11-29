import { lazy, Suspense, useEffect } from 'react';
import { MessageSquareText } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Drawer, Spinner, Tooltip, cn } from '@/components/ui';
import { OPEN_EVENT, type OpenDetail } from '../events';
import { chat, useChatState } from '../store';

const AssistantDrawerBody = lazy(() => import('./DrawerBody'));

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);

/**
 * Top-bar launcher (module manifest `topbarAction`): a button and a keyboard shortcut
 * (Ctrl + / or ⌘ + /, layout-independent) that open the assistant drawer from every page.
 */
export default function AssistantLauncher() {
  const { t } = useTranslation('assistant');
  const { open } = useChatState();
  const shortcut = isMac ? '⌘ /' : 'Ctrl + /';

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // The physical key (any layout, e.g. "ظ" on an Arabic keyboard) or a "/" character.
      const slash = event.code === 'Slash' || event.key === '/';
      if (event.defaultPrevented || !slash || event.altKey || event.shiftKey) return;
      if (!(isMac ? event.metaKey : event.ctrlKey)) return;
      event.preventDefault();
      chat.setOpen(!open);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  useEffect(() => {
    const onOpen = (event: Event) => chat.openDrawer((event as CustomEvent<OpenDetail>).detail?.draft);
    window.addEventListener(OPEN_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_EVENT, onOpen);
  }, []);

  return (
    <>
      <Tooltip
        content={
          <span className="flex items-center gap-2">
            {t('launcher.label')}
            <kbd dir="ltr" className="rounded border border-line-strong px-1 font-mono text-2xs">
              {shortcut}
            </kbd>
          </span>
        }
      >
        <button
          type="button"
          onClick={() => chat.setOpen(true)}
          aria-label={t('launcher.label')}
          aria-keyshortcuts={isMac ? 'Meta+Slash' : 'Control+Slash'}
          aria-expanded={open}
          className={cn(
            'inline-flex h-9 items-center gap-2 rounded-md border border-ai-line bg-ai-soft px-2.5 text-sm font-medium text-ai-strong transition-colors hover:brightness-95',
          )}
        >
          <MessageSquareText aria-hidden className="size-4" />
          <span className="max-xl:hidden">{t('launcher.short')}</span>
        </button>
      </Tooltip>
      <Drawer
        open={open}
        onOpenChange={(value) => chat.setOpen(value)}
        side="end"
        size="lg"
        title={t('panel.title')}
        description={t('panel.subtitle')}
        className="sm:max-w-[38rem]"
        bare
      >
        <Suspense
          fallback={
            <div className="grid h-full place-items-center">
              <Spinner />
            </div>
          }
        >
          <AssistantDrawerBody />
        </Suspense>
      </Drawer>
    </>
  );
}
