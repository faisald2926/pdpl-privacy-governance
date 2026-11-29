import { useMemo, useState } from 'react';
import { PlugZap } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { Banner, Button, Card, CardBody, CardHeader, CopyButton, FormField, Input, SegmentedControl, toast } from '@/components/ui';
import { useTestSource } from '../../api';
import { useErrorText } from '../../lib/text';
import type { SourceDetail } from '../../types';
import { ConnectionCheckResult } from '../ConnectionCheckResult';

/* "Set up read-only access": copyable SQL that creates a role with SELECT only on the chosen schemas, then the
 * connection test and how to read its result. Nothing here is sent anywhere: the SQL is built in the browser. */

type Engine = 'postgresql' | 'mysql' | 'mssql';

const SAFE = /^[A-Za-z_][A-Za-z0-9_]{0,62}$/;

function ident(value: string, engine: Engine): string {
  const v = value.trim();
  if (SAFE.test(v)) return v;
  if (engine === 'mysql') return `\`${v.replace(/`/g, '``')}\``;
  if (engine === 'mssql') return `[${v.replace(/]/g, ']]')}]`;
  return `"${v.replace(/"/g, '""')}"`;
}

function setupSql(engine: Engine, role: string, database: string, schemas: string[], comments: Record<string, string>): string {
  const r = ident(role || 'mizan_reader', engine);
  const db = ident(database || 'your_database', engine);
  const list = schemas.length ? schemas : [engine === 'mssql' ? 'dbo' : engine === 'mysql' ? database || 'your_database' : 'public'];
  const pw = "'<choose a strong password>'";
  if (engine === 'postgresql') {
    return [
      `-- ${comments.role}`,
      `CREATE ROLE ${r} LOGIN PASSWORD ${pw};`,
      `ALTER ROLE ${r} SET default_transaction_read_only = on;`,
      `GRANT CONNECT ON DATABASE ${db} TO ${r};`,
      '',
      `-- ${comments.schemas}`,
      ...list.flatMap((s) => {
        const sc = ident(s, engine);
        return [
          `GRANT USAGE ON SCHEMA ${sc} TO ${r};`,
          `GRANT SELECT ON ALL TABLES IN SCHEMA ${sc} TO ${r};`,
          `ALTER DEFAULT PRIVILEGES IN SCHEMA ${sc} GRANT SELECT ON TABLES TO ${r};`,
        ];
      }),
      '',
      `-- ${comments.nothing}`,
      `REVOKE CREATE ON SCHEMA public FROM ${r};`,
    ].join('\n');
  }
  if (engine === 'mysql') {
    const user = `'${(role || 'mizan_reader').replace(/'/g, "''")}'@'<athar host>'`;
    return [
      `-- ${comments.role}`,
      `CREATE USER ${user} IDENTIFIED BY ${pw};`,
      '',
      `-- ${comments.schemas}`,
      ...list.map((s) => `GRANT SELECT, SHOW VIEW ON ${ident(s, engine)}.* TO ${user};`),
      '',
      `-- ${comments.check}`,
      `SHOW GRANTS FOR ${user};`,
    ].join('\n');
  }
  return [
    `-- ${comments.role}`,
    `CREATE LOGIN ${r} WITH PASSWORD = ${pw};`,
    `USE ${db};`,
    `CREATE USER ${r} FOR LOGIN ${r};`,
    '',
    `-- ${comments.schemas}`,
    ...list.flatMap((s) => {
      const sc = ident(s, engine);
      return [`GRANT SELECT ON SCHEMA::${sc} TO ${r};`, `GRANT VIEW DEFINITION ON SCHEMA::${sc} TO ${r};`];
    }),
    '',
    `-- ${comments.nothing_mssql}`,
  ].join('\n');
}

