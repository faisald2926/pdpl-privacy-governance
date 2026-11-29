# Athar: web app

The bilingual (Arabic first, English) single-page app for Athar | أثر. It follows the frontend contract in [`docs/architecture.md` §5](../docs/architecture.md) and talks only to the platform API described in [`docs/api-platform.md`](../docs/api-platform.md).

Stack: React 18, TypeScript (strict), Vite, Tailwind CSS 4, React Router 6, TanStack Query 5, react-i18next, lucide-react, Recharts, Radix primitives (headless, for dialogs, menus, tooltips, tabs, switches and checkboxes) and the self-hosted IBM Plex Sans Arabic font. Nothing is loaded from a CDN at runtime.

## Run it

```sh
npm ci
npm run dev        # http://localhost:5173, proxies /api to the API on http://localhost:8000
npm run dev:mock   # same UI against an in-memory mock of the platform API (no backend needed)
npm run lint       # ESLint + i18n parity check
npm run typecheck
npm run build      # type-checks, then writes dist/
```

Definition of done for frontend changes: `npm run lint && npm run typecheck && npm run build`.

**Mock mode** (`dev/mock-api.ts`, development only, never bundled): sign in as `admin`, `officer`, `steward`, `pm` or `auditor` with any password. The password `wrong` simulates bad credentials and `locked` a locked account. Set `MIZAN_MOCK_AI=1` to simulate a connected local model. The mock starts Discovery as needing set-up and Risk as degraded, and an administrator can turn either off, so every greyed-out state can be reviewed.

**Docker**: `Dockerfile` builds the app and serves it with nginx on port 80 (compose publishes it on 8080). `nginx.conf` serves the SPA with an `index.html` fallback, proxies `/api/` to `http://api:8000` (resolved at request time, so nginx starts before the API), gzips text assets, caches hashed `/assets/*` for a year and never caches `index.html`. `nginx-security-headers.conf` sets a CSP that allows only same-origin scripts, fonts and API calls, plus `nosniff`, `DENY` framing, `no-referrer` and a restrictive `Permissions-Policy`. The theme bootstrap is an external file (`public/theme-init.js`) because the CSP forbids inline scripts.

## Structure

```
src/
  main.tsx                 entry: fonts, styles, i18n, <App/>
  app/                     the shell
    App.tsx                providers: Query, Theme, Auth, Direction, Tooltip, Router, Toaster
    router.tsx             routes; module routes are generated from manifests under /m/<key>
    apiClient.ts           typed fetch wrapper (see "API access")
    queryClient.ts         TanStack Query defaults + translated error toasts
    api/types.ts           contract types (keep in sync with docs/api-platform.md)
    api/hooks.ts           core queries: modules, dashboard, AI status, platform info
    auth/                  AuthProvider (/api/auth/me, login, logout, preferences), guards, permissions
    i18n/                  i18next bootstrap, Intl formatters (useFormat)
    theme/                 light / dark / system
    layout/                AppLayout, Sidebar, Topbar controls, Wordmark
    module-kit/            ModuleGate (status-aware wrapper) and ModuleOverview (standard landing page)
    modules.ts             ModuleManifest type + loader (import.meta.glob)
    homeEntries.ts         home-page extension point for entry cards that are not modules
    useModules.ts          manifests joined with live status from /api/platform/modules
  components/ui/           the design system: the only place for generic UI primitives
  i18n/{ar,en}/*.json      core namespaces: common, auth, dashboard, account, admin, errors, labels
  modules/<key>/           one folder per module (see below)
  pages/                   login, dashboard, account, 404, route errors, admin/*
  styles/                  tokens.css (colour tokens), index.css (Tailwind theme, base styles)
dev/mock-api.ts            development mock of the platform API
scripts/check-i18n.mjs     fails when ar/en keys differ or taxonomy labels drift
```

## Modules

A module's UI lives in `src/modules/<key>/` and exports a `ModuleManifest` from `index.ts`:

