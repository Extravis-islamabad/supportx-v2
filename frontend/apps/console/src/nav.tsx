import {
  AlertOutlined,
  AppstoreOutlined,
  BarChartOutlined,
  DashboardOutlined,
  DesktopOutlined,
  BookOutlined,
  BugOutlined,
  ClusterOutlined,
  CheckSquareOutlined,
  HomeOutlined,
  ImportOutlined,
  InboxOutlined,
  NotificationOutlined,
  RocketOutlined,
  SettingOutlined,
  ShoppingCartOutlined,
  SwapOutlined,
} from '@ant-design/icons';

import { type NavItem } from '@supportx/ui';

import { SETUP_PERMISSIONS } from './pages/admin/setupMap';

/**
 * Console sections. `permissions` decide who sees a section (WP-016); `feature` ties it to the
 * licence (WP-009): outside the plan it is hidden, or shown locked to whoever manages the licence.
 */
export const NAV: readonly NavItem[] = [
  { key: 'home', path: '/', labelKey: 'nav.home', icon: <HomeOutlined /> },
  // WP-046a S1 (REQ-INC-076): every user's tasks on every type.
  { key: 'my_tasks', path: '/my-tasks', labelKey: 'nav.my_tasks', icon: <CheckSquareOutlined /> },
  {
    key: 'incidents',
    path: '/incidents',
    labelKey: 'nav.incidents',
    icon: <AlertOutlined />,
    feature: 'incident',
    permissions: ['incidents.view'],
  },
  {
    key: 'requests',
    path: '/requests',
    labelKey: 'nav.requests',
    icon: <InboxOutlined />,
    feature: 'service_request',
    permissions: ['requests.view'],
  },
  {
    key: 'problems',
    path: '/problems',
    labelKey: 'nav.problems',
    icon: <BugOutlined />,
    feature: 'problem',
    permissions: ['problems.view'],
  },
  {
    key: 'changes',
    path: '/changes',
    labelKey: 'nav.changes',
    icon: <SwapOutlined />,
    feature: 'change',
    permissions: ['changes.view'],
  },
  {
    key: 'releases',
    path: '/releases',
    labelKey: 'nav.releases',
    icon: <RocketOutlined />,
    feature: 'release',
    permissions: ['releases.view'],
  },
  {
    key: 'assets',
    path: '/assets',
    labelKey: 'nav.assets',
    icon: <AppstoreOutlined />,
    feature: 'assets',
    permissions: ['assets.view'],
  },
  {
    // WP-065 B1: purchase orders (the procurement licence).
    key: 'purchasing',
    path: '/purchasing',
    labelKey: 'nav.purchasing',
    icon: <ShoppingCartOutlined />,
    feature: 'procurement',
    permissions: ['purchase_orders.view'],
  },
  {
    // Annexure B item 22: phone-first receiving for store-keepers, who may hold
    // purchase_orders.receive alone (its own item, so they see it without Purchasing).
    key: 'purchasing_receive',
    path: '/purchasing/receive',
    labelKey: 'nav.purchasing_receive',
    icon: <ImportOutlined />,
    feature: 'procurement',
    permissions: ['purchase_orders.receive'],
  },
  {
    // WP-065 L1: the software catalogue (titles, manufacturers, categories, types).
    key: 'software',
    path: '/software',
    labelKey: 'nav.software',
    icon: <DesktopOutlined />,
    feature: 'assets',
    permissions: ['software.view'],
  },
  {
    key: 'cmdb',
    path: '/cmdb',
    labelKey: 'nav.cmdb',
    meaningKey: 'term.cmdb',
    icon: <ClusterOutlined />,
    feature: 'cmdb',
    permissions: ['cmdb.view'],
  },
  {
    key: 'knowledge',
    path: '/knowledge',
    labelKey: 'nav.knowledge',
    icon: <BookOutlined />,
    feature: 'knowledge',
    permissions: ['knowledge.view'],
  },
  {
    key: 'announcements',
    path: '/announcements',
    labelKey: 'nav.announcements',
    icon: <NotificationOutlined />,
    feature: 'incident',
    permissions: ['announcements.view'],
  },
  {
    key: 'dashboards',
    path: '/dashboards',
    labelKey: 'nav.dashboards',
    icon: <DashboardOutlined />,
    permissions: ['reports.view'],
  },
  {
    key: 'reports',
    path: '/reports',
    labelKey: 'nav.reports',
    icon: <BarChartOutlined />,
    permissions: ['reports.view'],
  },
  {
    key: 'admin',
    path: '/admin',
    labelKey: 'nav.admin',
    icon: <SettingOutlined />,
    // The setup menu decides: Admin shows when any setup page would (one source).
    permissions: SETUP_PERMISSIONS,
  },
];

/** Sections that only show "coming soon" until their module exists. */
// Sections still shown as a placeholder (problems since WP-044a, releases since WP-058a, assets
// since WP-049a, changes since the change screens, the CMDB since WP-053 S1): none now.
export const SECTION_KEYS: readonly string[] = [];

export function navItem(key: string): NavItem | undefined {
  return NAV.find((item) => item.key === key);
}
