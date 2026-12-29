import {
  BgColorsOutlined,
  DownOutlined,
  InfoCircleOutlined,
  SearchOutlined,
  UserOutlined,
} from '@ant-design/icons';
import {
  Avatar,
  Button,
  Dropdown,
  Flex,
  Grid,
  Layout,
  Popover,
  Select,
  Tag,
  Tooltip,
  Typography,
  theme,
  type MenuProps,
} from 'antd';
import { useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';

import type { MeResponse, NavLayout } from '@supportx/api-client';
import type { LabelKey, Locale } from '@supportx/labels';

import type { ThemeMode } from '../theme';

import { useAppearance, useLabel } from '../appearance';
import { AppearanceControls } from '../AppearanceControls';
import { isApplePlatform } from './platform';
import { AboutDialog } from './AboutDialog';
import { headerRole } from './headerRole';
import { HEADER_HEIGHT } from './headerHeight';

export interface AppHeaderProps {
  /** Labels key of the app's name, e.g. `app.console.name`. */
  appName: LabelKey;
  session: MeResponse;
  onLogout: () => void;
  /** Tenant switcher; omitted = no switcher (single tenant, or the portal). */
  onSwitchTenant?: (tenantId: string) => void;
  switchingTenant?: boolean;
  onProfile?: () => void;
  onOpenPalette?: () => void;
  extra?: ReactNode;
  /** App-specific entries in the user menu, after "My profile" (e.g. Available / Away). */
  menuItems?: NonNullable<MenuProps['items']>;
  /** Shown instead of the app name at the start of the row (top-bar navigation). */
  start?: ReactNode;
  /** Phones: the button that opens the navigation drawer, first in the row. */
  menu?: ReactNode;
  /**
   * What the header says the person is, in place of their most senior role: the portal names an
   * approver ("Requester · Approver") while approvals wait for them, as no role says so.
   */
  roleText?: string;
  /**
   * Where the user is, in place of the app's name (the console's breadcrumbs); `narrow` is the
   * phone-width header. Omitted: the app's name (the portal).
   */
  context?: (narrow: boolean) => ReactNode;
  /** Offer the navigation layout choice (console). */
  onNavLayoutChange?: (layout: NavLayout) => void;
  /** Store the language the user picks (it follows them to every device, QA BUG-04). */
  onLocaleChange?: (locale: Locale) => void;
  /** Store the theme the user picks (WP-042: it follows them like the language). */
  onModeChange?: (mode: ThemeMode) => void;
  /** The languages the tenant offers (WP-042); all when not given. */
  languages?: readonly string[];
}

/**
 * Whether the Appearance popover is open, kept outside the header component. A layout change
 * renders a different shell tree (the header remounts) and a language change re-renders the
 * whole app; with the popover's own state, the panel and its trigger then disagreed and the
 * first click after the change was lost (WP-014 follow-up). One store, so the popover keeps its
 * state across those re-renders and a single click always toggles it.
 */
let appearanceOpen = false;
const appearanceListeners = new Set<() => void>();

function setAppearanceOpen(open: boolean): void {
  if (open === appearanceOpen) return;
  appearanceOpen = open;
  appearanceListeners.forEach((listener) => {
    listener();
  });
}

function useAppearanceOpen(): boolean {
  return useSyncExternalStore(
    (listener) => {
      appearanceListeners.add(listener);
      return () => appearanceListeners.delete(listener);
    },
    () => appearanceOpen,
  );
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part.charAt(0))
    .join('')
    .toUpperCase();
}

/**
 * Top bar: search (command palette), appearance, tenant (switcher), user menu.
 *
 * Below the md breakpoint (phones, 360 px and up) it collapses (QA BUG-07): search and
 * appearance become icon buttons with accessible names, and the organisation (and its
 * switcher) moves into the user menu, so the page never scrolls sideways.
 */
