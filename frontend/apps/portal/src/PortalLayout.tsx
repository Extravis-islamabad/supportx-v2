import { useQueryClient } from '@tanstack/react-query';
import { Flex, Layout, Menu, Typography } from 'antd';
import { Link, Outlet, useLocation, useMatches, useNavigate } from 'react-router';

import { clearAllKeptDrafts } from '@supportx/forms';
import {
  cartKeys,
  catalogKeys,
  portalSettingsKey,
  useLogout,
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
  LicenceBanners,
  LocaleNotice,
  MfaReminder,
  reportError,
  useAppearance,
  useDocumentTitle,
  useLabel,
  useLicence,
} from '@supportx/ui';

import { CartButton } from './pages/cart/CartButton';

const NAV: { path: string; labelKey: LabelKey; feature?: Feature }[] = [
  { path: '/', labelKey: 'nav.home' },
  { path: '/requests', labelKey: 'nav.my_requests' },
  // WP-030 D9: the requester's service requests, and approvals waiting for them (a requester can be an approver, REQ-SR-022 AC2).
  {
    path: '/service-requests',
    labelKey: 'portal.service_requests.title',
    feature: 'service_request',
  },
  { path: '/approvals', labelKey: 'portal.approvals.title', feature: 'service_request' },
  // WP-047a S5: fulfilment tasks given to someone outside the desk (REQ-SR-050).
  { path: '/tasks', labelKey: 'portal.tasks.title', feature: 'service_request' },
  // Survey engine SV2c: your open surveys, answerable without mail (REQ-PRT-012, ADM-076).
  { path: '/surveys', labelKey: 'portal.surveys.title' },
  // WP-045d S4a: the changes a requester raised (REQ-CHG-109).
  { path: '/changes', labelKey: 'portal.changes.title', feature: 'change' },
  { path: '/catalog', labelKey: 'nav.catalog' },
  { path: '/knowledge', labelKey: 'nav.knowledge', feature: 'knowledge' },
  { path: '/announcements', labelKey: 'announcements.title' },
  { path: '/my-assets', labelKey: 'my_assets.title', feature: 'assets' },
];

/** The menu entry of a path: its own, or the area it lies in (`/requests/…` is My requests). */
function selected(pathname: string, search: string): string {
  // A request opened from Approvals belongs to Approvals (QA 12-14 R4-2).
  if (new URLSearchParams(search).get('from') === 'approvals') return '/approvals';
  const area = NAV.find((item) => item.path !== '/' && pathname.startsWith(`${item.path}/`));
  return area?.path ?? pathname;
}

/** Portal frame: one header with a simple top navigation; no sidebar, no command palette. */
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
  // The catalog changed (WP-031: an item published or retired, a category, the settings): the
  // catalog pages refetch what the requester may see, live (§8).
  const queryClient = useQueryClient();
  useTenantChannel(
    (event) => {
      if (event.covered === true) return; // the hook refreshed both already (§8.3)
      if (event.type === 'service_catalog.changed') {
        void queryClient.invalidateQueries({ queryKey: catalogKeys.all });
      }
      // WP-032 D8: a portal setting changed: open portals take it at once (REQ-PRT-031 AC2).
      if (event.type === 'work_items.portal_settings_changed') {
        void queryClient.invalidateQueries({ queryKey: portalSettingsKey });
      }
    },
    { covers: [catalogKeys.all, portalSettingsKey] },
  );
  // REQ-CAT-015 AC3: the person's own access changed (a new department, site, group or role):
  // the catalog shows what is now open to them, without signing in again.
  usePersonalChannel(
    (event) => {
      if (event.type === 'access.changed') {
        refreshQueries(queryClient, catalogKeys.all); // with the first-subscribe catch-up (lane C)
      }
      // WP-047b S4b-2: the cart changed (another tab, or the order that emptied it): its count
      // and lines refresh. The message names the form only, never what the cart holds.
      if (event.type === 'work_items.draft_changed' && event.ids.includes('cart')) {
        refreshQueries(queryClient, cartKeys.all);
      }
    },
    { covers: [catalogKeys.all, cartKeys.all] },
  );
  if (session === undefined || session === null) return null;
  return (
    <Layout style={{ minHeight: '100vh' }}>
      <AppHeader
        appName="app.portal.name"
        session={session}
        start={
          <Flex align="center" gap={12} style={{ flex: 1, minWidth: 0 }}>
            <BrandLogo height={28} />
            <Typography.Text type="secondary" ellipsis data-testid="portal-name">
              {brandText(branding, 'portalName', locale) ?? t('app.portal.name')}
            </Typography.Text>
          </Flex>
        }
        extra={<CartButton enabled={licence.has('service_request')} />}
        onProfile={() => void navigate('/account')}
        onLogout={() => {
          clearAllKeptDrafts(); // an explicit sign-out: the next person at this computer starts clean
          void logout();
        }}
        onLocaleChange={(locale) => {
          setUiLocale.mutate(locale, { onError: reportError });
        }}
      />
      <nav aria-label={t('nav.main')}>
        <Menu
          mode="horizontal"
          selectedKeys={[selected(pathname, search)]}
          // The keyboard's way: Enter on a menu item goes there. A click on the link itself is the
          // link's own (new tab, middle click), so it is not navigated twice.
          onClick={({ key, domEvent }) => {
            if (domEvent.target instanceof Element && domEvent.target.closest('a') !== null) return;
            void navigate(key);
          }}
          items={NAV.filter((item) => !item.feature || licence.has(item.feature)).map((item) => ({
            key: item.path,
            // A real link (QA 12-13 P-01): open in a new tab, copy the address, and read as a link
            // by screen readers. antd stretches a menu item's link over the whole item. Out of
            // the tab order: the menu item is the focus stop, and antd keeps hidden copies of
            // the items (aria-hidden) to measure overflow, which must hold nothing focusable
            // (axe aria-hidden-focus, Stack smoke on #898).
            label: (
              <Link to={item.path} tabIndex={-1}>
                {t(item.labelKey)}
              </Link>
            ),
          }))}
        />
      </nav>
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
