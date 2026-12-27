import { CloseOutlined } from '@ant-design/icons';
import { Button, Flex, Tag } from 'antd';
import { useKnownUser } from '@supportx/api-client';
import { useLabel } from '@supportx/ui';

import { UserPicker } from '../incidents/pickers';

const MAX = 10; // the server's NOTIFY_MAX (D-230)

/**
 * The people a contract tells of its renewal besides its owner (REQ-CON-006): each by name as
 * the server gave it (`names`), removable; one more added through the people search.
 */
export function NotifyPeople({
  value = [],
  onChange,
  names,
}: {
  value?: string[];
  onChange?: (value: string[]) => void;
  names: Record<string, string | null>;
}) {
  const t = useLabel();
  return (
    <Flex vertical gap={8} data-testid="contract-notify">
      {value.length > 0 && (
        <Flex gap={6} wrap>
          {value.map((id) => (
            <Person
              key={id}
              id={id}
              known={names[id]}
              onRemove={() => onChange?.(value.filter((x) => x !== id))}
            />
          ))}
        </Flex>
      )}
      {value.length < MAX && (
        <UserPicker
          value={null}
          onChange={(id) => {
            if (id !== null && !value.includes(id)) onChange?.([...value, id]);
          }}
          ariaLabel={t('contract.notify_add')}
          testId="contract-notify-add"
        />
      )}
    </Flex>
  );
}

/** One person's chip: named by the contract, or, for one just added, looked up. */
function Person({
  id,
  known,
  onRemove,
}: {
  id: string;
  known: string | null | undefined;
  onRemove: () => void;
}) {
  const t = useLabel();
  const looked = useKnownUser(known == null ? id : null);
  const name = known ?? looked.data?.display_name ?? t('contract.ref_set');
  return (
    <Tag style={{ margin: 0 }}>
      <bdi>{name}</bdi>
      <Button
        type="text"
        size="small"
        icon={<CloseOutlined />}
        aria-label={t('contract.notify_remove', { name })}
        onClick={onRemove}
      />
    </Tag>
  );
}
