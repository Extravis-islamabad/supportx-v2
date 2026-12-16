import { useNavigate } from 'react-router';

import { NoAccess, useAccess, useLabel, usePageCrumbs } from '@supportx/ui';

import { PurchaseOrderFormDrawer } from './PurchaseOrderForm';
import { PurchaseOrdersPage } from './PurchaseOrdersPage';

/** A new purchase order (WP-065 B1): the form over the list; it opens the order when saved. */
export function NewPurchaseOrderPage() {
  const t = useLabel();
  const navigate = useNavigate();
  const { can } = useAccess();
  usePageCrumbs([
    { label: t('nav.purchasing'), path: '/purchasing' },
    { label: t('purchase_order.action.new') },
  ]);
  if (!can('purchase_orders.create')) return <NoAccess titleKey="nav.purchasing" />;
  return (
    <>
      <PurchaseOrdersPage />
      <PurchaseOrderFormDrawer
        onClose={() => void navigate('/purchasing')}
        onCreated={(made) => void navigate(`/purchasing/orders/${made.id}`, { replace: true })}
      />
    </>
  );
}
