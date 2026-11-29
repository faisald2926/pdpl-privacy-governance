import type { ConnectionIn, Environment, Source, SourceIn, SourceKind, SslMode } from '../types';

export interface SourceFormValues {
  name: string;
  kind: SourceKind;
  owner: string;
  business_description: string;
  environment: Environment;
  access_limits: string;
  visible_to_roles: string[];
  sample_size: string;
  host: string;
  port: string;
  database: string;
  username: string;
  password: string;
  sslmode: SslMode | '';
  schemas: string;
}

export function initialValues(source?: Source): SourceFormValues {
  return {
    name: source?.name ?? '',
    kind: source?.kind ?? 'postgresql',
    owner: source?.owner ?? '',
    business_description: source?.business_description ?? '',
    environment: source?.environment ?? 'production',
    access_limits: source?.access_limits ?? '',
    visible_to_roles: source?.visible_to_roles ?? [],
    sample_size: String(source?.sample_size ?? 500),
    host: source?.connection?.host ?? '',
    port: source?.connection?.port != null ? String(source.connection.port) : '',
    database: source?.connection?.database ?? '',
    username: source?.connection?.username ?? '',
    password: '',
    sslmode: (source?.connection?.sslmode as SslMode | null) ?? '',
    schemas: source?.connection?.schemas.join(', ') ?? '',
  };
}

export function connectionFrom(v: SourceFormValues, keepPassword: boolean): ConnectionIn {
  return {
    host: v.host.trim(),
    port: v.port.trim() ? Number(v.port) : null,
    database: v.database.trim(),
    username: v.username.trim(),
    password: v.password ? v.password : keepPassword ? null : '',
    sslmode: v.sslmode || null,
    schemas: v.schemas
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean),
  };
}

export function toSourceIn(v: SourceFormValues): SourceIn {
  const isFile = v.kind === 'file';
  return {
    name: v.name.trim(),
    kind: v.kind,
    owner: v.owner.trim(),
    business_description: v.business_description.trim(),
    environment: v.environment,
    access_limits: v.access_limits.trim(),
    visible_to_roles: v.visible_to_roles,
    sample_size: Number(v.sample_size) || 500,
    connection: isFile ? null : connectionFrom(v, false),
  };
}
