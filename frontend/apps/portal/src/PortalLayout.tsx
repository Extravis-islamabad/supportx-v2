import { useQueryClient } from '@tanstack/react-query';
import { MenuOutlined } from '@ant-design/icons';
import { Button, Flex, Grid, Layout, Menu, Tooltip, Typography, theme, type MenuProps } from 'antd';
import { lazy, Suspense, useEffect, useState } from 'react';
import { Link, Outlet, useLocation, useMatches, useNavigate } from 'react-router';

import { clearAllKeptDrafts } from '@supportx/forms';
import {
  catalogKeys,
  portalKeys,
  portalSettingsKey,
  surveyKeys,
  useLogout,
  usePendingSurveys,
  approvalsCountText,
  usePortalSummary,
  useSession,
  useSetUiLocale,
  type Feature,
} from '@supportx/api-client';
import { refreshQueries, usePersonalChannel, useTenantChannel } from '@supportx/realtime';
import type { LabelKey } from '@supportx/labels';
import {
  AnnouncementBanners,
  AppHeader,
  BrandLogo,
  brandText,
  ConnectivityBanner,
  headerRole,
  LicenceBanners,
  LocaleNotice,
  MfaReminder,
  reportError,
  useAppearance,
  useDocumentTitle,
  useLabel,
  useLicence,
} from '@supportx/ui';

import { cameForApproval, rememberApprovalVisit } from './approverVisit';
import { MY_SURVEYS_CHANGED } from './portalEvents';
import { MY_REQUEST_TABS } from './pages/requests/myRequestTabs';

interface NavEntry {
  path: string;
  labelKey: LabelKey;
  feature?: Feature;
  /** Shown only while the person has some (or is on the page): most never get any (G2). */
  shownWhen?: 'tasks' | 'surveys' | 'approvals';
}

const NAV: NavEntry[] = [
  { path: '/', labelKey: 'nav.home' },
  // G1: one "My requests" over issues, service requests and changes (tabs on the page).
  { path: '/requests', labelKey: 'nav.my_requests' },
  // A requester can be an approver (REQ-SR-022 AC2); only approvers see it (Haider, 12-15).
  {
    path: '/approvals',
    labelKey: 'portal.approvals.title',
    feature: 'service_request',
    shownWhen: 'approvals',
  },
  // WP-047a S5: fulfilment tasks given to someone outside the desk (REQ-SR-050).
  {
    path: '/tasks',
    labelKey: 'portal.tasks.title',
    feature: 'service_request',
    shownWhen: 'tasks',
  },
  // Survey engine SV2c: your open surveys, answerable without mail (REQ-PRT-012, ADM-076).
  { path: '/surveys', labelKey: 'portal.surveys.title', shownWhen: 'surveys' },
  { path: '/catalog', labelKey: 'nav.catalog' },
  { path: '/knowledge', labelKey: 'nav.knowledge', feature: 'knowledge' },
  { path: '/announcements', labelKey: 'announcements.title' },
  { path: '/my-assets', labelKey: 'my_assets.title', feature: 'assets' },
];

// Phones only, and not in the first load (REQ-PRT-023).
const PhoneNav = lazy(() => import('./PhoneNav'));

/** The phone drawer's first group: where a requester or approver mostly goes (G2). */
const PHONE_FIRST = ['/', '/catalog', '/requests', '/approvals'];

const SUMMARY = [...portalKeys.all, 'summary'] as const;

/** The menu entry of a path: its own, or the area it lies in (`/requests/…` is My requests). */
function selected(pathname: string, search: string): string {
  // A request opened from Approvals belongs to Approvals (QA 12-14 R4-2).
  if (new URLSearchParams(search).get('from') === 'approvals') return '/approvals';
  const top = `/${pathname.split('/')[1] ?? ''}`;
  // Every kind of request is a tab of My requests (G1).
  return MY_REQUEST_TABS.some((tab) => tab.path === top) ? '/requests' : top;
}

