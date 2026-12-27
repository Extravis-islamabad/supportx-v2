import { useQueryClient } from '@tanstack/react-query';
import { ShopOutlined } from '@ant-design/icons';
import { App as AntApp } from 'antd';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router';

import {
  loginUrl,
  queryKeys,
  readPending,
  catalogKeys,
  serviceRequestKeys,
  useLogout,
  useSetFormDensity,
  useSession,
  useSetNavLayout,
  useSetUiLocale,
  useSwitchTenant,
  useTenantSettings,
} from '@supportx/api-client';
import { clearAllKeptDrafts } from '@supportx/forms';
import {
  AnnouncementBanners,
  AppHeader,
  AppShell,
  brandText,
  CommandPalette,
  ConnectivityBanner,
  HeaderCrumbs,
  LicenceBanners,
  LocaleNotice,
  MfaReminder,
  NoticeStack,
  reportError,
  useAccess,
  useAppearance,
  useCommandPaletteShortcut,
  useCurrentCrumbs,
  useDocumentTitle,
  useLabel,
  useLicence,
  visibleNav,
  NotificationBell,
  usePersonalAppearance,
} from '@supportx/ui';
import { useTenantChannel } from '@supportx/realtime';

import { AvailabilitySwitch } from './AvailabilitySwitch';
import { EventDeliveryBanner } from './EventDeliveryBanner';
import { SupportBanner } from './SupportBanner';
import { RemindersDrawer } from './pages/incidents/RemindersDrawer';
import { ApprovalsDrawer } from './pages/requests/ApprovalsDrawer';
import { NotificationsBanner } from './notifications/NotificationsBanner';
import { useAvailabilityItem } from './useAvailabilityItem';
import { TechnicianVisibilityQuestion } from './pages/admin/TechnicianVisibility';
import { AuditAlertBanner } from './pages/admin/audit/AuditAlertBanner';
import { LoopBanner } from './pages/admin/automation/LoopBanner';
import { FilesBanner } from './pages/admin/files/FilesBanner';
import { pagesFor } from './pages/admin/setupMap';
import { usePaletteIncidents } from './pages/incidents/usePaletteIncidents';
import { usePaletteKnowledge } from './pages/knowledge/usePaletteKnowledge';

import { NAV } from './nav';
import { SlaMessagesBanner } from './SlaMessagesBanner';
import { UnsavedGuardProvider } from './unsaved';

