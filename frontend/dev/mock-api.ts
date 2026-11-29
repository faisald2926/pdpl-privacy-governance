/**
 * Development-only mock of the platform API (docs/api-platform.md), served by Vite in `--mode mock`.
 * It keeps state in memory, follows the error envelope and the X-Requested-With rule, and is never
 * part of the production build. Sign in as any seeded user (admin, officer, steward, pm, auditor)
 * with any password; the password "wrong" simulates bad credentials and "locked" a locked account.
 * MIZAN_MOCK_AI=1 simulates a connected local model.
 */
import { randomBytes, randomUUID } from 'node:crypto';
import type { IncomingMessage, ServerResponse } from 'node:http';
import type { Plugin } from 'vite';

type L10n = { en: string; ar: string };

const l = (en: string, ar: string): L10n => ({ en, ar });
const iso = (minutesAgo: number) => new Date(Date.now() - minutesAgo * 60_000).toISOString();

const CORE_PERMISSIONS = [
  { key: 'platform.modules.manage', module: 'core', name: l('Manage modules', 'إدارة الوحدات') },
  { key: 'platform.settings.manage', module: 'core', name: l('Manage platform settings', 'إدارة إعدادات المنصة') },
  { key: 'admin.users.manage', module: 'core', name: l('Manage users', 'إدارة المستخدمين') },
  { key: 'admin.roles.manage', module: 'core', name: l('Manage roles and permissions', 'إدارة الأدوار والصلاحيات') },
  { key: 'audit.read', module: 'core', name: l('Read the audit log', 'الاطلاع على سجل التدقيق') },
  { key: 'jobs.read', module: 'core', name: l('View background jobs', 'عرض المهام') },
];
const MODULE_PERMISSIONS = [
  { key: 'discovery.view', module: 'discovery', name: l('View the data catalog', 'عرض فهرس البيانات') },
  { key: 'discovery.scan', module: 'discovery', name: l('Connect sources and run scans', 'ربط المصادر وتشغيل الفحص') },
  { key: 'discovery.review', module: 'discovery', name: l('Confirm or correct classifications', 'تأكيد التصنيفات أو تصحيحها') },
  { key: 'risk.view', module: 'risk', name: l('View assessments', 'عرض التقييمات') },
  { key: 'risk.edit', module: 'risk', name: l('Create and edit assessments', 'إنشاء التقييمات وتعديلها') },
  { key: 'risk.approve', module: 'risk', name: l('Approve assessments', 'اعتماد التقييمات') },
];
const ALL_PERMS = [...CORE_PERMISSIONS, ...MODULE_PERMISSIONS].map((p) => p.key);

interface Role {
  key: string;
  name: L10n;
  description: L10n;
  permissions: string[];
  is_system: boolean;
}
const roles: Role[] = [
  { key: 'admin', name: l('Administrator', 'مسؤول المنصة'), description: l('Runs the platform; has every permission.', 'يدير المنصة ويملك جميع الصلاحيات.'), permissions: [...ALL_PERMS], is_system: true },
  {
    key: 'privacy_officer',
    name: l('Privacy officer', 'مسؤول الخصوصية'),
    description: l('The specialist who confirms and approves.', 'المختص الذي يؤكد ويعتمد.'),
    permissions: ['audit.read', 'jobs.read', ...MODULE_PERMISSIONS.map((p) => p.key)],
    is_system: true,
  },
  {
    key: 'data_steward',
    name: l('Data steward', 'أمين البيانات'),
    description: l('Connects sources and prepares the catalog.', 'يربط المصادر ويُعدّ الفهرس.'),
    permissions: ['jobs.read', 'discovery.view', 'discovery.scan', 'risk.view'],
    is_system: true,
  },
  {
    key: 'product_manager',
    name: l('Product manager', 'مدير المنتج'),
    description: l('Describes processing activities and prepares their assessments.', 'يصف أنشطة المعالجة ويُعدّ تقييماتها.'),
    permissions: ['risk.view', 'risk.edit', 'discovery.view'],
    is_system: true,
  },
  {
    key: 'auditor',
    name: l('Auditor', 'المدقق'),
    description: l('Reads everything, changes nothing.', 'يطّلع على كل شيء ولا يغيّر شيئاً.'),
    permissions: ['audit.read', 'discovery.view', 'risk.view'],
    is_system: true,
  },
];

