import { useTranslation } from 'react-i18next';

/**
 * Translated audit action. Core actions are labelled in common:audit_actions, module actions in
 * <module>:audit_actions (keys use "_" for "."). Unknown actions fall back to the raw string, left-to-right.
 */
export function AuditActionLabel({ action }: { action: string }) {
  const { t, i18n } = useTranslation();
  const coreKey = `common:audit_actions.${action.replace(/\./g, '_')}`;
  if (i18n.exists(coreKey)) return <>{t(coreKey)}</>;
  // Module actions ("discovery.source.created") may be labelled in the module's own namespace.
  const dot = action.indexOf('.');
  if (dot > 0) {
    const moduleKey = `${action.slice(0, dot)}:audit_actions.${action.slice(dot + 1).replace(/\./g, '_')}`;
    if (i18n.exists(moduleKey)) return <>{t(moduleKey)}</>;
  }
  return (
    <span dir="ltr" className="font-medium">
      {action}
    </span>
  );
}

/** Compact, value-free rendering of an audit summary object (it holds summaries, never raw values). */
export function AuditSummary({ summary }: { summary: Record<string, unknown> | null }) {
  if (!summary || Object.keys(summary).length === 0) return <span className="text-fg-subtle">—</span>;
  const entries = Object.entries(summary).slice(0, 4);
  return (
    <span dir="ltr" className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-fg-muted">
      {entries.map(([k, v]) => (
        <span key={k} className="max-w-64 truncate">
          <span className="text-fg-subtle">{k}=</span>
          {typeof v === 'object' ? JSON.stringify(v) : String(v)}
        </span>
      ))}
    </span>
  );
}
