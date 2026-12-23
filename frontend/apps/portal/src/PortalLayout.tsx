import { useQueryClient } from '@tanstack/react-query';
import {
  AppstoreOutlined,
  AuditOutlined,
  BookOutlined,
  CheckSquareOutlined,
  DesktopOutlined,
  FormOutlined,
  HomeOutlined,
  InboxOutlined,
  NotificationOutlined,
} from '@ant-design/icons';
import { Flex, Typography } from 'antd';
import { useCallback, useEffect, type ReactNode } from 'react';
import { Link, Outlet, useLocation, useMatches, useNavigate } from 'react-router';

import { clearAllKeptDrafts } from '@supportx/forms';
import {
  catalogKeys,
  portalKeys,
  portalSettingsKey,
  surveyKeys,
  useLogout,
  usePendingSurveys,
  usePortalSummary,
  useSession,
  useSetNavLayout,
  useSetUiLocale,
  type Feature,
} from '@supportx/api-client';
import { refreshQueries, usePersonalChannel, useTenantChannel } from '@supportx/realtime';
import type { LabelKey } from '@supportx/labels';
import {
  AnnouncementBanners,
  AppHeader,
  AppShell,
  brandText,
  ConnectivityBanner,
  headerRole,
  LicenceBanners,
  LocaleNotice,
  MfaReminder,
  NotificationBell,
  reportError,
  useAppearance,
  useCommandPaletteShortcut,
  usePersonalAppearance,
  useDocumentTitle,
  useLabel,
  useLicence,
  type VisibleNavItem,
} from '@supportx/ui';

import { cameForApproval, rememberApprovalVisit } from './approverVisit';
import { MY_SURVEYS_CHANGED } from './portalEvents';
import { MY_REQUEST_TABS } from './pages/requests/myRequestTabs';

interface NavEntry {
  path: string;
  labelKey: LabelKey;
  /** The rail's icon (R-01: the console's shell; the same icon as the console's for one area). */
  icon: ReactNode;
  feature?: Feature;
  /** Shown only while the person has some (or is on the page): most never get any (G2). */
  shownWhen?: 'tasks' | 'surveys' | 'approvals';
}

const NAV: NavEntry[] = [
  { path: '/', labelKey: 'nav.home', icon: <HomeOutlined /> },
  // G2: where a requester mostly goes comes first (Home, Catalogue, My requests, Approvals),
  // now in every layout as the console's shell shows one order everywhere (R-01).
  { path: '/catalog', labelKey: 'nav.catalog', icon: <AppstoreOutlined /> },
  // G1: one "My requests" over issues, service requests and changes (tabs on the page).
  { path: '/requests', labelKey: 'nav.my_requests', icon: <InboxOutlined /> },
  // A requester can be an approver (REQ-SR-022 AC2); only approvers see it (Haider, 12-15).
  {
    path: '/approvals',
    labelKey: 'portal.approvals.title',
    icon: <AuditOutlined />,
    feature: 'service_request',
    shownWhen: 'approvals',
  },
  // WP-047a S5: fulfilment tasks given to someone outside the desk (REQ-SR-050).
  {
    path: '/tasks',
    labelKey: 'portal.tasks.title',
    icon: <CheckSquareOutlined />,
    feature: 'service_request',
    shownWhen: 'tasks',
  },
  // Survey engine SV2c: your open surveys, answerable without mail (REQ-PRT-012, ADM-076).
  {
    path: '/surveys',
    labelKey: 'portal.surveys.title',
    icon: <FormOutlined />,
    shownWhen: 'surveys',
  },
  { path: '/knowledge', labelKey: 'nav.knowledge', icon: <BookOutlined />, feature: 'knowledge' },
  { path: '/announcements', labelKey: 'announcements.title', icon: <NotificationOutlined /> },
  { path: '/my-assets', labelKey: 'my_assets.title', icon: <DesktopOutlined />, feature: 'assets' },
];

const SUMMARY = [...portalKeys.all, 'summary'] as const;

/** A menu item's key, for the shell's test IDs (`nav-approvals`): the path without its slash. */
function navKey(path: string): string {
  return path === '/' ? 'home' : path.slice(1);
}

