import { useTranslation } from 'react-i18next';
import { usePlatformModules } from '@/app/api/hooks';
import { useFormat } from '@/app/i18n/format';
import { useModuleName, useResolvedModules } from '@/app/useModules';
import type { Note, NoteTarget } from './api';

/** Translators for the notes vocabulary: object kinds, read-only reasons, fallback reasons. */
export function useNoteLabels() {
  const { t } = useTranslation('notes');
  const f = useFormat();
  const { modules } = useResolvedModules();
  const moduleName = useModuleName();
  // Disabled modules are not "resolved" for navigation, but their notes still name them.
  const platform = usePlatformModules();

  const kind = (value: string) => t(`kinds.${value}`, { defaultValue: value });
  // API reason keys look like "notes.target.module_disabled".
  const reason = (key: string | null) => (key ? t(key.replace(/^notes\./, ''), { defaultValue: key }) : '');
  const fallback = (key: string | null) => t(`fallback.${key ?? 'unknown'}`, { defaultValue: t('fallback.unknown') });
  const module = (key: string) => {
    const found = modules.find((m) => m.key === key);
    if (found) return moduleName(found);
    const info = platform.data?.find((m) => m.key === key);
    return info ? f.l10n(info.name) : key;
  };
  const target = (value: NoteTarget) => (value.label ? f.l10n(value.label) : value.id);
  const author = (note: Note) => note.author?.name ?? t('note.system');
  return { kind, reason, fallback, module, target, author };
}
