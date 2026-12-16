import { ShoppingCartOutlined } from '@ant-design/icons';
import { Badge, Button } from 'antd';
import { useNavigate } from 'react-router';

import { useCartCount } from '@supportx/api-client';
import { useLabel } from '@supportx/ui';

/**
 * The header's way to the cart (WP-047b S4b-2): shown only while it holds something, with the
 * count the server gives (never read from the lines). Live: the layout refreshes it when the
 * person's own channel says the cart changed (another tab, the order that emptied it).
 */
export function CartButton({ enabled }: { enabled: boolean }) {
  const t = useLabel();
  const navigate = useNavigate();
  const count = useCartCount(enabled).data ?? 0;
  if (!enabled || count === 0) return null;
  return (
    <Badge count={count} size="small" offset={[-4, 4]}>
      <Button
        type="text"
        icon={<ShoppingCartOutlined />}
        aria-label={t('portal.cart.open', { count })}
        onClick={() => void navigate('/cart')}
        data-testid="portal-cart-button"
      />
    </Badge>
  );
}
