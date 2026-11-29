import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Banner } from '@/components/ui';
import { useConnectorErrorText } from '../lib/text';
import type { ConnectionCheck } from '../types';

/** Explains a connection test: reachable, forced read-only, and whether the role could write. */
export function ConnectionCheckResult({ check }: { check: ConnectionCheck }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const errorText = useConnectorErrorText();
  if (!check.ok) {
    return (
      <Banner tone="danger" title={t('connection.failed_title')}>
        {errorText(check.error)}
      </Banner>
    );
  }
  const privileges = check.write_privileges.map((p) => {
    const [key, value] = p.split(':');
    return t(`connection.privileges.${key}`, { value: value ?? '', defaultValue: p });
  });
  return (
    <div className="flex flex-col gap-3">
      <Banner tone="success" title={t('connection.ok_title')}>
        {t('connection.ok_body', {
          version: check.server_version || '—',
          tables: f.number(check.tables),
          latency: f.number(check.latency_ms),
        })}
        {check.read_only && <span className="mt-1 block">{t('connection.read_only_enforced')}</span>}
      </Banner>
      {check.can_write && (
        <Banner tone="warning" title={t('connection.can_write_title')}>
          <p>{t('connection.can_write_body')}</p>
          {privileges.length > 0 && <p className="mt-1">{f.list(privileges)}</p>}
        </Banner>
      )}
      {check.warnings
        .filter((w) => w !== 'role_can_write')
        .map((w) => (
          <Banner key={w} tone="info">
            {t(`connection.warnings.${w}`, { defaultValue: w })}
          </Banner>
        ))}
    </div>
  );
}
