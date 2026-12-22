import { Flex, Typography } from 'antd';
import type { ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router';

import { Tabs, useLabel, useLicence } from '@supportx/ui';

import { MY_REQUEST_TABS } from './myRequestTabs';

/**
 * "My requests" with the kind of request as tabs (Haider's portal pass, G1): issues, service
 * requests and changes were three menu entries, two of them called "My requests", so open
 * service requests looked missing. Each tab is its own page and address (mail links keep
 * working); the strip hides when the plan has one kind only.
 */
export function MyRequestsHeader({ action }: { action?: ReactNode }) {
  const t = useLabel();
  const licence = useLicence();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const tabs = MY_REQUEST_TABS.filter((tab) => !tab.feature || licence.has(tab.feature));
  return (
    <Flex vertical gap={8}>
      <Flex align="center" justify="space-between" gap={12} wrap>
        <Typography.Title level={1} style={{ margin: 0 }}>
          {t('nav.my_requests')}
        </Typography.Title>
        {action}
      </Flex>
      {tabs.length > 1 && (
        <Tabs
          activeKey={pathname}
          onChange={(key) => void navigate(key)}
          items={tabs.map((tab) => ({ key: tab.path, label: t(tab.labelKey) }))}
          aria-label={t('portal.my_requests.tabs')}
          data-testid="portal-my-requests-tabs"
          tabBarStyle={{ marginBottom: 0 }}
        />
      )}
    </Flex>
  );
}
