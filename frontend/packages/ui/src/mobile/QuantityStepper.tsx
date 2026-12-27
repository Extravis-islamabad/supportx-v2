import { MinusOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Flex, InputNumber } from 'antd';

import { useLabel } from '../appearance';

/**
 * A count to set with a thumb (mobile receiving, Annexure B item 22): big − and + either side
 * of the number, which can also be typed. Kept between `min` and `max` (a delivery's open
 * quantity); the buttons stop at the ends. Shared by every phone-first screen (packages/ui).
 */
export function QuantityStepper({
  value,
  onChange,
  min = 0,
  max,
  name,
  testId = 'quantity-stepper',
}: {
  value: number;
  onChange: (value: number) => void;
  min?: number;
  max: number;
  /** What is counted, for screen readers ("Laptops received"). */
  name: string;
  testId?: string;
}) {
  const t = useLabel();
  const set = (next: number) => {
    onChange(Math.min(max, Math.max(min, Math.round(next))));
  };
  return (
    <Flex align="center" gap={8} data-testid={testId}>
      <Button
        size="large"
        icon={<MinusOutlined />}
        aria-label={t('stepper.decrease', { name })}
        disabled={value <= min}
        onClick={() => {
          set(value - 1);
        }}
        data-testid={`${testId}-minus`}
      />
      <InputNumber
        size="large"
        min={min}
        max={max}
        precision={0}
        value={value}
        aria-label={name}
        style={{ width: 88, textAlign: 'center' }}
        onChange={(next) => {
          if (typeof next === 'number') set(next);
        }}
        data-testid={`${testId}-value`}
      />
      <Button
        size="large"
        icon={<PlusOutlined />}
        aria-label={t('stepper.increase', { name })}
        disabled={value >= max}
        onClick={() => {
          set(value + 1);
        }}
        data-testid={`${testId}-plus`}
      />
    </Flex>
  );
}
