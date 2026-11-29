import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ArrowUpRight, FilterX, MessageSquareText, MessagesSquare, Pin, Search, Sparkles, UserRound } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import {
  Badge,
  Banner,
  Button,
  Card,
  Drawer,
  EmptyState,
  Input,
  PageHeader,
  Pagination,
  Select,
  Skeleton,
  StatTile,
  TabPanel,
  Tabs,
  buttonClasses,
} from '@/components/ui';
import { NoteCard, NotesBadge, NotesPanel, useNoteLabels, useNotesList, useNotesSummary, useNoteTargets, type Note, type NotesFilters } from '@/components/notes';

type Tab = 'all' | 'queue' | 'pinned' | 'mine';
const TABS: Tab[] = ['all', 'queue', 'pinned', 'mine'];
const PAGE_SIZE = 20;

function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return debounced;
}

function TargetLine({ note, onOpen }: { note: Note; onOpen: () => void }) {
  const { t } = useTranslation('notes');
  const labels = useNoteLabels();
  const target = note.target;
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
      <Badge tone="neutral" variant="outline" size="sm">
        {labels.kind(target.kind)}
      </Badge>
      {target.restricted ? (
        <span className="text-fg-subtle">—</span>
      ) : target.href && target.state === 'active' ? (
        <Link to={target.href} className="inline-flex items-center gap-1 font-medium text-primary hover:underline" dir="auto">
          {labels.target(target)}
          <ArrowUpRight aria-hidden className="flip-rtl size-3.5" />
          <span className="sr-only">({t('page.open_object')})</span>
        </Link>
      ) : (
        <span className="font-medium text-fg" dir="auto">
          {labels.target(target)}
        </span>
      )}
      <span className="text-fg-subtle">· {labels.module(target.module)}</span>
      {target.state === 'read_only' && <span className="text-xs text-fg-subtle">· {labels.reason(target.reason)}</span>}
      {!target.restricted && (
        <span className="ms-auto inline-flex items-center gap-2">
          <NotesBadge objectRef={note.ref} onClick={onOpen} />
          <Button variant="link" size="sm" className="text-sm" onClick={onOpen}>
            {t('page.open_thread')}
          </Button>
        </span>
      )}
    </div>
  );
}