interface User {
  id: string;
  username: string;
  display_name: string;
  email: string | null;
  roles: string[];
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
  locale: 'ar' | 'en';
  theme: 'light' | 'dark' | 'system';
}
const seedUsers: [string, string, string[]][] = [
  ['admin', 'مسؤول المنصة', ['admin']],
  ['officer', 'نورة العتيبي', ['privacy_officer']],
  ['steward', 'فهد الشهري', ['data_steward']],
  ['pm', 'Sara Al-Qahtani', ['product_manager']],
  ['auditor', 'خالد الدوسري', ['auditor']],
  ['r.alharbi', 'ريم الحربي', ['data_steward']],
  ['m.alzahrani', 'محمد الزهراني', ['product_manager']],
  ['l.alsubaie', 'لمى السبيعي', ['privacy_officer']],
  ['a.alghamdi', 'عبدالله الغامدي', ['data_steward', 'product_manager']],
  ['h.almutairi', 'هيا المطيري', ['auditor']],
  ['y.alanazi', 'Yousef Alanazi', ['product_manager']],
  ['o.alqahtani', 'عمر القحطاني', ['data_steward']],
];
const users: User[] = seedUsers.map(([username, display_name, r], i) => ({
  id: randomUUID(),
  username,
  display_name,
  email: `${username.replace(/\./g, '_')}@example.test`,
  roles: r,
  is_active: i !== 10,
  last_login_at: i % 4 === 3 ? null : iso(30 + i * 190),
  created_at: iso(60 * 24 * (40 - i)),
  locale: 'ar',
  theme: 'system',
}));

interface ModuleInfo {
  key: string;
  name: L10n;
  description: L10n;
  order: number;
  enabled: boolean;
  status: 'ready' | 'needs_setup' | 'degraded' | 'disabled';
  reason: { key: string; params: Record<string, unknown> } | null;
  setup_route: string | null;
  consumes: { capability: string; available: boolean }[];
  base: 'ready' | 'needs_setup' | 'degraded';
  baseReason: { key: string; params: Record<string, unknown> } | null;
}
const modules: ModuleInfo[] = [
  {
    key: 'discovery',
    name: l('Data discovery', 'اكتشاف البيانات'),
    description: l('Map and classify the fields in your databases.', 'استكشاف حقول قواعد البيانات وتصنيفها.'),
    order: 10,
    enabled: true,
    status: 'needs_setup',
    reason: null,
    setup_route: '/m/discovery',
    consumes: [],
    base: 'needs_setup',
    baseReason: { key: 'discovery.status.not_configured', params: {} },
  },
  {
    key: 'risk',
    name: l('Risk assessment', 'تقييم المخاطر'),
    description: l('Assess privacy risk and impact for each processing activity.', 'تقييم مخاطر الخصوصية وأثرها لكل نشاط معالجة.'),
    order: 20,
    enabled: true,
    status: 'degraded',
    reason: null,
    setup_route: null,
    consumes: [{ capability: 'catalog.query', available: false }],
    base: 'degraded',
    baseReason: { key: 'risk.status.catalog_missing', params: {} },
  },
];
function refreshModules() {
  for (const m of modules) {
    if (!m.enabled) {
      m.status = 'disabled';
      m.reason = { key: 'platform.module.disabled_by_admin', params: {} };
    } else {
      m.status = m.base;
      m.reason = m.baseReason;
    }
  }
}
refreshModules();

const settings = {
  ai: {
    provider: 'ollama',
    base_url: 'http://host.docker.internal:11434',
    timeout_s: 60,
    models: { 'discovery.classify_column': 'iKhalid/ALLaM:7b', 'risk.extract_facts': 'qwen3:8b' } as Record<string, string>,
  },
  retention: { samples_days: 30, audit_days: 1825 },
  locale_default: 'ar',
};

