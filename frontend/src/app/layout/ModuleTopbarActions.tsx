import { Suspense } from 'react';
import { useAuth } from '../auth/AuthProvider';
import { useResolvedModules } from '../useModules';

/**
 * Top-bar controls contributed by modules (manifest `topbarAction`), e.g. the assistant
 * launcher. Shown only while the module is usable (ready or degraded) and the user holds its
 * `topbarPermission`; a module that is removed, disabled or not yet loaded contributes nothing.
 */
export function ModuleTopbarActions() {
  const { modules } = useResolvedModules();
  const { can } = useAuth();
  const actions = modules.flatMap((m) => {
    const Action = m.manifest.topbarAction;
    const usable = m.status === 'ready' || m.status === 'degraded';
    const allowed = !m.manifest.topbarPermission || can(m.manifest.topbarPermission);
    return Action && usable && allowed ? [{ key: m.key, Action }] : [];
  });
  if (actions.length === 0) return null;
  return (
    <>
      {actions.map(({ key, Action }) => (
        <Suspense key={key} fallback={null}>
          <Action />
        </Suspense>
      ))}
    </>
  );
}