export function SetupGuide({ source }: { source: SourceDetail }) {
  const { t } = useTranslation('discovery');
  const { can } = useAuth();
  const errorText = useErrorText();
  const test = useTestSource(source.id);
  const initialEngine: Engine = source.kind === 'mysql' || source.kind === 'mssql' ? source.kind : 'postgresql';
  const [engine, setEngine] = useState<Engine>(initialEngine);
  const [role, setRole] = useState(source.connection?.username || 'mizan_reader');
  const [database, setDatabase] = useState(source.connection?.database || '');
  const [schemas, setSchemas] = useState((source.connection?.schemas ?? []).join(', '));
  const list = useMemo(
    () =>
      schemas
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
    [schemas],
  );
  const sql = setupSql(engine, role, database, list, {
    role: t('guide.sql_role'),
    schemas: t('guide.sql_schemas'),
    nothing: t('guide.sql_nothing'),
    nothing_mssql: t('guide.sql_nothing_mssql'),
    check: t('guide.sql_check'),
  });
  const check = test.data ?? source.connection_check;
  const runTest = async () => {
    try {
      await test.mutateAsync();
    } catch (err) {
      toast.error(errorText(err));
    }
  };
  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader title={t('guide.title')} description={t('guide.description')} />
        <CardBody className="flex flex-col gap-4">
          <SegmentedControl<Engine>
            label={t('guide.engine')}
            value={engine}
            onChange={setEngine}
            options={[
              { value: 'postgresql', label: 'PostgreSQL' },
              { value: 'mysql', label: 'MySQL' },
              { value: 'mssql', label: 'SQL Server' },
            ]}
          />
          <div className="grid gap-3 md:grid-cols-3">
            <FormField label={t('guide.role')} help={t('guide.role_help')}>
              <Input dir="ltr" value={role} onChange={(e) => setRole(e.target.value)} />
            </FormField>
            <FormField label={t('form.database')}>
              <Input dir="ltr" value={database} onChange={(e) => setDatabase(e.target.value)} />
            </FormField>
            <FormField label={t('form.schemas')} help={t('guide.schemas_help')}>
              <Input dir="ltr" value={schemas} onChange={(e) => setSchemas(e.target.value)} placeholder="crm, sales" />
            </FormField>
          </div>
          <div className="relative">
            <pre dir="ltr" className="overflow-x-auto rounded-lg border border-line bg-surface-2 p-4 text-start font-mono text-xs leading-relaxed text-fg">
              <code>{sql}</code>
            </pre>
            <div className="absolute end-2 top-2">
              <CopyButton value={sql} />
            </div>
          </div>
          <ul className="flex list-disc flex-col gap-1 ps-5 text-sm text-fg-muted">
            <li>{t('guide.note_password')}</li>
            <li>{t('guide.note_least')}</li>
            <li>{t('guide.note_ssl')}</li>
            <li>{t('guide.note_dba')}</li>
          </ul>
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title={t('guide.test_title')}
          description={t('guide.test_description')}
          actions={
            can('discovery.manage_sources') && source.kind !== 'file' ? (
              <Button variant="secondary" icon={<PlugZap aria-hidden />} onClick={runTest} loading={test.isPending}>
                {t('actions.test_connection')}
              </Button>
            ) : undefined
          }
        />
        <CardBody className="flex flex-col gap-4">
          <ul className="flex flex-col gap-2 text-sm">
            <li className="flex gap-2">
              <span aria-hidden className="mt-1.5 size-2 shrink-0 rounded-full bg-success" />
              <span>{t('guide.result_ok')}</span>
            </li>
            <li className="flex gap-2">
              <span aria-hidden className="mt-1.5 size-2 shrink-0 rounded-full bg-warning" />
              <span>{t('guide.result_write')}</span>
            </li>
            <li className="flex gap-2">
              <span aria-hidden className="mt-1.5 size-2 shrink-0 rounded-full bg-danger" />
              <span>{t('guide.result_failed')}</span>
            </li>
          </ul>
          {check ? <ConnectionCheckResult check={check} /> : <Banner tone="info">{t('guide.not_tested')}</Banner>}
          {!can('discovery.manage_sources') && <p className="text-xs text-fg-muted">{t('guide.test_permission')}</p>}
        </CardBody>
      </Card>
    </div>
  );
}
