import { Link } from 'react-router-dom';
import { ArrowRight, Lock, MessageSquareText, Sparkles, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { apiClient } from '@/app/apiClient';
import { useDashboard } from '@/app/api/hooks';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { useModuleReason, useResolvedModules } from '@/app/useModules';
import { Button, Card, ModuleStatusBadge, buttonClasses, cn } from '@/components/ui';
import { OPEN_EVENT, type OpenDetail } from '../events';

// Loaded with the shell (through home-entry.ts), so it stays free of the chat store and the
// module's API: the (lazy) top-bar launcher opens the drawer through a window event.
function openAssistant(draft?: string) {
  window.dispatchEvent(new CustomEvent<OpenDetail>(OPEN_EVENT, { detail: { draft } }));
}

/**
 * The assistant on the home page: an entry across both modules (not a third module card), with
 * two questions tailored to the catalog and the register, a one-click "Ask" and the usage figures.
 * Hidden when the user may not use the assistant; greyed with the reason when it is switched off.
 */
export default function AssistantHomeEntry() {
  const { t, i18n } = useTranslation('assistant');
  const f = useFormat();
  const { can } = useAuth();
  const { modules } = useResolvedModules();
  const reasonOf = useModuleReason();
  const dashboard = useDashboard();
  const module = modules.find((m) => m.key === 'assistant');
  const usable = !!module && (module.status === 'ready' || module.status === 'degraded');
  const allowed = can('assistant.use');
  const locale = i18n.language === 'en' ? 'en' : 'ar';
  const suggestions = useQuery({
    queryKey: ['assistant', 'suggestions', '', '', locale],
    queryFn: () => apiClient.get<{ context: string; questions: string[] }>('/m/assistant/suggestions', { query: { locale } }),
    enabled: usable && allowed,
    staleTime: 60_000,
    meta: { silentError: true },
  });

  if (!module?.info || !allowed || module.status === 'unknown') return null;
  const summary = dashboard.data?.modules.find((m) => m.key === 'assistant');
  const reason = reasonOf(module);
  const questions = (suggestions.data?.questions ?? []).slice(0, 3);

  return (
    <Card as="article" tone={usable ? 'default' : 'muted'} className="overflow-hidden" aria-labelledby="assistant-entry-title">
      {/* Narrow: description and actions side by side, questions below; wide: one row of three. */}
      <div className="grid gap-x-6 gap-y-4 p-5 sm:grid-cols-[minmax(0,1fr)_auto] xl:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)_auto] xl:items-center">
        <div className="flex min-w-0 items-start gap-3">
          <span
            className={cn(
              'grid size-10 shrink-0 place-items-center rounded-lg border [&_svg]:size-5',
              usable ? 'border-ai-line bg-ai-soft text-ai' : 'border-line bg-surface-3 text-fg-subtle',
            )}
          >
            <MessageSquareText aria-hidden />
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 id="assistant-entry-title" className="text-md font-semibold text-fg">
                {t('entry.title')}
              </h3>
              {module.status !== 'ready' && <ModuleStatusBadge value={module.status} />}
            </div>
            <p className="mt-0.5 text-sm text-fg-muted">{t('entry.description')}</p>
            {summary && summary.kpis.length > 0 && (
              <dl className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-muted">
                {summary.kpis.slice(0, 3).map((kpi) => (
                  <div key={kpi.key} className="flex items-baseline gap-1">
                    <dt>{f.l10n(kpi.label)}</dt>
                    <dd className="num font-semibold text-fg">
                      {typeof kpi.value === 'number' ? f.number(kpi.value) : kpi.value}
                      {kpi.unit}
                    </dd>
                  </div>
                ))}
              </dl>
            )}
          </div>
        </div>

        {usable ? (
          questions.length > 0 ? (
            <ul className="flex min-w-0 flex-col gap-1.5 sm:order-3 sm:col-span-2 xl:order-none xl:col-span-1" aria-label={t('entry.suggested')}>
              {questions.map((q) => (
                <li key={q} className="min-w-0">
                  <button
                    type="button"
                    dir="auto"
                    onClick={() => openAssistant(q)}
                    className="flex w-full min-w-0 items-center gap-2 rounded-md border border-line px-3 py-1.5 text-start text-sm text-fg-muted transition-colors hover:border-primary-line hover:bg-primary-soft hover:text-fg"
                  >
                    <Sparkles aria-hidden className="size-3.5 shrink-0 text-ai" />
                    <span className="truncate">{q}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-fg-muted sm:order-3 sm:col-span-2 xl:order-none xl:col-span-1">{t('entry.hint')}</p>
          )
        ) : (
          <p className="flex items-start gap-2 text-sm text-fg-muted sm:col-span-2 xl:col-span-1">
            <Lock aria-hidden className="mt-0.5 size-4 shrink-0" />
            {reason}
          </p>
        )}

        {usable && (
          <div className="flex flex-wrap items-center gap-2 sm:order-2 sm:flex-col sm:items-stretch xl:order-none">
            <Button onClick={() => openAssistant()} icon={<MessageSquareText aria-hidden />}>
              {t('card.ask')}
            </Button>
            <Link to="/m/assistant" className={buttonClasses({ variant: 'ghost', size: 'sm' })}>
              {t('card.history')}
              <ArrowRight aria-hidden className="flip-rtl size-4" />
            </Link>
          </div>
        )}
      </div>
      {module.status === 'degraded' && reason && (
        <p className="flex items-start gap-2 border-t border-line px-5 py-2.5 text-xs text-warning-strong">
          <TriangleAlert aria-hidden className="mt-px size-3.5 shrink-0" />
          {reason}
        </p>
      )}
    </Card>
  );
}
