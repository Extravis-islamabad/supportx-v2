import { Flex, Typography, theme } from 'antd';
import type { ReactNode } from 'react';

import { SPACE, TYPE } from '@supportx/ui';

/**
 * A titled section in the purchase order's main column (VMQA-61 (1)): the same title size and
 * divider as the properties panel's cards beside it, so "Items" reads like "Order" and "Totals".
 * `extra` sits at the line's end (an Add button).
 */
export function SectionTitle({
  children,
  extra,
  testId,
}: {
  children: ReactNode;
  extra?: ReactNode;
  testId?: string;
}) {
  const { token } = theme.useToken();
  return (
    <Flex
      align="center"
      justify="space-between"
      gap={SPACE.xs}
      wrap
      style={{
        paddingBottom: SPACE.xs,
        borderBottom: `1px solid ${token.colorBorderSecondary}`,
      }}
    >
      <Typography.Title
        level={2}
        style={{ margin: 0, fontSize: TYPE.body, fontWeight: 600 }}
        data-testid={testId}
      >
        {children}
      </Typography.Title>
      {extra}
    </Flex>
  );
}