```ts
const manifest: ModuleManifest = {
  key: 'discovery',                       // same key as the backend module
  icon: ScanSearch,                       // lucide icon
  navLabelKey: 'nav.label',               // key inside the module's own namespace
  order: 10,                              // fallback order; the API's order wins
  routes: [
    { path: '', element: lazy(() => import('./pages/OverviewPage')) },
    { path: 'columns/:id', element: lazy(() => import('./pages/ColumnPage')), crumbKey: 'crumbs.column', permission: 'discovery.view' },
  ],
  dashboardCard: undefined,               // optional custom card for the overview page
  i18n: { ar, en },                       // becomes the i18next namespace "discovery"
};
export default manifest;
```

- **Add a module**: create the folder with `index.ts`, `pages/`, `components/`, `api.ts` (TanStack Query hooks, query keys under `[moduleKey, ...]`) and `i18n/{ar,en}.json`. Nothing in the shell needs editing: the loader picks it up with `import.meta.glob('../modules/*/index.ts', { eager: true })`, mounts its routes under `/m/<key>`, adds it to the sidebar and the dashboard, and registers its translations.
- **Remove a module**: delete the folder.
- A module that the API reports but this build lacks, or the reverse, is ignored. Nav items and dashboard cards follow the live status: `needs_setup` is greyed with a plug icon, `degraded` shows a warning and a banner listing missing connections, `disabled` is greyed, locked and not clickable. Tooltips show the translated `reason` from the API.
- Every module route is wrapped in `ModuleGate`, which handles "not installed", "no access" and "disabled" calmly and shows the degraded / needs-set-up banner.
- Modules never import each other. They may import from `@/app/*` (shell services) and `@/components/ui`.
- The home page shows one card per module, two to a row; an odd last card (a role that sees one module) takes the whole row and shows more figures.

### Home entries (extension point)

Cards that belong on the home page but are not a module's card, for example an assistant that answers questions across the catalog and the risk register, plug in without editing the shell: add a file named `home-entry.ts` anywhere under `src/` whose default export is a `HomeEntry` (`src/app/homeEntries.ts`):

```ts
const entry: HomeEntry = { key: 'assistant', order: 10, span: 2, component: AssistantEntryCard };
export default entry;
```

The home page renders the entries in their own band between the privacy posture and the module cards (two columns at wide widths; `span: 2` takes the full row). With no entry the band is not rendered. The card decides itself whether to show (permissions, module status) and returns `null` to hide; keep the file light, since it loads with the shell, and lazy-load anything heavy behind the route it links to.

- Status reasons, audit actions and errors are translated from API keys: `<module>.status.<x>` resolves to the module namespace (`status.<x>`); module audit actions such as `discovery.source.created` resolve to `<module>:audit_actions.source_created`.

## API access

Use `apiClient` (`@/app/apiClient`) inside TanStack Query hooks only:

- paths are relative to `/api`; requests send cookies (`credentials: 'include'`);
- POST/PUT/PATCH/DELETE add `X-Requested-With: mizan`;
- non-2xx responses throw `ApiError` parsed from the error envelope (`code`, `messageKey`, `params`, `details`);
- the query and mutation caches show a toast with the translated `errors.<code>`; pass `meta: { silentError: true }` to handle an error inline instead;
- a 401 clears the session and the router sends the user to `/login?next=…` (only same-app paths are accepted as `next`).

Permissions: `const { can } = useAuth(); can('discovery.review')`. Admin pages and module routes can declare a permission; the sidebar hides admin links the user cannot open.

## i18n rules

- Every visible string is an i18n key with both `ar` and `en` values. `npm run lint` runs `scripts/check-i18n.mjs`, which fails when the two languages differ in keys or list lengths, or when PDPL/NDMO labels differ from `data/taxonomy/classification-taxonomy.json`.
- Arabic is the default. The language toggle sets `<html lang dir>`; Radix primitives follow via `DirectionProvider`.
- Plurals use i18next suffixes: English needs `_one` and `_other`; Arabic needs `_zero`, `_one`, `_two`, `_few`, `_many` and `_other`. Pass `count` for the plural and a pre-formatted number as `formatted`.
- Numbers and dates go through `useFormat()` (`Intl` with `nu-latn`: Latin digits in both languages; Arabic dates use the Gregorian calendar). Never format numbers by hand.
- Bilingual API text (`{en, ar}`) is shown with `useFormat().l10n(text)`.
- Layout uses logical utilities only (`ms-`, `me-`, `ps-`, `pe-`, `start-`, `end-`, `text-start`, `border-s`…). ESLint rejects physical ones (`ml-`, `pr-`, `left-`, `text-right`…). Direction-implying icons (chevrons, arrows) get the `flip-rtl` class.
- Identifiers, usernames, keys and e-mail addresses are wrapped in `dir="ltr"` so they read correctly inside Arabic text.