export function AppHeader({
  appName,
  session,
  onLogout,
  onSwitchTenant,
  switchingTenant = false,
  onProfile,
  onOpenPalette,
  extra,
  menuItems,
  start,
  menu,
  roleText,
  context,
  onNavLayoutChange,
  onLocaleChange,
  onModeChange,
  languages,
}: AppHeaderProps) {
  const t = useLabel();
  const { token } = theme.useToken();
  const { mode, direction } = useAppearance();
  const [aboutOpen, setAboutOpen] = useState(false);
  const screens = Grid.useBreakpoint();
  // Narrow only when a small breakpoint was measured: before the first measurement (and where
  // nothing matches, as in tests without media queries) the header stays the wide one.
  const narrow = screens.md === false && (screens.xs === true || screens.sm === true);
  // Below 992 px search and appearance are icons too: the header also holds the notification
  // bell (WP-023), and at 768 px the top layout's menu left no room for their labels (BUG-07).
  const compact = narrow || (screens.md === true && screens.lg === false);
  const canSwitch = onSwitchTenant !== undefined && session.tenants.length > 1;
  const appearanceIsOpen = useAppearanceOpen();
  // Escape closes the panel wherever the focus is inside it (QA BUG-15), not only on its button.
  useEffect(() => {
    if (!appearanceIsOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setAppearanceOpen(false);
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
    };
  }, [appearanceIsOpen]);
  const tenantItems: MenuProps['items'] = narrow
    ? [
        // Who is signed in (QA10-P3-11): the narrow button shows only the initials, so the menu
        // names the person and their role first.
        {
          key: 'who',
          type: 'group',
          label: (
            <Flex vertical style={{ lineHeight: 1.3 }} data-testid="user-menu-who">
              <Typography.Text strong>{session.user.display_name}</Typography.Text>
              <Typography.Text
                type="secondary"
                style={{ fontSize: 12, maxWidth: 240 }}
                ellipsis={{ tooltip: roleText ?? headerRole(t, session.user) }}
              >
                {roleText ?? headerRole(t, session.user)}
              </Typography.Text>
            </Flex>
          ),
        },
        { type: 'divider' },
        {
          key: 'tenant',
          type: 'group',
          label: session.tenant.name,
          children: canSwitch
            ? session.tenants
                .filter((tenant) => tenant.id !== session.tenant.id)
                .map((tenant) => ({
                  key: `tenant-${tenant.id}`,
                  label: t('auth.switch_to', { tenant: tenant.name }),
                  disabled: switchingTenant,
                  onClick: () => {
                    onSwitchTenant(tenant.id);
                  },
                }))
            : [],
        },
        { type: 'divider' },
      ]
    : [];

  return (
    <Layout.Header
      role="banner"
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: narrow ? 8 : 16,
        paddingInline: narrow ? 12 : 24,
        minWidth: 0,
        // The white top bar (UI pass 2): one in every layout, a 1px line below it.
        minHeight: HEADER_HEIGHT,
        // It stays in view while the page scrolls: search, notifications and the user menu are
        // always at hand (QA 12-13 C-17; the admin menu already sticks just below it).
        position: 'sticky',
        top: 0,
        zIndex: token.zIndexBase + 10,
        backgroundColor: token.colorBgContainer,
        borderBottom: `1px solid ${mode === 'high_contrast' ? token.colorText : token.colorBorderSecondary}`,
        lineHeight: 'normal',
      }}
    >
      {menu}
      {start ?? context?.(narrow) ?? (
        <Typography.Text strong style={{ flex: 1 }}>
          {t(appName)}
        </Typography.Text>
      )}
      {/* D-245: a session from the dev-only quick sign-in is a QA tenant's demo persona: every
          page says so, in the console and the portal alike. */}
      {session.demo_session && (
        <Tag color="orange" style={{ marginInlineEnd: 0 }} data-testid="demo-session-tag">
          {t('shell.demo_session')}
        </Tag>
      )}
      {onOpenPalette !== undefined &&
        (compact ? (
          <Tooltip title={t('palette.open')}>
            <Button
              icon={<SearchOutlined />}
              aria-label={t('palette.open')}
              onClick={onOpenPalette}
              data-testid="open-palette"
            />
          </Tooltip>
        ) : (
          // Looks like the search field it opens (the command palette), not a button.
          <Button
            icon={<SearchOutlined />}
            onClick={onOpenPalette}
            data-testid="open-palette"
            aria-haspopup="dialog"
            style={{
              flex: '0 1 380px',
              justifyContent: 'flex-start',
              background: token.colorFillAlter,
              color: token.colorTextSecondary,
              fontWeight: 400,
            }}
          >
            <span style={{ flex: 1, textAlign: 'start' }}>{t('palette.open')}</span>
            <Typography.Text keyboard>
              {/* Keys read left to right in every language ("⌘ K", never "K ⌘" in RTL). */}
              <bdi dir="ltr">
                {t(isApplePlatform() ? 'palette.shortcut_mac' : 'palette.shortcut')}
              </bdi>
            </Typography.Text>
          </Button>
        ))}
      {extra}
      {narrow ? null : canSwitch ? (
        <Select
          data-testid="tenant-switcher"
          aria-label={t('auth.switch_tenant')}
          value={session.tenant.id}
          loading={switchingTenant}
          disabled={switchingTenant}
          onChange={onSwitchTenant}
          options={session.tenants.map((tenant) => ({ value: tenant.id, label: tenant.name }))}
          style={{ minWidth: 140, maxWidth: 240 }}
          popupMatchSelectWidth={false}
          labelRender={() => (
            <Typography.Text ellipsis={{ tooltip: session.tenant.name }} data-testid="tenant-name">
              {session.tenant.name}
            </Typography.Text>
          )}
        />
      ) : (
        // One line, cut with an ellipsis and the full name on hover (D-147 global fix 2).
        <Typography.Text
          data-testid="tenant-name"
          type="secondary"
          ellipsis={{ tooltip: session.tenant.name }}
          style={{ maxWidth: 240, whiteSpace: 'nowrap' }}
        >
          {session.tenant.name}
        </Typography.Text>
      )}
      <Popover
        content={
          <AppearanceControls
            navLayout={onNavLayoutChange === undefined ? undefined : session.user.nav_layout}
            onNavLayoutChange={onNavLayoutChange}
            onLocaleChange={onLocaleChange}
            onModeChange={onModeChange}
            languages={languages}
            vertical
          />
        }
        trigger="click"
        // Anchored on the menu's outer side, so it opens inward in both directions (QA 12-12:
        // in Arabic it ran off the screen's left edge).
        placement={direction === 'rtl' ? 'bottomLeft' : 'bottomRight'}
        open={appearanceIsOpen}
        onOpenChange={(open) => {
          // Opened only from the menu item; a click on the button or outside closes it.
          if (!open) setAppearanceOpen(false);
        }}
      >
        <Dropdown
          trigger={['click']}
          menu={{
            items: [
              ...tenantItems,
              {
                // Appearance lives in the user menu (D-147 global fix 2): it opens its panel
                // beside the menu button, as the header button used to.
                key: 'appearance',
                icon: <BgColorsOutlined />,
                label: <span data-testid="appearance-menu">{t('appearance.title')}</span>,
                onClick: () => {
                  setAppearanceOpen(true);
                },
              },
              ...(onProfile === undefined
                ? []
                : [
                    {
                      key: 'profile',
                      icon: <UserOutlined />,
                      label: t('nav.profile'),
                      onClick: onProfile,
                    },
                  ]),
              ...(menuItems ?? []),
              {
                key: 'about',
                icon: <InfoCircleOutlined />,
                label: t('about.open'),
                onClick: () => {
                  setAboutOpen(true);
                },
              },
              { key: 'logout', label: t('auth.sign_out'), onClick: onLogout, danger: true },
            ],
          }}
        >
          <Button
            type="text"
            data-testid="user-menu"
            data-appearance-open={appearanceIsOpen ? 'true' : 'false'}
            style={{ height: 'auto', paddingBlock: 4, paddingInline: narrow ? 4 : undefined }}
          >
            <Flex align="center" gap={8}>
              <Avatar aria-hidden style={{ background: token.colorPrimary }}>
                {initials(session.user.display_name)}
              </Avatar>
              {narrow && (
                // Named by its content, not an aria-label that differs from the initials it shows
                // (QA WP-036 BUG-07, axe label-content-name-mismatch).
                <span className="sx-visually-hidden">{`${t('shell.menu')}: ${session.user.display_name}`}</span>
              )}
              {!narrow && (
                <Flex vertical align="flex-start" style={{ lineHeight: 1.2 }}>
                  <Typography.Text strong data-testid="user-name">
                    {session.user.display_name}
                  </Typography.Text>
                  {/* A long job title ends in "…" with the whole of it on hover (QA-BID-006). */}
                  <Typography.Text
                    type="secondary"
                    style={{ fontSize: 12, maxWidth: 200 }}
                    ellipsis={{ tooltip: roleText ?? headerRole(t, session.user) }}
                    data-testid="user-role"
                  >
                    {roleText ?? headerRole(t, session.user)}
                  </Typography.Text>
                </Flex>
              )}
              <DownOutlined aria-hidden />
            </Flex>
          </Button>
        </Dropdown>
      </Popover>
      {/* Mounted only while open: it is the header's one server query (the version). */}
      {aboutOpen && (
        <AboutDialog
          open
          onClose={() => {
            setAboutOpen(false);
          }}
          appName={appName}
        />
      )}
    </Layout.Header>
  );
}
