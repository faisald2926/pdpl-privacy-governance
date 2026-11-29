import { lazy, Suspense, type ComponentType, type LazyExoticComponent, type ReactNode } from 'react';
import { createBrowserRouter, type RouteObject } from 'react-router-dom';
import { SkeletonText } from '@/components/ui';
import DashboardPage from '@/pages/DashboardPage';
import LoginPage from '@/pages/LoginPage';
import NotFoundPage from '@/pages/NotFoundPage';
import RouteErrorPage from '@/pages/RouteErrorPage';
import { RequireAuth, RequirePermission } from './auth/guards';
import { PERMISSIONS } from './auth/permissions';
import { AdminIndexRedirect } from './layout/AdminIndexRedirect';
import { AppLayout, type RouteHandle } from './layout/AppLayout';
import { ModuleGate } from './module-kit/ModuleGate';
import { moduleManifests } from './modules';

const AccountPage = lazy(() => import('@/pages/AccountPage'));
const UsersPage = lazy(() => import('@/pages/admin/UsersPage'));
const RolesPage = lazy(() => import('@/pages/admin/RolesPage'));
const ModulesPage = lazy(() => import('@/pages/admin/ModulesPage'));
const AuditPage = lazy(() => import('@/pages/admin/AuditPage'));
const SettingsPage = lazy(() => import('@/pages/admin/SettingsPage'));
const JobsPage = lazy(() => import('@/pages/admin/JobsPage'));
const NotesPage = lazy(() => import('@/pages/notes/NotesPage'));

function PageFallback() {
  return (
    <div className="flex flex-col gap-6">
      <div className="h-8 w-72 animate-shimmer rounded-md bg-surface-3" />
      <SkeletonText lines={4} />
    </div>
  );
}

function page(Component: ComponentType | LazyExoticComponent<ComponentType>, permission?: string): ReactNode {
  const element = (
    <Suspense fallback={<PageFallback />}>
      <Component />
    </Suspense>
  );
  return permission ? <RequirePermission anyOf={[permission]}>{element}</RequirePermission> : element;
}

const crumb = (key: string): RouteHandle => ({ crumb: (t) => t(key) });

/** Routes contributed by module manifests, mounted under /m/<key>. */
function moduleRoutes(): RouteObject[] {
  return [...moduleManifests.values()].map((manifest) => ({
    path: `m/${manifest.key}`,
    element: <ModuleGate moduleKey={manifest.key} />,
    handle: { crumb: (t) => t(`${manifest.key}:${manifest.navLabelKey}`) } satisfies RouteHandle,
    children: manifest.routes.map((route): RouteObject => {
      const handle: RouteHandle | undefined = route.crumbKey ? { crumb: (t) => t(`${manifest.key}:${route.crumbKey}`) } : undefined;
      const element = page(route.element, route.permission);
      return route.path ? { path: route.path, element, handle } : { index: true, element, handle };
    }),
  }));
}

const routes: RouteObject[] = [
  { path: '/login', element: <LoginPage />, errorElement: <RouteErrorPage fullPage /> },
  {
    element: <RequireAuth />,
    errorElement: <RouteErrorPage fullPage />,
    children: [
      {
        element: <AppLayout />,
        children: [
          {
            // Pathless boundary: render errors inside the shell, keeping navigation usable.
            errorElement: <RouteErrorPage />,
            children: [
              { index: true, element: <DashboardPage />, handle: crumb('nav.dashboard') },
              { path: 'account', element: page(AccountPage), handle: crumb('nav.account') },
              { path: 'notes', element: page(NotesPage), handle: crumb('notes:nav.label') },
              {
                path: 'admin',
                handle: crumb('nav.admin'),
                children: [
                  { index: true, element: <AdminIndexRedirect /> },
                  { path: 'users', element: page(UsersPage, PERMISSIONS.usersManage), handle: crumb('nav.users') },
                  { path: 'roles', element: page(RolesPage, PERMISSIONS.rolesManage), handle: crumb('nav.roles') },
                  { path: 'modules', element: page(ModulesPage, PERMISSIONS.modulesManage), handle: crumb('nav.modules_admin') },
                  { path: 'audit', element: page(AuditPage, PERMISSIONS.auditRead), handle: crumb('nav.audit') },
                  { path: 'settings', element: page(SettingsPage, PERMISSIONS.settingsManage), handle: crumb('nav.settings') },
                  { path: 'jobs', element: page(JobsPage, PERMISSIONS.jobsRead), handle: crumb('nav.jobs') },
                ],
              },
              ...moduleRoutes(),
              { path: '*', element: <NotFoundPage />, handle: crumb('nav.not_found') },
            ],
          },
        ],
      },
    ],
  },
];

export const router = createBrowserRouter(routes, {
  future: {
    v7_relativeSplatPath: true,
    v7_fetcherPersist: true,
    v7_normalizeFormMethod: true,
    v7_partialHydration: true,
    v7_skipActionErrorRevalidation: true,
  },
});
