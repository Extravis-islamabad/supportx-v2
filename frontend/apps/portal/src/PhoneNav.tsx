import { Menu, type MenuProps } from 'antd';
import type { ReactNode } from 'react';

import { BrandLogo, Drawer } from '@supportx/ui';

/**
 * The phone's navigation drawer (G2). Its own chunk, loaded only on a phone: the drawer is not
 * in the portal's first load, which must stay under its budget (REQ-PRT-023; #973's queue run).
 */
export default function PhoneNav({
  open,
  onClose,
  direction,
  label,
  selected,
  onClick,
  items,
}: {
  open: boolean;
  onClose: () => void;
  direction: 'ltr' | 'rtl';
  label: string;
  selected: string;
  onClick: MenuProps['onClick'];
  items: MenuProps['items'];
}): ReactNode {
  return (
    <Drawer
      open={open}
      onClose={onClose}
      // The start side: left, or right when the page reads right to left.
      placement={direction === 'rtl' ? 'right' : 'left'}
      width={280}
      title={<BrandLogo height={28} />}
      closable
      forceRender // the navigation is in the page even while closed (tests, screen readers)
      styles={{ body: { padding: 0 } }}
      id="portal-nav-drawer"
    >
      <nav aria-label={label} data-testid="portal-nav-drawer">
        <Menu mode="inline" selectedKeys={[selected]} onClick={onClick} items={items} />
      </nav>
    </Drawer>
  );
}