/** The menu entry of a path: its own, or the area it lies in (`/requests/…` is My requests). */
function selected(pathname: string, search: string): string {
  // A request opened from Approvals belongs to Approvals (QA 12-14 R4-2).
  if (new URLSearchParams(search).get('from') === 'approvals') return '/approvals';
  const top = `/${pathname.split('/')[1] ?? ''}`;
  // Every kind of request is a tab of My requests (G1).
  return MY_REQUEST_TABS.some((tab) => tab.path === top) ? '/requests' : top;
}

/** Portal frame: the console's shell (R-01) with the requester's menu; no command palette. */
export function PortalLayout() {
  const t = useLabel();
  const { branding, locale } = useAppearance();
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  // The browser tab names the page, then the portal (QA9-F-07): the deepest route's title.
  const titleKey = useMatches()
    .map((m) => (m.handle as { titleKey?: LabelKey } | undefined)?.titleKey)
    .filter((k): k is LabelKey => k !== undefined)
    .at(-1);
  // A request opened from Approvals is titled as Approvals, like the menu (QA 12-14 C-02 re-check).
  const fromApprovals = new URLSearchParams(search).get('from') === 'approvals';
  const shownKey: LabelKey | undefined = fromApprovals ? 'portal.approvals.title' : titleKey;
  useDocumentTitle(
    shownKey === undefined ? [] : [{ label: t(shownKey) }],
    brandText(branding, 'portalName', locale) ?? t('app.portal.name'),
  );
  const session = useSession().data;
  const logout = useLogout();
  const licence = useLicence();
  const setUiLocale = useSetUiLocale(session?.user.id ?? '');
  const setNavLayout = useSetNavLayout(session?.user.id ?? '');
  // The catalog changed (WP-031: an item published or retired, a category, the settings): the
  // catalog pages refetch what the requester may see, live (§8).
  const queryClient = useQueryClient();
  useTenantChannel(
    (event) => {
      if (event.covered === true) return; // the hook refreshed both already (§8.3)
      if (event.type === 'service_catalog.changed') {
        void queryClient.invalidateQueries({ queryKey: catalogKeys.all });
        // An item's approvers changed: whether the person may approve can change with them.
        void queryClient.invalidateQueries({ queryKey: SUMMARY });
      }
      // WP-032 D8: a portal setting changed: open portals take it at once (REQ-PRT-031 AC2).
      if (event.type === 'work_items.portal_settings_changed') {
        void queryClient.invalidateQueries({ queryKey: portalSettingsKey });
      }
    },
    { covers: [catalogKeys.all, portalSettingsKey, SUMMARY] },
  );
  // Path 4: arriving from an approval mail shows Approvals for the browser session.
  const viaApprovalMail = fromApprovals || pathname.startsWith('/requests/approval-link');
  useEffect(() => {
    if (viaApprovalMail) rememberApprovalVisit();
  }, [viaApprovalMail]);
  // The menu's counts (approvals, tasks, surveys) and the header's approver role: live on the
  // person's own channel, so Tasks or Surveys appear and leave with no refresh (G2).
  const summary = usePortalSummary();
  const surveys = usePendingSurveys(locale);
  usePersonalChannel(
    (event) => {
      if (event.covered === true) return; // the hook refreshed them already (§8.3)
      void queryClient.invalidateQueries({ queryKey: SUMMARY });
      if (event.type === MY_SURVEYS_CHANGED) {
        void queryClient.invalidateQueries({ queryKey: surveyKeys.all });
      }
    },
    { covers: [SUMMARY, surveyKeys.all] },
  );
  // REQ-CAT-015 AC3: the person's own access changed (a new department, site, group or role):
  // the catalog shows what is now open to them, without signing in again.
  usePersonalChannel(
    (event) => {
      if (event.type === 'access.changed') {
        refreshQueries(queryClient, catalogKeys.all); // with the first-subscribe catch-up (lane C)
      }
    },
    { covers: [catalogKeys.all] },
  );
  // R-02: the header's search is the portal's own (/search, the tenant's sources), never the
  // console palette, which lists staff records; Ctrl+K / ⌘K opens it as in the console.
  const openSearch = useCallback(() => void navigate('/search'), [navigate]);
  useCommandPaletteShortcut(openSearch);
  // R-03: the person's own text size, theme, digits, Urdu script and dates, as in the console.
  const saveMode = usePersonalAppearance(session?.user ?? undefined);
  if (session === undefined || session === null) return null;
  const area = selected(pathname, search);
  const approvals = summary.data?.approvals ?? 0;
  // Approvals (Haider, 12-15): something waits now, the person may approve (server-side, through
  // the catalogue, workflows, stages and their groups and reports), decided one lately, or came
  // from an approval mail this session.
  const approver =
    approvals > 0 ||
    summary.data?.may_approve === true ||
    (summary.data?.decided_recently ?? 0) > 0 ||
    viaApprovalMail ||
    cameForApproval();
  const counts = {
    tasks: summary.data?.tasks ?? 0,
    surveys: surveys.data?.length ?? 0,
    approvals: approver ? 1 : 0,
  };
  const shown = NAV.filter(
    (item) =>
      (!item.feature || licence.has(item.feature)) &&
      (item.shownWhen === undefined || counts[item.shownWhen] > 0 || area === item.path),
  );
  // R-01 (Haider 12-17, "one design for all roles"): the console's shell (side bar, rail or top
  // band per the person's own choice; a drawer on phones), with the requester's menu only. The
  // portal keeps its own routes and guard: only the frame is shared.
  const nav: VisibleNavItem[] = shown.map((item) => ({
    key: navKey(item.path),
    path: item.path,
    labelKey: item.labelKey,
    icon: item.icon,
    locked: false,
    ...(item.path === '/approvals' && approvals > 0
      ? { count: approvals, countText: t('portal.nav.approvals_waiting', { count: approvals }) }
      : {}),
  }));
  // Real links (QA 12-13 P-01): open in a new tab, copy the address, read as a link. Out of the
  // tab order: the menu item is the focus stop, and antd keeps hidden copies of the items to
  // measure overflow, which must hold nothing focusable (axe aria-hidden-focus, #898).
  const linkTo = (path: string, children: ReactNode) => (
    <Link to={path} tabIndex={-1}>
      {children}
    </Link>
  );
  return (
    <AppShell
      nav={nav}
      activeKey={navKey(area)}
      onNavigate={(path) => void navigate(path)}
      linkTo={linkTo}
      layout={session.user.nav_layout}
      header={(topNav, menu) => (
        <AppHeader
          appName="app.portal.name"
          session={session}
          menu={menu}
          roleText={
            approvals > 0
              ? t('portal.role.with_approver', { role: headerRole(t, session.user) })
              : undefined
          }
          start={
            <Flex align="center" gap={12} style={{ flex: 1, minWidth: 0 }}>
              <Typography.Text type="secondary" ellipsis data-testid="portal-name">
                {brandText(branding, 'portalName', locale) ?? t('app.portal.name')}
              </Typography.Text>
              {topNav}
            </Flex>
          }
          onOpenPalette={openSearch}
          onModeChange={saveMode}
          extra={<NotificationBell onOpen={(link) => void navigate(link)} />}
          onProfile={() => void navigate('/account')}
          onLogout={() => {
            clearAllKeptDrafts(); // an explicit sign-out: the next person here starts clean
            void logout();
          }}
          onLocaleChange={(locale) => {
            setUiLocale.mutate(locale, { onError: reportError });
          }}
          onNavLayoutChange={(layout) => {
            setNavLayout.mutate(layout, { onError: reportError });
          }}
        />
      )}
      banners={
        <>
          <ConnectivityBanner />
          <LocaleNotice navigationKey={pathname} />
          {pathname !== '/account' && <MfaReminder />}
          <LicenceBanners />
          {/* The full text is on the home page; banners there would only repeat it. */}
          {pathname !== '/' && (
            <AnnouncementBanners
              enabled={licence.has('incident')}
              onOpen={() => void navigate('/')}
            />
          )}
        </>
      }
    >
      <div id="main">
        <Outlet />
      </div>
    </AppShell>
  );
}