## Design tokens

Colours are CSS variables in `src/styles/tokens.css` (light on `:root`, dark on `html.dark`) and exposed to Tailwind in `src/styles/index.css`. The default Tailwind palette is removed, so only tokens can be used.

| Token family | Utilities | Use |
|---|---|---|
| Surfaces | `bg-canvas`, `bg-surface`, `bg-surface-2`, `bg-surface-3` | page, cards, table headers / hover, pressed and skeletons |
| Lines | `border-line`, `border-line-strong` | hairline borders (preferred over shadows) |
| Text | `text-fg`, `text-fg-muted`, `text-fg-subtle` | body, secondary, tertiary |
| Primary (deep teal `#0f5f5a`) | `bg-primary`, `text-primary`, `bg-primary-soft`, `text-primary-strong`, `border-primary-line`, `text-on-primary` | actions, active navigation, focus |
| Accent (gold) | `bg-accent-soft`, `text-accent-strong`, `border-accent-line` | reserved for the specialist's hand: *specialist confirmed*, *refer to specialist*, and the brand mark |
| Semantic | `success`, `warning`, `danger`, `info`, each with `-soft`, `-strong`, `-line` | states and messages |
| Severity ramp | `neutral`, `sev1`, `sev2`, `sev3` (+ `-soft`, `-strong`, `-line`) | ordered levels: NDMO, risk, sensitivity |
| Charts | `--c-chart-1` … `--c-chart-8`, `chartColors` in `components/ui/chartTheme.ts` | categorical series in fixed order; never cycle them |

Other conventions: 4 px base unit used on an 8 px rhythm; radii 6 px for controls, 10 px for cards, 14 px for dialogs, 4 px for badges; tabular numerals (`num` class) in data; a dashed outline or diagonal hatch (`hatch` class) means *provisional* (AI-suggested, uncalibrated, evidence missing); colour never carries meaning alone (badges carry an icon or level pips). Motion is limited to feedback on user actions plus one settle animation on the sign-in illustration, and is disabled under `prefers-reduced-motion`.

## Design system (`@/components/ui`)

Button, IconButton, `buttonClasses` (for links), Card (+ header/body/footer), Badge, LevelPips, semantic badges (`ModuleStatusBadge`, `PdplBadge`, `NdmoBadge`, `RiskBadge`, `ResultBadge`, `BasisBadge`, `JobStatusBadge`), DataTable (sortable, selectable rows with a bulk-action bar, sticky header, loading and empty states, pagination), Pagination, Tabs, Dialog, ConfirmDialog (optional type-to-confirm), Drawer (start/end aware), Toast (`toast.success/error/...`), Tooltip, DropdownMenu, Select (native), Input, Textarea, Checkbox, Switch, SegmentedControl, FormField (label, help and error wired to the control), StatTile, ProgressBar, CertaintyMeter (0–1, band colour, *uncalibrated* marker), Stepper, EmptyState, Skeleton, PageHeader, Breadcrumbs, Banner (info, warning, degraded, danger, success), Avatar, KeyValueList, Timeline, SecretOnce / CopyButton (show-once secrets), Spinner and the Recharts helpers in `chartTheme.ts`.

## Known notes

- React Router 6 has a published open-redirect advisory for backslash paths passed to `<Link>`/`navigate`; the only user-controlled navigation (`/login?next=`) is sanitised by `safeNextPath`. Moving to React Router 7 (API-compatible with the v7 future flags already enabled) removes the advisory.
