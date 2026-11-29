import { useMemo } from 'react';
import { useLocation } from 'react-router-dom';
import type { PageContext } from './api';

/**
 * What the user is looking at, read from the URL only (no module imports): the data map's
 * focused table, a catalog column, a source, a risk activity or an assessment. The assistant
 * sends it with each question and tailors its suggestions to it.
 */
export function pageContextOf(pathname: string, search: string): PageContext | null {
  const params = new URLSearchParams(search);
  const parts = pathname.split('/').filter(Boolean);
  if (parts[0] !== 'm') return null;
  const [, module, section, id] = parts;
  if (module === 'discovery') {
    if (section === 'map') {
      const focus = params.get('focus') ?? params.get('path')?.split(',')[0];
      if (focus) return { kind: 'map', id: focus };
      const trace = params.get('trace');
      if (trace) return { kind: 'column', id: trace };
      return null;
    }
    if (section === 'tables' && id) return { kind: 'table', id };
    if (section === 'catalog' && params.get('column_id')) return { kind: 'column', id: params.get('column_id') };
    if (section === 'catalog' && params.get('table_id')) return { kind: 'table', id: params.get('table_id') };
    if (section === 'value' && params.get('table_id')) return { kind: 'table', id: params.get('table_id') };
    if (section === 'sources' && id && id !== 'new') return { kind: 'source', id };
    return null;
  }
  if (module === 'risk') {
    if (section === 'activities' && id && id !== 'new') return { kind: 'activity', id };
    if (section === 'assessments' && id) return { kind: 'assessment', id };
  }
  return null;
}

export function usePageContext(): PageContext | null {
  const location = useLocation();
  return useMemo(() => pageContextOf(location.pathname, location.search), [location.pathname, location.search]);
}
