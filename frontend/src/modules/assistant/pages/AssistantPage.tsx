import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { BookOpen, History, MessageSquareText, Settings2, SquarePen, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Button, ConfirmDialog, IconButton, PageHeader, Skeleton, buttonClasses, cn, toast } from '@/components/ui';
import { useAssistantMeta, useConversation, useConversations, useDeleteConversation, useDeleteHistory } from '../api';
import { ChatPanel } from '../components/ChatPanel';
import { usePageContext } from '../pageContext';
import { chat, chatSnapshot, useChatState } from '../store';

/** Full page: the active conversation, with the user's history beside it. */
export default function AssistantPage() {
  const { t } = useTranslation('assistant');
  const f = useFormat();
  const [params, setParams] = useSearchParams();
  const meta = useAssistantMeta();
  const conversations = useConversations();
  const state = useChatState();
  const page = usePageContext();
  const requested = params.get('c');
  const detail = useConversation(requested && requested !== state.conversationId ? requested : null);
  const deleteOne = useDeleteConversation();
  const deleteAll = useDeleteHistory();
  const [confirmAll, setConfirmAll] = useState(false);
  const [confirmOne, setConfirmOne] = useState<string | null>(null);

  useEffect(() => {
    if (detail.data && detail.data.id !== chatSnapshot().conversationId) chat.load(detail.data);
  }, [detail.data]);

  // Keep the URL on the active conversation, so it can be bookmarked or shared with oneself.
  useEffect(() => {
    if (state.conversationId && state.conversationId !== params.get('c')) {
      setParams({ c: state.conversationId }, { replace: true });
    }
  }, [state.conversationId, params, setParams]);

  const open = (id: string) => setParams({ c: id });
  const startNew = () => {
    chat.newConversation();
    setParams({}, { replace: true });
  };

  const retention = meta.data?.retention_days;

  return (
    <div className="flex flex-col">
      <PageHeader
        icon={<MessageSquareText />}
        title={t('page.title')}
        description={t('page.description')}
        actions={
          <>
            {meta.data?.can_manage && (
              <Link to="/m/assistant/settings" className={buttonClasses({ variant: 'ghost', size: 'md' })}>
                <Settings2 aria-hidden className="size-4" />
                {t('page.settings_link')}
              </Link>
            )}
            <Link to="/m/assistant/help" className={buttonClasses({ variant: 'secondary', size: 'md' })}>
              <BookOpen aria-hidden className="size-4" />
              {t('page.help_link')}
            </Link>
          </>
        }
      />
      <div className="grid min-h-0 gap-4 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <aside
          className="flex min-h-0 flex-col rounded-lg border border-line bg-surface max-lg:order-2 lg:h-[calc(100dvh-13rem)] lg:min-h-[30rem]"
          aria-label={t('page.history_title')}
        >
          <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-3">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-fg">
              <History aria-hidden className="size-4 text-fg-muted" />
              {t('page.history_title')}
            </h2>
            <IconButton size="sm" variant="ghost" label={t('panel.new')} icon={<SquarePen aria-hidden />} onClick={startNew} />
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-2 max-lg:max-h-56">
            {conversations.isPending ? (
              <div className="flex flex-col gap-2 p-2">
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} className="h-10" />
                ))}
              </div>
            ) : (conversations.data ?? []).length === 0 ? (
              <p className="px-2 py-3 text-sm text-fg-muted">{t('page.history_empty')}</p>
            ) : (
              <ul className="flex flex-col gap-0.5">
                {conversations.data?.map((c) => (
                  <li key={c.id} className="group flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => open(c.id)}
                      aria-current={state.conversationId === c.id ? 'true' : undefined}
                      className={cn(
                        'min-w-0 flex-1 rounded-md px-2.5 py-2 text-start transition-colors hover:bg-surface-3',
                        state.conversationId === c.id && 'bg-primary-soft text-primary-strong',
                      )}
                    >
                      <span dir="auto" className="block truncate text-sm text-fg">
                        {c.title}
                      </span>
                      <span className="block text-xs text-fg-subtle">{f.relative(c.last_message_at)}</span>
                    </button>
                    <IconButton
                      size="sm"
                      variant="ghost"
                      label={t('page.delete')}
                      icon={<Trash2 aria-hidden />}
                      className="opacity-60 group-hover:opacity-100 focus-visible:opacity-100"
                      onClick={() => setConfirmOne(c.id)}
                    />
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="flex flex-col gap-2 border-t border-line px-4 py-3">
            {retention !== undefined && <p className="text-xs text-fg-muted">{t('page.retention', { count: retention, formatted: f.number(retention) })}</p>}
            <Button
              variant="ghost"
              size="sm"
              className="-ms-2 self-start text-danger-strong"
              icon={<Trash2 aria-hidden />}
              disabled={(conversations.data ?? []).length === 0}
              onClick={() => setConfirmAll(true)}
            >
              {t('page.delete_all')}
            </Button>
          </div>
        </aside>
        <section className="flex h-[70dvh] min-h-[28rem] flex-col rounded-lg border border-line bg-surface lg:h-[calc(100dvh-13rem)] lg:min-h-[30rem]">
          <ChatPanel variant="page" meta={meta.data} page={page} />
        </section>
      </div>

      <ConfirmDialog
        open={confirmOne !== null}
        onOpenChange={(value) => !value && setConfirmOne(null)}
        title={t('page.delete_confirm_title')}
        description={t('page.delete_confirm_body')}
        confirmLabel={t('page.delete')}
        tone="danger"
        onConfirm={async () => {
          if (!confirmOne) return;
          await deleteOne.mutateAsync(confirmOne);
          chat.forget(confirmOne);
          if (params.get('c') === confirmOne) setParams({}, { replace: true });
          setConfirmOne(null);
          toast.success(t('page.deleted'));
        }}
      />
      <ConfirmDialog
        open={confirmAll}
        onOpenChange={setConfirmAll}
        title={t('page.delete_all_confirm_title')}
        description={t('page.delete_all_confirm_body')}
        confirmLabel={t('page.delete_all')}
        tone="danger"
        onConfirm={async () => {
          await deleteAll.mutateAsync();
          chat.newConversation();
          setParams({}, { replace: true });
          setConfirmAll(false);
          toast.success(t('page.deleted_all'));
        }}
      />
    </div>
  );
}
