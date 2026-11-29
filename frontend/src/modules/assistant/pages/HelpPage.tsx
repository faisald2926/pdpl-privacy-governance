import { useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { BookOpen, MessageSquareText } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Button, Card, PageHeader, Skeleton, cn } from '@/components/ui';
import { useHelpTopics } from '../api';
import { Markdown } from '../components/Markdown';
import { chat } from '../store';

/** "How Athar works": the curated knowledge base the assistant's platform_help tool cites. */
export default function HelpPage() {
  const { t } = useTranslation('assistant');
  const f = useFormat();
  const [params] = useSearchParams();
  const topics = useHelpTopics();
  const focus = params.get('topic');

  useEffect(() => {
    if (!focus || !topics.data) return;
    document.getElementById(`topic-${focus}`)?.scrollIntoView({ block: 'start' });
  }, [focus, topics.data]);

  return (
    <div className="flex flex-col">
      <PageHeader icon={<BookOpen />} title={t('help.title')} description={t('help.description')} />
      {topics.isPending ? (
        <div className="flex flex-col gap-4">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-32" />
          ))}
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[15rem_minmax(0,1fr)]">
          <nav aria-label={t('help.contents')} className="lg:sticky lg:top-24 lg:self-start">
            <ul className="flex flex-col gap-0.5 text-sm">
              {topics.data?.map((topic) => (
                <li key={topic.key}>
                  <a
                    href={`#topic-${topic.key}`}
                    className={cn(
                      'block rounded-md px-2.5 py-1.5 text-fg-muted transition-colors hover:bg-surface-3 hover:text-fg',
                      focus === topic.key && 'bg-primary-soft text-primary-strong',
                    )}
                  >
                    {f.l10n(topic.title)}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          <div className="flex flex-col gap-4">
            {topics.data?.map((topic) => (
              <Card
                key={topic.key}
                id={`topic-${topic.key}`}
                as="section"
                className={cn('scroll-mt-24 px-5 py-4', focus === topic.key && 'border-primary-line')}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <h2 className="text-md font-semibold text-fg">{f.l10n(topic.title)}</h2>
                  <Button
                    size="sm"
                    variant="ghost"
                    icon={<MessageSquareText aria-hidden />}
                    onClick={() => chat.openDrawer(f.l10n(topic.title))}
                  >
                    {t('help.ask')}
                  </Button>
                </div>
                <Markdown text={f.l10n(topic.body)} className="mt-2 text-sm" />
              </Card>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
