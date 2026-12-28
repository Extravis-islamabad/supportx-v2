import { createBrowserRouter, type RouteObject } from 'react-router';

import { ConsoleLayout } from './ConsoleLayout';
import { SECTION_KEYS } from './nav';
import { Loading } from './pages/Loading';
import { RouteError } from './pages/RouteError';

/**
 * Every page is its own lazily loaded chunk (route-level code splitting), so the first load only
 * fetches the shell. The dev-only components page is not even part of a production build:
 * `import.meta.env.DEV` is false there and the bundler drops the branch.
 */
export const routes: RouteObject[] = [
  {
    path: '/',
    element: <ConsoleLayout />,
    errorElement: <RouteError />,
    hydrateFallbackElement: <Loading />,
    children: [
      {
        index: true,
        lazy: async () => ({ Component: (await import('./pages/HomePage')).HomePage }),
      },
      ...SECTION_KEYS.map((key) => ({
        path: key,
        handle: { section: key },
        lazy: async () => ({ Component: (await import('./pages/SectionPage')).SectionPage }),
      })),
      {
        // WP-065 L1: the software catalogue.
        path: 'software',
        handle: { section: 'software' },
        lazy: async () => ({
          Component: (await import('./pages/software/SoftwarePage')).SoftwarePage,
        }),
      },
      {
        // WP-053 S1: the CMDB home, a new CI and one CI.
        path: 'cmdb',
        handle: { section: 'cmdb' },
        children: [
          {
            index: true,
            lazy: async () => ({ Component: (await import('./pages/cmdb/CmdbPage')).CmdbPage }),
          },
          {
            path: 'new',
            lazy: async () => ({ Component: (await import('./pages/cmdb/NewCiPage')).NewCiPage }),
          },
          {
            // WP-053 S2: business views (the list, and one view's map).
            path: 'views',
            lazy: async () => ({
              Component: (await import('./pages/cmdb/views/BusinessViewsPage')).BusinessViewsPage,
            }),
          },
          {
            path: 'views/:viewId',
            lazy: async () => ({
              Component: (await import('./pages/cmdb/views/BusinessViewPage')).BusinessViewPage,
            }),
          },
          {
            path: ':id',
            lazy: async () => ({ Component: (await import('./pages/cmdb/CiPage')).CiPage }),
          },
        ],
      },
      {
        // WP-065 B1: purchase orders.
        path: 'purchasing',
        handle: { section: 'purchasing' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/purchasing/PurchaseOrdersPage')).PurchaseOrdersPage,
            }),
          },
          {
            // D-234: how purchase orders are numbered (purchase_orders.configure).
            path: 'settings',
            lazy: async () => ({
              Component: (await import('./pages/purchasing/PoNumbersPage')).PoNumbersPage,
            }),
          },
          {
            // WP-065 B2: purchase order approval limits (purchase_orders.configure).
            path: 'approval-limits',
            lazy: async () => ({
              Component: (await import('./pages/purchasing/ApprovalLimitsPage')).ApprovalLimitsPage,
            }),
          },
          {
            path: 'orders/new',
            lazy: async () => ({
              Component: (await import('./pages/purchasing/NewPurchaseOrderPage'))
                .NewPurchaseOrderPage,
            }),
          },
          {
            path: 'orders/:id',
            lazy: async () => ({
              Component: (await import('./pages/purchasing/PurchaseOrderPage')).PurchaseOrderPage,
            }),
          },
          {
            // Annexure B item 22: receive goods on a phone (purchase_orders.receive; the page
            // checks the licence and the right, as every page here does).
            path: 'receive',
            lazy: async () => ({
              Component: (await import('./pages/purchasing/ReceivePage')).ReceivePage,
            }),
          },
          {
            path: 'receive/:id',
            lazy: async () => ({
              Component: (await import('./pages/purchasing/ReceivePage')).ReceivePage,
            }),
          },
          {
            // Item 22 (4b): the order's receiving sheet, printed and scanned on the phone page.
            path: 'receive/:id/sheet',
            lazy: async () => ({
              Component: (await import('./pages/purchasing/ReceivingSheet')).ReceivingSheet,
            }),
          },
        ],
      },
      {
        // WP-049a s2: the asset list, vendors and one asset.
        path: 'assets',
        handle: { section: 'assets' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/assets/AssetsPage')).AssetsPage,
            }),
          },
          {
            path: 'vendors',
            lazy: async () => ({
              Component: (await import('./pages/assets/VendorsPage')).VendorsPage,
            }),
          },
          {
            // WP-054 S1 (REQ-CON-001..005, 012): contracts, a new one, and one contract.
            path: 'contracts',
            lazy: async () => ({
              Component: (await import('./pages/contracts/ContractsPage')).ContractsPage,
            }),
          },
          {
            // Item 34 S2: every vendor's documents expired or expiring within 30 days.
            path: 'vendors/documents-expiring',
            lazy: async () => ({
              Component: (await import('./pages/contracts/ExpiringDocumentsPage'))
                .ExpiringDocumentsPage,
            }),
          },
          {
            // Item 34 (VMQA-84 S1): the vendor categories, with their colours (vendors.manage).
            path: 'vendors/categories',
            lazy: async () => ({
              Component: (await import('./pages/contracts/VendorCategoriesPage'))
                .VendorCategoriesPage,
            }),
          },
          {
            // REQ-CON-002: the contract types, with their colours (contracts.configure).
            path: 'contracts/types',
            lazy: async () => ({
              Component: (await import('./pages/contracts/ContractTypesPage')).ContractTypesPage,
            }),
          },
          {
            path: 'contracts/new',
            lazy: async () => ({
              Component: (await import('./pages/contracts/NewContractPage')).NewContractPage,
            }),
          },
          {
            path: 'contracts/:id',
            lazy: async () => ({
              Component: (await import('./pages/contracts/ContractPage')).ContractPage,
            }),
          },
          {
            // REQ-PUR-001 AC1 (WP-054 S1): a vendor's own page, its contracts and assets.
            path: 'vendors/:id',
            lazy: async () => ({
              Component: (await import('./pages/contracts/VendorPage')).VendorPage,
            }),
          },
          {
            // WP-049a s5 (REQ-AST-030, 031): the loan register.
            path: 'loans',
            lazy: async () => ({
              Component: (await import('./pages/assets/LoansPage')).LoansPage,
            }),
          },
          {
            // WP-049b s1 (REQ-AST-033, 034): consumable stock, its lots and ledger.
            path: 'consumables',
            lazy: async () => ({
              Component: (await import('./pages/assets/ConsumablesPage')).ConsumablesPage,
            }),
          },
          {
            path: 'consumables/:id',
            lazy: async () => ({
              Component: (await import('./pages/assets/ConsumablePage')).ConsumablePage,
            }),
          },
          {
            // WP-049b s3 (REQ-AST-042, 043): asset audits, and one audit.
            path: 'audits',
            lazy: async () => ({
              Component: (await import('./pages/assets/AuditsPage')).AuditsPage,
            }),
          },
          {
            path: 'audits/:id',
            lazy: async () => ({
              Component: (await import('./pages/assets/AuditPage')).AuditPage,
            }),
          },
          {
            // WP-049a s4 (REQ-AST-028): static and dynamic groups.
            path: 'groups',
            lazy: async () => ({
              Component: (await import('./pages/assets/GroupsPage')).GroupsPage,
            }),
          },
          {
            path: ':id',
            lazy: async () => ({ Component: (await import('./pages/assets/AssetPage')).AssetPage }),
          },
        ],
      },
      {
        // WP-047a S3b (REQ-SR-035): approval delegations (the delegation notices link here).
        path: 'approvals/delegations',
        lazy: async () => ({
          Component: (await import('./pages/requests/DelegationsPage')).DelegationsPage,
        }),
      },
      {
        // WP-046a S1 (REQ-INC-076): your open tasks on every type.
        path: 'my-tasks',
        lazy: async () => ({
          Component: (await import('./pages/tasks/MyTasksPage')).MyTasksPage,
        }),
      },
      {
        // The change screens (WP-045d D19, taken forward): the list, a new change, the record.
        path: 'changes',
        handle: { section: 'changes' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/changes/ChangesPage')).ChangesPage,
            }),
          },
          {
            path: 'new',
            lazy: async () => ({
              Component: (await import('./pages/changes/NewChangePage')).NewChangePage,
            }),
          },
          {
            // WP-045c S3: the change calendar.
            path: 'calendar',
            lazy: async () => ({
              Component: (await import('./pages/changes/ChangeCalendarPage')).ChangeCalendarPage,
            }),
          },
          {
            path: ':id',
            lazy: async () => ({
              Component: (await import('./pages/changes/ChangePage')).ChangePage,
            }),
          },
          {
            path: ':id/pack',
            lazy: async () => ({
              Component: (await import('./pages/changes/ChangePack')).ChangePack,
            }),
          },
        ],
      },
      {
        // WP-058a s6: releases on the stage engine (ADR-041).
        path: 'releases',
        handle: { section: 'releases' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/releases/ReleasesPage')).ReleasesPage,
            }),
          },
          {
            path: 'new',
            lazy: async () => ({
              Component: (await import('./pages/releases/NewReleasePage')).NewReleasePage,
            }),
          },
          {
            // WP-058b S1: the release calendar (the shared staged calendar).
            path: 'calendar',
            lazy: async () => ({
              Component: (await import('./pages/releases/ReleaseCalendarPage')).ReleaseCalendarPage,
            }),
          },
          {
            // WP-058b S5b (REQ-REL-056): releases by stage.
            path: 'board',
            lazy: async () => ({
              Component: (await import('./pages/releases/ReleaseBoardPage')).ReleaseBoardPage,
            }),
          },
          {
            path: ':id',
            lazy: async () => ({
              Component: (await import('./pages/releases/ReleasePage')).ReleasePage,
            }),
          },
        ],
      },
      {
        // WP-044a s5: problems (the list, creating one, the record).
        path: 'problems',
        handle: { section: 'problems' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/problems/ProblemsPage')).ProblemsPage,
            }),
          },
          {
            path: 'new',
            lazy: async () => ({
              Component: (await import('./pages/problems/NewProblemPage')).NewProblemPage,
            }),
          },
          {
            path: 'known-errors',
            lazy: async () => ({
              Component: (await import('./pages/problems/KnownErrors')).KnownErrorsPage,
            }),
          },
          {
            path: ':id',
            lazy: async () => ({
              Component: (await import('./pages/problems/ProblemPage')).ProblemPage,
            }),
          },
        ],
      },
      {
        path: 'requests',
        handle: { section: 'requests' },
        children: [
          {
            // WP-030 s3: an approval from an e-mail link (the token is in the URL fragment).
            path: 'approval-link',
            lazy: async () => ({
              Component: (await import('./pages/requests/ActionLinkPage')).ActionLinkPage,
            }),
          },
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/requests/RequestsPage')).RequestsPage,
            }),
          },
          {
            path: 'new',
            lazy: async () => ({
              Component: (await import('./pages/requests/NewRequestPage')).NewRequestPage,
            }),
          },
          {
            // WP-047b S3 (REQ-CAT-029): the technical catalogue view, for staff.
            path: 'catalog',
            lazy: async () => ({
              Component: (await import('./pages/requests/TechnicalCatalogPage'))
                .TechnicalCatalogPage,
            }),
          },
          {
            path: ':id',
            lazy: async () => ({
              Component: (await import('./pages/requests/RequestPage')).RequestPage,
            }),
          },
        ],
      },
      {
        path: 'incidents',
        handle: { section: 'incidents' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/incidents/IncidentsPage')).IncidentsPage,
            }),
          },
          {
            path: 'new',
            lazy: async () => ({
              Component: (await import('./pages/incidents/NewIncidentPage')).NewIncidentPage,
            }),
          },
          {
            path: ':id',
            lazy: async () => ({
              Component: (await import('./pages/incidents/IncidentPage')).IncidentPage,
            }),
          },
          {
            // WP-046b S4 (REQ-INC-126): the printable incident, sections chosen in the dialog.
            path: ':id/print',
            lazy: async () => ({
              Component: (await import('./pages/incidents/IncidentPrint')).IncidentPrintPage,
            }),
          },
        ],
      },
      {
        path: 'dashboards',
        handle: { section: 'dashboards' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/dashboards/DashboardsPage')).DashboardsPage,
            }),
          },
          {
            path: ':ref',
            lazy: async () => ({
              Component: (await import('./pages/dashboards/DashboardsPage')).DashboardsPage,
            }),
          },
        ],
      },
      {
        path: 'reports',
        handle: { section: 'reports' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/reports/ReportsHomePage')).ReportsHomePage,
            }),
          },
          {
            path: 'builtin/:code',
            lazy: async () => ({
              Component: (await import('./pages/reports/ReportPage')).ReportPage,
            }),
          },
          {
            path: ':id',
            lazy: async () => ({
              Component: (await import('./pages/reports/ReportPage')).ReportPage,
            }),
          },
        ],
      },
      {
        path: 'knowledge',
        handle: { section: 'knowledge' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/knowledge/KnowledgePage')).KnowledgePage,
            }),
          },
          {
            path: 'approvals',
            lazy: async () => ({
              Component: (await import('./pages/knowledge/ApprovalInboxPage')).ApprovalInboxPage,
            }),
          },
          {
            path: 'articles/new',
            lazy: async () => ({
              Component: (await import('./pages/knowledge/ArticleEditorPage')).NewArticlePage,
            }),
          },
          {
            path: 'articles/:id',
            lazy: async () => ({
              Component: (await import('./pages/knowledge/ArticlePage')).ArticlePage,
            }),
          },
          {
            path: 'articles/:id/edit/:lang',
            lazy: async () => ({
              Component: (await import('./pages/knowledge/ArticleEditorPage')).ArticleEditorPage,
            }),
          },
        ],
      },
      {
        path: 'announcements',
        handle: { section: 'announcements' },
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('./pages/announcements/AnnouncementsPage'))
                .AnnouncementsPage,
            }),
          },
          {
            path: 'new',
            lazy: async () => ({
              Component: (await import('./pages/announcements/NewAnnouncementPage'))
                .NewAnnouncementPage,
            }),
          },
          {
            path: ':id',
            lazy: async () => ({
              Component: (await import('./pages/announcements/AnnouncementPage')).AnnouncementPage,
            }),
          },
        ],
      },
      {
        path: 'admin',
        handle: { section: 'admin' },
        lazy: async () => ({ Component: (await import('./pages/admin/AdminLayout')).AdminLayout }),
        children: [
          {
            index: true,
            lazy: async () => ({ Component: (await import('./pages/admin/SetupHome')).SetupHome }),
          },
          {
            path: 'instance',
            lazy: async () => ({
              Component: (await import('./pages/admin/InstanceSettingsPage')).InstanceSettingsPage,
            }),
          },
          {
            path: 'licence',
            lazy: async () => ({
              Component: (await import('./pages/admin/LicencePage')).LicencePage,
            }),
          },
          {
            path: 'users',
            lazy: async () => ({ Component: (await import('./pages/admin/UsersPage')).UsersPage }),
          },
          {
            // ADR-052 (D-171): people's erasures, the list and one erasure.
            path: 'erasures',
            lazy: async () => ({
              Component: (await import('./pages/admin/erasures/ErasuresPage')).ErasuresPage,
            }),
          },
          {
            path: 'erasures/:id',
            lazy: async () => ({
              Component: (await import('./pages/admin/erasures/ErasurePage')).ErasurePage,
            }),
          },
          {
            path: 'organization/:section?',
            lazy: async () => ({
              Component: (await import('./pages/admin/organization/OrganizationPage'))
                .OrganizationPage,
            }),
          },
          {
            path: 'roles',
            lazy: async () => ({ Component: (await import('./pages/admin/RolesPage')).RolesPage }),
          },
          {
            path: 'audit',
            lazy: async () => ({
              Component: (await import('./pages/admin/audit/AuditPage')).AuditPage,
            }),
          },
          {
            path: 'incidents/:section?',
            lazy: async () => ({
              Component: (await import('./pages/admin/incidents/IncidentSettingsPage'))
                .IncidentSettingsPage,
            }),
          },
          {
            // WP-058b S4: release closure codes, closing and stages (template E).
            path: 'releases/:section?',
            lazy: async () => ({
              Component: (await import('./pages/admin/releases/ReleaseSettingsPage'))
                .ReleaseSettingsPage,
            }),
          },
          {
            path: 'requests',
            lazy: async () => ({
              Component: (await import('./pages/admin/requests/RequestSettingsPage'))
                .RequestSettingsPage,
            }),
          },
          {
            // WP-032 D8: every portal setting on one page (REQ-PRT-031).
            path: 'portal',
            lazy: async () => ({
              Component: (await import('./pages/admin/portal/PortalSettingsPage'))
                .PortalSettingsPage,
            }),
          },
          {
            // WP-031: the service catalog's administration (plan D4).
            path: 'catalog',
            lazy: async () => ({
              Component: (await import('./pages/admin/catalog/CatalogAdminPage')).CatalogAdminPage,
            }),
          },
          {
            path: 'catalog/items/:id',
            lazy: async () => ({
              Component: (await import('./pages/admin/catalog/CatalogItemPage')).CatalogItemPage,
            }),
          },
          {
            path: 'assets',
            lazy: async () => ({
              Component: (await import('./pages/admin/assets/AssetCatalogPage')).AssetCatalogPage,
            }),
          },
          {
            // WP-053 S1: CI types, states and the CMDB settings (template E).
            path: 'cmdb',
            lazy: async () => ({
              Component: (await import('./pages/admin/cmdb/CmdbAdminPage')).CmdbAdminPage,
            }),
          },
          {
            // WP-053 S4a: sync rules from assets (template A) and one rule (template B).
            path: 'cmdb/sync-rules',
            lazy: async () => ({
              Component: (await import('./pages/admin/cmdb/SyncRulesPage')).SyncRulesPage,
            }),
          },
          {
            path: 'cmdb/sync-rules/:ruleId',
            lazy: async () => ({
              Component: (await import('./pages/admin/cmdb/SyncRulePage')).SyncRulePage,
            }),
          },
          {
            // 0175 part 2: one CI type's custom fields (template E).
            path: 'cmdb/types/:typeId/fields',
            lazy: async () => ({
              Component: (await import('./pages/admin/cmdb/CiTypeFieldsPage')).CiTypeFieldsPage,
            }),
          },
          {
            // Visual workflows (WP-048b S4): the list (template C) and the designer.
            path: 'workflows',
            lazy: async () => ({
              Component: (await import('./pages/admin/workflows/WorkflowsPage')).WorkflowsPage,
            }),
          },
          {
            // WP-048b S5a: every run, the second tab of Admin › Workflows.
            path: 'workflows/runs',
            lazy: async () => ({
              Component: (await import('./pages/admin/workflows/RunsPage')).RunsPage,
            }),
          },
          {
            path: 'workflows/:workflowId',
            lazy: async () => ({
              Component: (await import('./pages/admin/workflows/DesignerPage')).DesignerPage,
            }),
          },
          {
            path: 'automation/:section?',
            lazy: async () => ({
              Component: (await import('./pages/admin/automation/AutomationPage')).AutomationPage,
            }),
          },
          {
            // WP-045c: freeze and maintenance windows (template E).
            path: 'change-windows',
            lazy: async () => ({
              Component: (await import('./pages/admin/changes/ChangeWindowsPage'))
                .ChangeWindowsPage,
            }),
          },
          {
            // REQ-CHG-015: a change's custom fields and their rules by stage.
            path: 'change-fields/:section?',
            lazy: async () => ({
              Component: (await import('./pages/admin/changes/ChangeFieldsPage')).ChangeFieldsPage,
            }),
          },
          {
            // The change screens' S4: change advisory boards (template E).
            path: 'change-boards',
            lazy: async () => ({
              Component: (await import('./pages/admin/changes/ChangeBoardsPage')).ChangeBoardsPage,
            }),
          },
          {
            path: 'sla/:section?',
            lazy: async () => ({
              Component: (await import('./pages/admin/sla/SlaPage')).SlaPage,
            }),
          },
          {
            path: 'files',
            lazy: async () => ({
              Component: (await import('./pages/admin/files/FilesPage')).FilesPage,
            }),
          },
          {
            path: 'branding',
            lazy: async () => ({
              Component: (await import('./pages/admin/branding/BrandingPage')).BrandingPage,
            }),
          },
          {
            path: 'security',
            lazy: async () => ({
              Component: (await import('./pages/admin/security/SecurityPage')).SecurityPage,
            }),
          },
          {
            path: 'ai',
            lazy: async () => ({
              Component: (await import('./pages/admin/AiSettingsPage')).AiSettingsPage,
            }),
          },
          {
            // WP-059a S4b (REQ-AI-033): what the AI did, for `ai.view_logs` holders.
            path: 'ai/log',
            lazy: async () => ({
              Component: (await import('./pages/admin/AiLogPage')).AiLogPage,
            }),
          },
          {
            path: 'api-keys',
            lazy: async () => ({
              Component: (await import('./pages/admin/ApiKeysPage')).ApiKeysPage,
            }),
          },
          {
            // WP-057 S4a (REQ-SEC-036): non-person identities with an owner.
            path: 'service-accounts',
            lazy: async () => ({
              Component: (await import('./pages/admin/ServiceAccountsPage')).ServiceAccountsPage,
            }),
          },
          {
            path: 'notifications',
            lazy: async () => ({
              Component: (await import('./pages/admin/notifications/NotificationRulesPage'))
                .NotificationRulesPage,
            }),
          },
          {
            // WP-056 S1 (REQ-NTF-011, REQ-NTF-013): the tenant's own messages.
            path: 'notification-templates',
            lazy: async () => ({
              Component: (await import('./pages/admin/notifications/NotificationTemplatesPage'))
                .NotificationTemplatesPage,
            }),
          },
          {
            path: 'mail',
            lazy: async () => ({
              Component: (await import('./pages/admin/mail/MailPage')).MailPage,
            }),
          },
          {
            path: 'integrations',
            lazy: async () => ({
              Component: (await import('./pages/admin/integrations/IntegrationsPage'))
                .IntegrationsPage,
            }),
          },
          {
            path: 'import-sources',
            lazy: async () => ({
              Component: (await import('./pages/admin/discovery/ImportSourcesPage'))
                .ImportSourcesPage,
            }),
          },
          {
            path: 'integrations/monitoring',
            lazy: async () => ({
              Component: (await import('./pages/admin/integrations/MonitoringPage')).MonitoringPage,
            }),
          },
          {
            path: 'integrations/directories',
            lazy: async () => ({
              Component: (await import('./pages/admin/integrations/DirectoriesPage'))
                .DirectoriesPage,
            }),
          },
          {
            path: 'knowledge',
            lazy: async () => ({
              Component: (await import('./pages/admin/knowledge/KnowledgeSettingsPage'))
                .KnowledgeSettingsPage,
            }),
          },
          {
            path: 'knowledge-import',
            lazy: async () => ({
              Component: (await import('./pages/admin/knowledge/KnowledgeImportPage'))
                .KnowledgeImportPage,
            }),
          },
        ],
      },
      {
        path: 'profile',
        lazy: async () => ({ Component: (await import('./pages/ProfilePage')).ProfilePage }),
      },
      ...(import.meta.env.DEV
        ? [
            {
              path: 'dev/components',
              lazy: async () => ({
                Component: (await import('./pages/DevComponentsPage')).DevComponentsPage,
              }),
            },
          ]
        : []),
      {
        path: '*',
        lazy: async () => ({ Component: (await import('./pages/NotFoundPage')).NotFoundPage }),
      },
    ],
  },
];

export function createRouter() {
  return createBrowserRouter(routes);
}