const ACTIONS: [string, string | null, string][] = [
  ['auth.login', null, 'session'],
  ['user.updated', null, 'user'],
  ['discovery.source.created', 'discovery', 'data_source'],
  ['risk.assessment.changed', 'risk', 'assessment'],
  ['discovery.column.confirmed', 'discovery', 'column'],
  ['role.permissions_updated', null, 'role'],
  ['risk.assessment.approved', 'risk', 'assessment'],
  ['auth.login_failed', null, 'session'],
  ['platform.settings_updated', null, 'settings'],
  ['module.disabled', null, 'module'],
];
interface AuditRow {
  id: string;
  at: string;
  actor: { id: string; username: string } | null;
  action: string;
  module: string | null;
  entity_type: string;
  entity_id: string;
  summary: Record<string, unknown>;
  request_id: string;
}
const audit: AuditRow[] = Array.from({ length: 64 }, (_, i): AuditRow => {
  const [action, module, entity_type] = ACTIONS[i % ACTIONS.length]!;
  const actor = users[i % 5]!;
  return {
    id: randomUUID(),
    at: iso(7 + i * 47),
    actor: action === 'auth.login_failed' ? null : { id: actor.id, username: actor.username },
    action,
    module,
    entity_type,
    entity_id: `${entity_type.slice(0, 3)}-${1000 + i}`,
    summary: action === 'user.updated' ? { fields: ['roles'] } : action === 'platform.settings_updated' ? { section: 'retention' } : { status: 'ok' },
    request_id: randomUUID(),
  };
});

const jobs = [
  { id: randomUUID(), kind: 'retention.purge', status: 'succeeded', attempts: 1, progress: 1, result: { deleted: 0 }, error: null },
  { id: randomUUID(), kind: 'discovery.scan', status: 'running', attempts: 1, progress: 0.42, result: null, error: null },
  { id: randomUUID(), kind: 'discovery.scan', status: 'retrying', attempts: 3, progress: 0.8, result: null, error: 'target-db: connection timed out' },
  { id: randomUUID(), kind: 'risk.reassess', status: 'queued', attempts: 0, progress: null, result: null, error: null },
  { id: randomUUID(), kind: 'discovery.scan', status: 'failed', attempts: 5, progress: 0.5, result: null, error: 'target-db: connection refused' },
];

const sessions = new Map<string, string>(); // token -> user id
const aiConnected = process.env.MIZAN_MOCK_AI === '1';

// ---------------------------------------------------------------------------

function send(res: ServerResponse, status: number, body?: unknown, headers: Record<string, string> = {}) {
  res.statusCode = status;
  for (const [k, v] of Object.entries(headers)) res.setHeader(k, v);
  if (body === undefined || status === 204) {
    res.end();
    return;
  }
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.end(JSON.stringify(body));
}

function fail(res: ServerResponse, status: number, code: string, params: Record<string, unknown> = {}) {
  send(res, status, { error: { code, message_key: `errors.${code}`, params, details: null } });
}

