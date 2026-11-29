import { lazy } from 'react';
import { ScanSearch } from 'lucide-react';
import type { ModuleManifest } from '@/app/modules';
import ar from './i18n/ar.json';
import en from './i18n/en.json';

// Module manifest (docs/architecture.md section 5). Deleting this folder removes the module from the UI.
const manifest: ModuleManifest = {
  key: 'discovery',
  icon: ScanSearch,
  navLabelKey: 'nav.label',
  order: 10,
  routes: [
    { path: '', element: lazy(() => import('./pages/OverviewPage')), permission: 'discovery.read' },
    { path: 'sources', element: lazy(() => import('./pages/SourcesPage')), crumbKey: 'crumbs.sources', permission: 'discovery.read' },
    { path: 'sources/new', element: lazy(() => import('./pages/SourceNewPage')), crumbKey: 'crumbs.new_source', permission: 'discovery.manage_sources' },
    { path: 'sources/:id', element: lazy(() => import('./pages/SourceDetailPage')), crumbKey: 'crumbs.source', permission: 'discovery.read' },
    { path: 'catalog', element: lazy(() => import('./pages/CatalogPage')), crumbKey: 'crumbs.catalog', permission: 'discovery.read' },
    { path: 'map', element: lazy(() => import('./pages/DataMapPage')), crumbKey: 'crumbs.map', permission: 'discovery.read' },
    { path: 'review', element: lazy(() => import('./pages/ReviewPage')), crumbKey: 'crumbs.review', permission: 'discovery.read' },
    { path: 'domains', element: lazy(() => import('./pages/DomainsPage')), crumbKey: 'crumbs.domains', permission: 'discovery.read' },
    { path: 'value', element: lazy(() => import('./pages/ValuePage')), crumbKey: 'crumbs.value', permission: 'discovery.read' },
    { path: 'export', element: lazy(() => import('./pages/ExportPage')), crumbKey: 'crumbs.export', permission: 'discovery.read' },
    { path: 'report', element: lazy(() => import('./pages/ReportPage')), crumbKey: 'crumbs.report', permission: 'discovery.export' },
    { path: 'evaluation', element: lazy(() => import('./pages/EvaluationPage')), crumbKey: 'crumbs.evaluation', permission: 'discovery.read' },
  ],
  i18n: { ar, en },
};

export default manifest;
