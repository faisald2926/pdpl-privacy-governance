import { lazy } from 'react';
import { Gauge } from 'lucide-react';
import type { ModuleManifest } from '@/app/modules';
import ar from './i18n/ar.json';
import en from './i18n/en.json';

// Module manifest (docs/architecture.md section 5). Deleting this folder removes the module from the UI.
const manifest: ModuleManifest = {
  key: 'risk',
  icon: Gauge,
  navLabelKey: 'nav.label',
  order: 20,
  routes: [
    { path: '', element: lazy(() => import('./pages/HomePage')), permission: 'risk.read' },
    { path: 'activities', element: lazy(() => import('./pages/ActivitiesPage')), crumbKey: 'crumbs.activities', permission: 'risk.read' },
    { path: 'actions', element: lazy(() => import('./pages/ActionsPage')), crumbKey: 'crumbs.actions', permission: 'risk.read' },
    { path: 'activities/new', element: lazy(() => import('./pages/ActivityFormPage')), crumbKey: 'crumbs.new', permission: 'risk.edit' },
    { path: 'activities/:id', element: lazy(() => import('./pages/ActivityPage')), crumbKey: 'crumbs.activity', permission: 'risk.read' },
    { path: 'activities/:id/edit', element: lazy(() => import('./pages/ActivityFormPage')), crumbKey: 'crumbs.edit', permission: 'risk.edit' },
    { path: 'assessments/:id', element: lazy(() => import('./pages/AssessmentPage')), crumbKey: 'crumbs.assessment', permission: 'risk.read' },
    { path: 'assessments/:id/report', element: lazy(() => import('./pages/ReportPage')), crumbKey: 'crumbs.report', permission: 'risk.read' },
  ],
  i18n: { ar, en },
};

export default manifest;