/** Portal frame: one header with a simple top navigation; no sidebar, no command palette. */
export function PortalLayout() {
  const t = useLabel();
  const { branding, locale, direction } = useAppearance();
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
  const screens = Grid.useBreakpoint();
  const { token } = theme.useToken();
  // Phones as the console's shell decides them (AppShell): measured below `md`.
  const phone = screens.md === false && (screens.xs === true || screens.sm === true);
  const [drawer, setDrawer] = useState(false);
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
  const entry = (item: NavEntry) => ({
    key: item.path,
    // A real link (QA 12-13 P-01): open in a new tab, copy the address, and read as a link by
    // screen readers. antd stretches a menu item's link over the whole item. Out of the tab
    // order: the menu item is the focus stop, and antd keeps hidden copies of the items
    // (aria-hidden) to measure overflow, which must hold nothing focusable (axe
    // aria-hidden-focus, Stack smoke on #898).
    label: (
      <Link to={item.path} tabIndex={-1}>
        {t(item.labelKey)}
        {item.path === '/approvals' && approvals > 0 && (
          // A plain count, not antd's Badge: its scroll animation put the portal's first load
          // over the budget (REQ-PRT-023; the queue run of #973). The count is static text.
          <span
            style={{
              marginInlineStart: 6,
              padding: '0 6px',
              borderRadius: 10,
              fontSize: 12,
              lineHeight: '18px',
              display: 'inline-block',
              background: token.colorError,
              color: token.colorTextLightSolid,
            }}
            data-testid="portal-nav-approvals-count"
            aria-label={t('portal.nav.approvals_waiting', { count: approvals })}
          >
            {/* "N+" while a list read was cut (interim, until the SQL-total PR). */}
            {approvalsCountText(approvals, summary.data?.approvals_capped)}
          </span>
        )}
      </Link>
    ),
  });
  // The keyboard's way: Enter on a menu item goes there. A click on the link itself is the
  // link's own (new tab, middle click), so it is not navigated twice.
  const onMenuClick: MenuProps['onClick'] = ({ key, domEvent }) => {
    setDrawer(false);
    if (domEvent.target instanceof Element && domEvent.target.closest('a') !== null) return;
    void navigate(key);
  };
  const first = PHONE_FIRST.flatMap((path) => shown.filter((item) => item.path === path));
  const rest = shown.filter((item) => !PHONE_FIRST.includes(item.path));
  // G2: on a phone the eleven-tab bar hid most of the portal behind "…"; the console's pattern
  // instead, a menu button opening the navigation in a drawer, main destinations first. Not a
  // bottom bar: it would stack with the approval page's sticky Approve/Reject bar (G5).
  const menuButton = (
    <Tooltip title={t('nav.open_menu')}>
      <Button
        type="text"
        icon={<MenuOutlined />}
        aria-label={t('nav.open_menu')}
        aria-expanded={drawer}
        aria-controls="portal-nav-drawer"
        onClick={() => {
          setDrawer(true);
        }}
        data-testid="nav-menu-button"
      />
    </Tooltip>
  );
  return (
    <Layout style={{ minHeight: '100vh' }}>
      <AppHeader
        appName="app.portal.name"
        session={session}
        menu={phone ? menuButton : undefined}
        roleText={
          approvals > 0
            ? t('portal.role.with_approver', { role: headerRole(t, session.user) })
            : undefined
        }
        start={
          <Flex align="center" gap={12} style={{ flex: 1, minWidth: 0 }}>
            <BrandLogo height={28} />
            <Typography.Text type="secondary" ellipsis data-testid="portal-name">
              {brandText(branding, 'portalName', locale) ?? t('app.portal.name')}
            </Typography.Text>
          </Flex>
        }
        onProfile={() => void navigate('/account')}
        onLogout={() => {
          clearAllKeptDrafts(); // an explicit sign-out: the next person at this computer starts clean
          void logout();
        }}
        onLocaleChange={(locale) => {
          setUiLocale.mutate(locale, { onError: reportError });
        }}
      />
      {phone ? (
        <Suspense fallback={null}>
          <PhoneNav
            open={drawer}
            onClose={() => {
              setDrawer(false);
            }}
            direction={direction}
            label={t('nav.main')}
            selected={area}
            onClick={onMenuClick}
            items={[
              ...first.map(entry),
              ...(rest.length > 0 ? [{ type: 'divider' as const }] : []),
              ...rest.map(entry),
            ]}
          />
        </Suspense>
      ) : (
        <nav aria-label={t('nav.main')}>
          <Menu
            mode="horizontal"
            selectedKeys={[area]}
            onClick={onMenuClick}
            items={shown.map(entry)}
          />
        </nav>
      )}
      <ConnectivityBanner />
      <LocaleNotice navigationKey={pathname} />
      {pathname !== '/account' && <MfaReminder />}
      <LicenceBanners />
      {/* The full text is on the home page; banners there would only repeat it. */}
      {pathname !== '/' && (
        <AnnouncementBanners enabled={licence.has('incident')} onOpen={() => void navigate('/')} />
      )}
      <Layout.Content
        id="main"
        style={{ padding: 32, maxWidth: 1100, width: '100%', marginInline: 'auto' }}
      >
        <Outlet />
      </Layout.Content>
    </Layout>
  );
}