async function readBody(req: IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = [];
  for await (const c of req) chunks.push(c as Buffer);
  if (!chunks.length) return {};
  try {
    return JSON.parse(Buffer.concat(chunks).toString('utf8')) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function currentUser(req: IncomingMessage): User | null {
  const cookie = req.headers.cookie ?? '';
  const token = /(?:^|;\s*)mizan_session=([^;]+)/.exec(cookie)?.[1];
  const id = token ? sessions.get(token) : undefined;
  return users.find((u) => u.id === id && u.is_active) ?? null;
}

function permissionsOf(user: User): string[] {
  return [...new Set(user.roles.flatMap((r) => roles.find((x) => x.key === r)?.permissions ?? []))];
}

const me = (u: User) => ({
  id: u.id,
  username: u.username,
  display_name: u.display_name,
  email: u.email,
  roles: u.roles,
  permissions: permissionsOf(u),
  locale: u.locale,
  theme: u.theme,
});

const publicUser = (u: User) => ({
  id: u.id,
  username: u.username,
  display_name: u.display_name,
  email: u.email,
  roles: u.roles,
  is_active: u.is_active,
  last_login_at: u.last_login_at,
  created_at: u.created_at,
});

function page<T>(items: T[], url: URL, defaultSize = 25) {
  const p = Math.max(1, Number(url.searchParams.get('page') ?? 1));
  const size = Math.max(1, Number(url.searchParams.get('page_size') ?? defaultSize));
  return { items: items.slice((p - 1) * size, p * size), total: items.length, page: p, page_size: size };
}

function record(actor: User | null, action: string, entity_type: string, entity_id: string, summary: Record<string, unknown>, module: string | null = null) {
  audit.unshift({ id: randomUUID(), at: new Date().toISOString(), actor: actor ? { id: actor.id, username: actor.username } : null, action, module, entity_type, entity_id, summary, request_id: randomUUID() });
}

async function handle(req: IncomingMessage, res: ServerResponse) {
  const url = new URL(req.url ?? '/', 'http://mock');
  const path = url.pathname.replace(/\/+$/, '') || '/';
  const method = req.method ?? 'GET';
  await new Promise((r) => setTimeout(r, 120 + Math.random() * 180)); // realistic latency

  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method) && req.headers['x-requested-with'] !== 'mizan') {
    return fail(res, 403, 'csrf_header_missing');
  }

  // Public
  if (path === '/health') return send(res, 200, { status: 'ok', db: true, ai: aiConnected });
  if (path === '/platform/info') return send(res, 200, { name: l('Athar', 'أثر'), version: '0.1.0-mock', environment: 'development' });
  if (path === '/auth/login' && method === 'POST') {
    const body = await readBody(req);
    const user = users.find((u) => u.username === String(body.username ?? '').trim());
    if (body.password === 'locked') return fail(res, 423, 'account_locked', { minutes: 15 });
    if (!user || !body.password || body.password === 'wrong') {
      record(null, 'auth.login_failed', 'session', '-', { username_known: !!user });
      return fail(res, 401, 'invalid_credentials');
    }
    if (!user.is_active) return fail(res, 401, 'invalid_credentials');
    const token = randomBytes(24).toString('hex');
    sessions.set(token, user.id);
    user.last_login_at = new Date().toISOString();
    record(user, 'auth.login', 'session', token.slice(0, 8), {});
    return send(res, 200, { user: me(user) }, { 'Set-Cookie': `mizan_session=${token}; HttpOnly; SameSite=Strict; Path=/` });
  }

  const user = currentUser(req);
  if (!user) return fail(res, 401, 'not_authenticated');
  const perms = permissionsOf(user);
  const need = (p: string) => {
    if (perms.includes(p)) return true;
    fail(res, 403, 'forbidden');
    return false;
  };

  if (path === '/auth/logout' && method === 'POST') {
    for (const [t, id] of sessions) if (id === user.id) sessions.delete(t);
    return send(res, 204, undefined, { 'Set-Cookie': 'mizan_session=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict' });
  }
  if (path === '/auth/me' && method === 'GET') return send(res, 200, me(user));
  if (path === '/auth/me' && method === 'PATCH') {
    const body = await readBody(req);
    if (typeof body.display_name === 'string' && body.display_name.trim()) user.display_name = body.display_name.trim();
    if (body.locale === 'ar' || body.locale === 'en') user.locale = body.locale;
    if (body.theme === 'light' || body.theme === 'dark' || body.theme === 'system') user.theme = body.theme;
    return send(res, 200, me(user));
  }
  if (path === '/auth/change-password' && method === 'POST') {
    const body = await readBody(req);
    if (body.current_password === 'wrong') return fail(res, 400, 'invalid_current_password');
    record(user, 'user.password_changed', 'user', user.id, {});
    return send(res, 204);
  }

  if (path === '/platform/modules' && method === 'GET') {
    const access = (key: string) => perms.some((p) => p.startsWith(`${key}.`));
    return send(
      res,
      200,
      modules.map(({ base: _b, baseReason: _r, ...m }) => ({ ...m, can_access: access(m.key) })),
    );
  }
  const modMatch = /^\/platform\/modules\/([\w-]+)$/.exec(path);
  if (modMatch && method === 'PATCH') {
    if (!need('platform.modules.manage')) return;
    const m = modules.find((x) => x.key === modMatch[1]);
    if (!m) return fail(res, 404, 'module_not_found');
    const body = await readBody(req);
    m.enabled = !!body.enabled;
    refreshModules();
    record(user, m.enabled ? 'module.enabled' : 'module.disabled', 'module', m.key, { enabled: m.enabled });
    const { base: _b, baseReason: _r, ...info } = m;
    return send(res, 200, { ...info, can_access: true });
  }
  if (path === '/platform/dashboard') {
    const kpis: Record<string, unknown[]> = {
      discovery: [],
      risk: [
        { key: 'open', label: l('Open assessments', 'تقييمات مفتوحة'), value: 14, tone: 'neutral' },
        { key: 'high', label: l('High or very high', 'مرتفعة أو مرتفعة جداً'), value: 3, tone: 'danger' },
        { key: 'stale', label: l('Stale approvals', 'اعتمادات قديمة'), value: 2, tone: 'warning' },
      ],
    };
    const pending: Record<string, number> = { discovery: 0, risk: 6 };
    return send(res, 200, {
      modules: modules.map((m) => ({ key: m.key, status: m.status, kpis: kpis[m.key] ?? [], pending_reviews: pending[m.key] ?? 0 })),
      pending_total: Object.values(pending).reduce((a, b) => a + b, 0),
      recent_activity: audit.slice(0, 8),
    });
  }
  if (path === '/platform/settings' && method === 'GET') return send(res, 200, settings);
  if (path === '/platform/settings' && method === 'PUT') {
    if (!need('platform.settings.manage')) return;
    const body = await readBody(req);
    Object.assign(settings, body);
    record(user, 'platform.settings_updated', 'settings', 'platform', { sections: Object.keys(body) });
    return send(res, 200, settings);
  }
  if (path === '/ai/status') {
    return send(res, 200, {
      provider: 'ollama',
      connected: aiConnected,
      base_url: settings.ai.base_url,
      models_available: aiConnected
        ? [
            { name: 'iKhalid/ALLaM:7b', size_bytes: 4_368_000_000, family: 'llama', parameter_size: '7B', quantization: 'Q4_K_M' },
            { name: 'qwen3:8b', size_bytes: 5_200_000_000, family: 'qwen3', parameter_size: '8.2B', quantization: 'Q4_K_M' },
          ]
        : [],
      active: aiConnected ? settings.ai.models : {},
      error: aiConnected ? null : 'connection refused',
    });
  }
  if (path === '/ai/tasks') {
    return send(res, 200, [
      { key: 'discovery.classify_column', module: 'discovery', name: l('Classify a column', 'تصنيف عمود') },
      { key: 'risk.extract_facts', module: 'risk', name: l('Extract processing facts', 'استخراج حقائق المعالجة') },
    ]);
  }

  // Admin: users
  if (path === '/admin/users' && method === 'GET') {
    if (!need('admin.users.manage')) return;
    const q = (url.searchParams.get('q') ?? '').toLowerCase();
    const list = users.filter((u) => !q || [u.username, u.display_name, u.email ?? ''].some((s) => s.toLowerCase().includes(q)));
    return send(res, 200, page(list.map(publicUser), url));
  }
  if (path === '/admin/users' && method === 'POST') {
    if (!need('admin.users.manage')) return;
    const body = await readBody(req);
    if (users.some((u) => u.username === body.username)) return fail(res, 409, 'username_taken');
    const u: User = {
      id: randomUUID(),
      username: String(body.username),
      display_name: String(body.display_name),
      email: (body.email as string | null) ?? null,
      roles: (body.roles as string[]) ?? [],
      is_active: true,
      last_login_at: null,
      created_at: new Date().toISOString(),
      locale: 'ar',
      theme: 'system',
    };
    users.push(u);
    record(user, 'user.created', 'user', u.id, { roles: u.roles });
    return send(res, 201, publicUser(u));
  }
  const userMatch = /^\/admin\/users\/([\w-]+)(\/reset-password)?$/.exec(path);
  if (userMatch) {
    if (!need('admin.users.manage')) return;
    const target = users.find((u) => u.id === userMatch[1]);
    if (!target) return fail(res, 404, 'not_found');
    if (userMatch[2] && method === 'POST') {
      record(user, 'user.password_reset', 'user', target.id, {});
      return send(res, 200, { temporary_password: randomBytes(9).toString('base64url') });
    }
    if (method === 'PATCH') {
      const body = await readBody(req);
      if (body.is_active === false && target.id === user.id) return fail(res, 409, 'last_admin');
      Object.assign(target, Object.fromEntries(Object.entries(body).filter(([k]) => ['display_name', 'email', 'roles', 'is_active'].includes(k))));
      record(user, 'user.updated', 'user', target.id, { fields: Object.keys(body) });
      return send(res, 200, publicUser(target));
    }
  }

  // Admin: roles & permissions
  if (path === '/admin/roles') return need('admin.roles.manage') && send(res, 200, roles);
  if (path === '/admin/permissions') return need('admin.roles.manage') && send(res, 200, [...CORE_PERMISSIONS, ...MODULE_PERMISSIONS]);
  const roleMatch = /^\/admin\/roles\/([\w-]+)\/permissions$/.exec(path);
  if (roleMatch && method === 'PUT') {
    if (!need('admin.roles.manage')) return;
    const role = roles.find((r) => r.key === roleMatch[1]);
    if (!role) return fail(res, 404, 'role_not_found');
    const body = await readBody(req);
    role.permissions = role.key === 'admin' ? [...ALL_PERMS] : ((body.permissions as string[]) ?? []);
    record(user, 'role.permissions_updated', 'role', role.key, { count: role.permissions.length });
    return send(res, 200, role);
  }

  // Audit & jobs
  if (path === '/audit') {
    if (!need('audit.read')) return;
    const p = url.searchParams;
    const list = audit.filter(
      (a) =>
        (!p.get('actor') || a.actor?.username.includes(p.get('actor')!)) &&
        (!p.get('action') || a.action.includes(p.get('action')!)) &&
        (!p.get('entity_type') || a.entity_type === p.get('entity_type')) &&
        (!p.get('module') || (p.get('module') === 'core' ? a.module === null : a.module === p.get('module'))) &&
        (!p.get('date_from') || a.at >= p.get('date_from')!) &&
        (!p.get('date_to') || a.at.slice(0, 10) <= p.get('date_to')!),
    );
    return send(res, 200, page(list, url, 50));
  }
  if (path === '/audit/verify') return need('audit.read') && send(res, 200, { valid: true, checked: audit.length, first_broken_id: null });
  if (path === '/jobs') {
    if (!need('jobs.read')) return;
    const p = url.searchParams;
    const list = jobs.filter((j) => (!p.get('kind') || j.kind.includes(p.get('kind')!)) && (!p.get('status') || j.status === p.get('status')));
    return send(res, 200, page(list, url));
  }
  const jobMatch = /^\/jobs\/([\w-]+)$/.exec(path);
  if (jobMatch) {
    const job = jobs.find((j) => j.id === jobMatch[1]);
    return job ? send(res, 200, job) : fail(res, 404, 'not_found');
  }

  return fail(res, 404, 'not_found');
}

export function mockApi(): Plugin {
  return {
    name: 'mizan-mock-api',
    apply: 'serve',
    configureServer(server) {
      server.config.logger.info('  Athar mock API enabled on /api (in-memory, development only)');
      server.middlewares.use('/api', (req, res) => {
        handle(req, res).catch((err: unknown) => {
          server.config.logger.error(String(err));
          fail(res, 500, 'server_error');
        });
      });
    },
  };
}
