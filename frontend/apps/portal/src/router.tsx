import { Skeleton } from 'antd';
import { createBrowserRouter, type RouteObject } from 'react-router';

import { PortalLayout } from './PortalLayout';
import { RouteError } from './RouteError';
import { withLabels } from './routeLabels';

/** Lazy, route-level chunks as in the console. */
export const routes: RouteObject[] = [
  {
    path: '/',
    element: <PortalLayout />,
    // A route that fails, or whose code or labels fail to load: the crash page with Reload.
    errorElement: <RouteError />,
    // REQ-PRT-023: the page's shape, not a spinner, while the first route loads.
    hydrateFallbackElement: (
      <div style={{ padding: 24 }} aria-busy="true" data-testid="portal-loading">
        <Skeleton active paragraph={{ rows: 6 }} />
      </div>
    ),
    children: [
      {
        index: true,
        lazy: async () => ({ Component: (await import('./pages/HomePage')).HomePage }),
      },
      {
        // WP-049a s4 (REQ-AST-023, 024): what I hold, and acknowledging it.
        path: 'my-assets',
        handle: { titleKey: 'my_assets.title' },
        // WP-066 S2a: held assets and bookings (assets' labels).
        lazy: withLabels(['assets'], async () => ({
          Component: (await import('./pages/MyAssetsPage')).MyAssetsPage,
        })),
      },
      {
        // REQ-PRT-009: every announcement live for the person, on its own page.
        path: 'announcements',
        handle: { titleKey: 'announcements.title' },
        lazy: async () => ({
          Component: (await import('./pages/announcements/AnnouncementsPage')).AnnouncementsPage,
        }),
      },
      {
        path: 'account',
        handle: { titleKey: 'nav.profile' },
        // WP-066 S2a: the account cards (sessions, contact, security).
        lazy: withLabels(['identity_access', 'integrations'], async () => ({
          Component: (await import('./pages/AccountPage')).AccountPage,
        })),
      },
      {
        path: 'requests',
        handle: { titleKey: 'nav.my_requests' },
        lazy: async () => ({
          Component: (await import('./pages/requests/RequestsPage')).RequestsPage,
        }),
      },
      {
        path: 'requests/new',
        handle: { titleKey: 'portal.report.title' },
        // WP-066 S2a: the asset picker and yes/no answers.
        lazy: withLabels(['assets', 'audit'], async () => ({
          Component: (await import('./pages/requests/ReportPage')).ReportPage,
        })),
      },
      {
        // WP-030 s3: approve or reject from an e-mail link (the token is in the URL fragment).
        path: 'requests/approval-link',
        handle: { titleKey: 'portal.approvals.title' },
        // WP-066 S2a: a purchase order's summary lines.
        lazy: withLabels(['procurement'], async () => ({
          Component: (await import('./pages/approvals/ApprovalLinkPage')).ApprovalLinkPage,
        })),
      },
      {
        path: 'approvals',
        handle: { titleKey: 'portal.approvals.title' },
        lazy: async () => ({
          Component: (await import('./pages/approvals/ApprovalsPage')).ApprovalsPage,
        }),
      },
      {
        path: 'requests/:id',
        handle: { titleKey: 'nav.my_requests' },
        lazy: async () => ({
          Component: (await import('./pages/requests/RequestPage')).RequestPage,
        }),
      },
      {
        // WP-047a S5 (REQ-SR-050): the tasks a request's plan gave you, each on its own.
        path: 'tasks',
        handle: { titleKey: 'portal.tasks.title' },
        lazy: async () => ({
          Component: (await import('./pages/tasks/MyTasksPage')).MyTasksPage,
        }),
      },
      {
        // Survey engine SV2c (REQ-PRT-012): your open surveys.
        path: 'surveys',
        handle: { titleKey: 'portal.surveys.title' },
        lazy: async () => ({
          Component: (await import('./pages/surveys/SurveysPage')).SurveysPage,
        }),
      },
      {
        path: 'tasks/:id',
        handle: { titleKey: 'portal.tasks.title' },
        lazy: async () => ({
          Component: (await import('./pages/tasks/TaskPage')).TaskPage,
        }),
      },
      {
        path: 'service-requests',
        handle: { titleKey: 'portal.service_requests.title' },
        lazy: async () => ({
          Component: (await import('./pages/service-requests/ServiceRequestsPage'))
            .ServiceRequestsPage,
        }),
      },
      {
        // WP-047a S4 (REQ-SR-017 AC2): a request made from mail asks its missing answers.
        path: 'service-requests/:id/complete',
        handle: { titleKey: 'portal.complete.title' },
        // WP-066 S2a: the questions still to answer.
        lazy: withLabels(['assets', 'audit'], async () => ({
          Component: (await import('./pages/service-requests/CompleteRequestPage'))
            .CompleteRequestPage,
        })),
      },
      {
        path: 'service-requests/:id',
        handle: { titleKey: 'portal.service_requests.title' },
        lazy: async () => ({
          Component: (await import('./pages/service-requests/ServiceRequestPage'))
            .ServiceRequestPage,
        }),
      },
      {
        // WP-045d S4a: the requester's changes, one change, and the form to raise one.
        path: 'changes',
        handle: { titleKey: 'portal.changes.title' },
        lazy: async () => ({
          Component: (await import('./pages/changes/ChangesPage')).ChangesPage,
        }),
      },
      {
        path: 'changes/new',
        handle: { titleKey: 'portal.changes.raise' },
        lazy: async () => ({
          Component: (await import('./pages/changes/RaiseChangePage')).RaiseChangePage,
        }),
      },
      {
        path: 'changes/:id',
        handle: { titleKey: 'portal.changes.title' },
        lazy: async () => ({
          Component: (await import('./pages/changes/ChangePage')).ChangePage,
        }),
      },
      {
        // WP-031: the catalog for requesters, and one item's request form.
        path: 'catalog',
        handle: { titleKey: 'nav.catalog' },
        lazy: async () => ({
          Component: (await import('./pages/catalog/CatalogPage')).CatalogPage,
        }),
      },
      {
        path: 'catalog/items/:id',
        handle: { titleKey: 'nav.catalog' },
        // WP-066 S2a: the request form's questions and asset picker.
        lazy: withLabels(['assets', 'audit'], async () => ({
          Component: (await import('./pages/catalog/CatalogItemPage')).CatalogItemPage,
        })),
      },
      {
        // WP-060 S2 (REQ-KB-081, 082): knowledge for requesters; the article page is deep-linked
        // from mails and catalogue items.
        path: 'knowledge',
        handle: { titleKey: 'nav.knowledge' },
        lazy: async () => ({
          Component: (await import('./pages/knowledge/KnowledgeHomePage')).KnowledgeHomePage,
        }),
      },
      {
        path: 'knowledge/topics/:id',
        handle: { titleKey: 'nav.knowledge' },
        lazy: async () => ({
          Component: (await import('./pages/knowledge/KnowledgeTopicPage')).KnowledgeTopicPage,
        }),
      },
      {
        path: 'knowledge/articles/:id',
        handle: { titleKey: 'nav.knowledge' },
        lazy: async () => ({
          Component: (await import('./pages/knowledge/KnowledgeArticlePage')).KnowledgeArticlePage,
        }),
      },
      {
        // WP-032 D2: one search box for everything (REQ-PRT-003).
        path: 'search',
        handle: { titleKey: 'portal.search.title' },
        lazy: async () => ({ Component: (await import('./pages/SearchPage')).SearchPage }),
      },
      {
        path: '*',
        handle: { titleKey: 'shell.not_found' },
        lazy: async () => ({ Component: (await import('./pages/NotFoundPage')).NotFoundPage }),
      },
    ],
  },
];

/** Routes are relative to where the portal is served: `/` in dev, `/portal/` when deployed. */
export const BASENAME = import.meta.env.BASE_URL.replace(/\/$/, '') || '/';

export function createRouter() {
  return createBrowserRouter(routes, { basename: BASENAME });
}