/** Console frame: sidebar, header (tenant switcher, user menu), banners, command palette. */
export function ConsoleLayout() {
  const t = useLabel();
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const session = useSession().data;
  const logout = useLogout();
  const switchTenant = useSwitchTenant();
  const licence = useLicence();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteQuery, setPaletteQuery] = useState('');
  const openPalette = useCallback(() => {
    setPaletteOpen(true);
  }, []);
  useCommandPaletteShortcut(openPalette);

  // Incident settings changed by an admin anywhere (WP-020c): every open form, list and record
  // reloads its pick lists, labels and templates; nothing waits for a page refresh (§8).
  const queryClient = useQueryClient();
  useTenantChannel(
    (event) => {
      // Custom fields changed (WP-026): forms, records, lists and filters reload them.
      // Sites, groups, departments or desks changed (WP-021): pickers, lists and the admin pages.
      if (event.type === 'organization.structure_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.organization.all });
        void queryClient.invalidateQueries({ queryKey: queryKeys.access.all });
        return;
      }
      // The service catalog changed (WP-030/031: an item, a category, the settings or the starter
      // catalog): the admin screens, the raise page and the pickers refetch.
      if (event.type === 'service_catalog.changed') {
        void queryClient.invalidateQueries({ queryKey: catalogKeys.all });
        return;
      }
      // Rules, routing, auto-assignment or someone's availability changed (WP-029).
      if (event.type === 'automation.changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.automation.all });
        // A stopped loop also shows on the record's automation panel.
        void queryClient.invalidateQueries({ queryKey: [...queryKeys.incidents.all, 'history'] });
        return;
      }
      // Working calendars or holidays changed (WP-025): the SLA screens and the calendar pickers.
      if (event.type === 'sla.setup.changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.sla.all });
        return;
      }
      if (event.type === 'metadata.custom_fields_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.customFields.all });
        return;
      }
      if (event.type !== 'work_items.settings_changed') return;
      for (const key of [
        queryKeys.incidents.catalogue,
        queryKeys.incidents.categories,
        queryKeys.incidents.templates,
        serviceRequestKeys.settings,
      ]) {
        void queryClient.invalidateQueries({ queryKey: key });
      }
    },
    {
      covers: [
        queryKeys.organization.all,
        queryKeys.access.all,
        catalogKeys.all,
        queryKeys.automation.all,
        queryKeys.sla.all,
        queryKeys.customFields.all,
        queryKeys.incidents.catalogue,
        queryKeys.incidents.categories,
        queryKeys.incidents.templates,
        serviceRequestKeys.settings,
      ],
    },
  );

  const setNavLayout = useSetNavLayout(session?.user.id ?? '');
  const setUiLocale = useSetUiLocale(session?.user.id ?? '');
  const setFormDensity = useSetFormDensity(session?.user.id ?? '');
  const saveMode = usePersonalAppearance(session?.user ?? undefined);
  // Only the languages the tenant offers are offered (WP-042, REQ-ADM-052).
  const offered = useTenantSettings(session !== undefined && session !== null).data?.languages;
  // Technicians' Available / Away in the user menu below 1200 px (WP-029).
  const availabilityItems = useAvailabilityItem(
    session?.user.id ?? '',
    session?.user.user_type === 'technician' && licence.has('incident'),
  );
  // Preferences chosen just before a reload, whose save had not finished: applied and sent
  // again, so a quick reload never loses them (the flaky QA BUG-04 test was this race).
  const userId = session?.user.id;
  useEffect(() => {
    if (userId === undefined) return;
    const pending = readPending(userId);
    if (pending.ui_locale !== undefined) setUiLocale.mutate(pending.ui_locale);
    if (pending.nav_layout !== undefined) {
      setNavLayout.mutate(pending.nav_layout as Parameters<typeof setNavLayout.mutate>[0]);
    }
    if (pending.form_density !== undefined) {
      setFormDensity.mutate(pending.form_density as Parameters<typeof setFormDensity.mutate>[0]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per signed-in user
  }, [userId]);
  // A new page starts at its top, as a link would (QA BUG-17: a new record opened scrolled).
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [pathname]);
  const access = useAccess();
  const nav = useMemo(
    () =>
      visibleNav(NAV, { canAny: access.canAny, has: licence.has, managesLicence: licence.isAdmin }),
    [access, licence],
  );
  const commands = useMemo(
    () => [
      ...nav
        .filter((item) => !item.locked)
        .map((item) => ({ key: item.key, title: t(item.labelKey), path: item.path })),
      { key: 'profile', title: t('nav.profile'), path: '/profile' },
      // Setup pages by name, explanation and keywords (WP-042, REQ-ADM-107), once typing.
      ...pagesFor(access.can).map((page) => ({
        key: `setup-${page.key}`,
        title: `${t('setup.title')} › ${t(page.labelKey)}`,
        subtitle: t(`setup.page.${page.key}.description`),
        keywords: `${t(`setup.page.${page.key}.description`)} ${t(`setup.page.${page.key}.keywords`)}`,
        path: `/admin/${page.key}`,
        searchOnly: true,
      })),
    ],
    [nav, t, access.can],
  );
  const paletteRecords = usePaletteIncidents(
    paletteOpen,
    paletteQuery,
    session?.user.id ?? null,
    access.can('incidents.view') && licence.has('incident'),
  );
  const paletteKnowledge = usePaletteKnowledge(
    paletteOpen,
    paletteQuery,
    access.can('knowledge.view'),
  );
  const paletteGroups = [paletteRecords, paletteKnowledge].filter(
    (group): group is NonNullable<typeof group> => group !== undefined,
  );
  const section = pathname.split('/')[1] ?? '';
  // A nav item two levels deep (/purchasing/receive, Annexure B item 22) wins over its section.
  const nested = NAV.find((item) => item.path === `/${pathname.split('/').slice(1, 3).join('/')}`);
  const activeKey = nested?.key ?? (section === '' ? 'home' : section);
  // Where the user is (2026-10-28): the page's own crumbs, else its section; the tab says it too.
  const sectionItem = NAV.find((item) => item.key === activeKey);
  const sectionCrumbs = useMemo(
    () =>
      sectionItem === undefined
        ? section === 'profile'
          ? [{ label: t('nav.profile') }]
          : []
        : [{ label: t(sectionItem.labelKey), path: sectionItem.path }],
    [sectionItem, section, t],
  );
  const crumbs = useCurrentCrumbs(sectionCrumbs);
  const { branding, locale } = useAppearance();
  useDocumentTitle(crumbs, brandText(branding, 'productName', locale) ?? t('product.name'));

  if (session === undefined || session === null) return null; // SessionGate renders only with one

  return (
    // Every edit drawer and dialog asks before leaving the page with unsaved input (QA P1-03).
    <UnsavedGuardProvider>
      <AppShell
        nav={nav}
        activeKey={activeKey}
        layout={session.user.nav_layout}
        onNavigate={(path) => void navigate(path)}
        header={(topNav, menu) => (
          <AppHeader
            appName="app.console.name"
            session={session}
            start={topNav ?? undefined}
            menu={menu}
            context={(narrow) => (
              <HeaderCrumbs
                crumbs={crumbs}
                narrow={narrow}
                onNavigate={(path) => void navigate(path)}
              />
            )}
            onNavLayoutChange={(layout) => {
              setNavLayout.mutate(layout, { onError: reportError });
            }}
            onLocaleChange={(locale) => {
              setUiLocale.mutate(locale, { onError: reportError });
            }}
            onModeChange={saveMode}
            languages={offered}
            onLogout={() => {
              clearAllKeptDrafts(); // an explicit sign-out: the next person at this computer starts clean
              void logout();
            }}
            onProfile={() => void navigate('/profile')}
            onOpenPalette={openPalette}
            menuItems={[
              ...availabilityItems,
              {
                // D-129: staff open the requester portal from here (as a requester sees it).
                key: 'requester-portal',
                icon: <ShopOutlined />,
                label: t('nav.requester_portal'),
                onClick: () => {
                  window.open(loginUrl('portal', '/'), '_blank', 'noopener');
                },
              },
            ]}
            extra={
              <>
                {licence.has('service_request') && <ApprovalsDrawer />}
                {licence.has('incident') && <RemindersDrawer />}
                <NotificationBell onOpen={(link) => void navigate(link)} />
                {session.user.user_type === 'technician' && licence.has('incident') && (
                  <AvailabilitySwitch userId={session.user.id} />
                )}
              </>
            }
            switchingTenant={switchTenant.isPending}
            onSwitchTenant={(tenantId) => {
              switchTenant.mutate(tenantId, {
                onSuccess: (me) => {
                  void message.success(t('auth.tenant_switched', { tenant: me.tenant.name }));
                  void navigate('/');
                },
              });
            }}
          />
        )}
        banners={
          <>
            {/* A vendor support session says so on every page, never behind "N more" (S4c-3). */}
            <LocaleNotice navigationKey={pathname} />
            <SupportBanner />
            {/* One notice at a time, the others behind "N more notices · View" (D-124). */}
            <NoticeStack testId="shell-notices">
              <ConnectivityBanner />
              <EventDeliveryBanner />
              {pathname !== '/profile' && <MfaReminder />}
              <LicenceBanners />
              <AuditAlertBanner />
              <LoopBanner />
              <SlaMessagesBanner />
              <FilesBanner />
              <NotificationsBanner />
              <TechnicianVisibilityQuestion />
              <AnnouncementBanners
                enabled={licence.has('incident')}
                onOpen={(id) => void navigate(`/announcements/${id}`)}
              />
            </NoticeStack>
          </>
        }
      >
        <Outlet />
        <CommandPalette
          open={paletteOpen}
          onOpenChange={setPaletteOpen}
          commands={commands}
          onNavigate={(path) => void navigate(path)}
          onQueryChange={setPaletteQuery}
          records={paletteGroups.length > 0 ? paletteGroups : undefined}
        />
      </AppShell>
    </UnsavedGuardProvider>
  );
}