export default function NotesPage() {
  const { t } = useTranslation('notes');
  const f = useFormat();
  const labels = useNoteLabels();
  const [params, setParams] = useSearchParams();
  const tab = (TABS.includes(params.get('tab') as Tab) ? params.get('tab') : 'all') as Tab;
  const module = params.get('module') ?? '';
  const kind = params.get('kind') ?? '';
  const type = params.get('type') ?? '';
  const ref = params.get('ref') ?? '';
  const page = Math.max(1, Number(params.get('page') ?? 1) || 1);
  const [search, setSearch] = useState(params.get('q') ?? '');
  const q = useDebounced(search.trim());
  const [thread, setThread] = useState<Note | null>(null);

  const update = (changes: Record<string, string | null>) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [key, value] of Object.entries(changes)) {
          if (value) next.set(key, value);
          else next.delete(key);
        }
        if (!('page' in changes)) next.delete('page');
        return next;
      },
      { replace: true },
    );

  useEffect(() => {
    if ((params.get('q') ?? '') !== q) update({ q: q || null });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- sync the debounced search into the URL only
  }, [q]);

  const filters: NotesFilters = useMemo(
    () => ({
      ref: ref || undefined,
      module: module || undefined,
      target_kind: kind || undefined,
      kind: type === 'note' || type === 'ai_note' ? type : undefined,
      q: q || undefined,
      unconfirmed: tab === 'queue' || undefined,
      pinned: tab === 'pinned' || undefined,
      author: tab === 'mine' ? 'me' : undefined,
      page,
      page_size: PAGE_SIZE,
    }),
    [ref, module, kind, type, q, tab, page],
  );
  const list = useNotesList(filters);
  const summary = useNotesSummary();
  const targets = useNoteTargets();

  const readable = (targets.data ?? []).filter((x) => x.can_read);
  const moduleOptions = [...new Set(readable.map((x) => x.module))].map((m) => ({ value: m, label: labels.module(m) }));
  const kindOptions = [...new Set(readable.filter((x) => !module || x.module === module).map((x) => x.kind))].map((k) => ({
    value: k,
    label: labels.kind(k),
  }));
  const filtered = !!(module || kind || type || q || ref);
  const s = summary.data;

  const tabItems = [
    { value: 'all', label: t('page.tabs.all'), icon: <MessagesSquare aria-hidden className="size-4" />, count: s?.total },
    { value: 'queue', label: t('page.tabs.queue'), icon: <Sparkles aria-hidden className="size-4 text-ai" />, count: s?.unconfirmed },
    { value: 'pinned', label: t('page.tabs.pinned'), icon: <Pin aria-hidden className="size-4" />, count: s?.pinned },
    { value: 'mine', label: t('page.tabs.mine'), icon: <UserRound aria-hidden className="size-4" />, count: s?.mine },
  ];

  const empty = filtered
    ? { title: t('page.empty.filtered_title'), body: t('page.empty.filtered_body') }
    : { title: t(`page.empty.${tab}_title`), body: t(`page.empty.${tab}_body`) };

  return (
    <div className="flex flex-col gap-6">
      <PageHeader icon={<MessageSquareText />} title={t('page.title')} description={t('page.description')} />

      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <StatTile label={t('page.stats.total')} value={f.number(s?.total ?? 0)} loading={summary.isPending} />
        <StatTile
          label={t('page.stats.unconfirmed')}
          value={f.number(s?.unconfirmed ?? 0)}
          tone={s?.unconfirmed ? 'warning' : 'good'}
          loading={summary.isPending}
        />
        <StatTile label={t('page.stats.pinned')} value={f.number(s?.pinned ?? 0)} loading={summary.isPending} />
        <StatTile label={t('page.stats.mine')} value={f.number(s?.mine ?? 0)} loading={summary.isPending} />
      </div>

      <Banner tone="info">{t('page.how_to_read')}</Banner>

      <Card>
        <Tabs items={tabItems} value={tab} onValueChange={(v) => update({ tab: v === 'all' ? null : v })} label={t('page.title')}>
          {TABS.map((value) => (
            <TabPanel key={value} value={value} className="flex flex-col">
              <div role="search" aria-label={t('page.filters.label')} className="flex flex-wrap items-end gap-3 border-b border-line px-4 py-3">
                <div className="min-w-56 flex-1">
                  <Input
                    aria-label={t('page.filters.search')}
                    leading={<Search aria-hidden className="size-4" />}
                    placeholder={t('page.filters.search_placeholder')}
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    dir="auto"
                  />
                </div>
                <Select
                  aria-label={t('page.filters.module')}
                  className="w-48"
                  value={module}
                  placeholder={t('page.filters.any_module')}
                  options={moduleOptions}
                  onChange={(e) => update({ module: e.target.value || null, kind: null })}
                />
                <Select
                  aria-label={t('page.filters.kind')}
                  className="w-48"
                  value={kind}
                  placeholder={t('page.filters.any_kind')}
                  options={kindOptions}
                  onChange={(e) => update({ kind: e.target.value || null })}
                />
                <Select
                  aria-label={t('page.filters.type')}
                  className="w-48"
                  value={type}
                  placeholder={t('page.filters.any_type')}
                  options={[
                    { value: 'note', label: t('page.filters.type_note') },
                    { value: 'ai_note', label: t('page.filters.type_ai') },
                  ]}
                  onChange={(e) => update({ type: e.target.value || null })}
                />
                {filtered && (
                  <Button
                    variant="ghost"
                    icon={<FilterX aria-hidden className="size-4" />}
                    onClick={() => {
                      setSearch('');
                      update({ module: null, kind: null, type: null, q: null, ref: null });
                    }}
                  >
                    {t('page.filters.clear')}
                  </Button>
                )}
              </div>

              {list.isPending ? (
                <div className="flex flex-col gap-3 p-4">
                  <Skeleton className="h-28" />
                  <Skeleton className="h-28" />
                </div>
              ) : list.isError ? (
                <div className="p-4">
                  <Banner tone="danger">{t('page.load_error')}</Banner>
                </div>
              ) : list.data.items.length === 0 ? (
                <EmptyState
                  icon={tab === 'queue' ? <Sparkles /> : <MessageSquareText />}
                  title={empty.title}
                  description={empty.body}
                  action={
                    filtered ? undefined : tab === 'all' ? (
                      <Link to="/" className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
                        {t('common:nav.dashboard')}
                      </Link>
                    ) : undefined
                  }
                />
              ) : (
                <>
                  <ul className="flex flex-col gap-3 p-4">
                    {list.data.items.map((note) => (
                      <li key={note.id}>
                        <NoteCard
                          note={note}
                          compact={tab !== 'queue'}
                          context={<TargetLine note={note} onOpen={() => setThread(note)} />}
                        />
                      </li>
                    ))}
                  </ul>
                  <Pagination
                    page={list.data.page}
                    pageSize={list.data.page_size}
                    total={list.data.total}
                    onPageChange={(p) => update({ page: p > 1 ? String(p) : null })}
                  />
                </>
              )}
            </TabPanel>
          ))}
        </Tabs>
      </Card>

      <Drawer
        open={!!thread}
        onOpenChange={(open) => !open && setThread(null)}
        title={thread ? t('page.thread_title', { name: labels.target(thread.target) }) : ''}
        size="lg"
      >
        {thread && <NotesPanel objectRef={thread.ref} bare />}
      </Drawer>
    </div>
  );
}
