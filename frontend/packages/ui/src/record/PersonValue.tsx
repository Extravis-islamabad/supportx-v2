import { UserOutlined } from '@ant-design/icons';
import { Avatar, Flex, Tooltip, Typography, theme } from 'antd';

import { TYPE } from '../density';

import { initials } from './initials';

/**
 * A person on a record's panel (QA 12-12 panel pattern): avatar and name, the address on hover.
 * The avatar is the brand colour with white initials, as the header and presence avatars
 * (WCAG AA in every mode); it is decoration (aria-hidden): the name is the text. Nobody yet reads
 * as a dashed empty avatar and the caller's words ("Not assigned").
 */
export function PersonValue({
  name,
  email,
  nobody,
  testId,
}: {
  /** The name to show, already masked where the reader may not see it (D-180); null: nobody. */
  name: string | null;
  email?: string | null;
  /** What nobody reads as. */
  nobody?: string;
  /** On the name, so a test reads the name alone. */
  testId?: string;
}) {
  const { token } = theme.useToken();
  if (name === null) {
    return (
      <Flex align="center" gap={6} data-person="nobody">
        <Avatar
          size={20}
          aria-hidden
          icon={<UserOutlined />}
          style={{
            background: 'transparent',
            color: token.colorTextSecondary,
            border: `1px dashed ${token.colorBorder}`,
            flex: 'none',
          }}
        />
        <Typography.Text type="secondary" style={{ fontSize: TYPE.data }} data-testid={testId}>
          {nobody}
        </Typography.Text>
      </Flex>
    );
  }
  const body = (
    <Flex align="center" gap={6} style={{ minWidth: 0 }} data-person="named">
      <Avatar
        size={20}
        aria-hidden
        style={{ background: token.colorPrimary, fontSize: 10, flex: 'none' }}
      >
        {initials(name)}
      </Avatar>
      <bdi
        data-testid={testId}
        style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
      >
        {name}
      </bdi>
    </Flex>
  );
  return email ? <Tooltip title={<bdi>{email}</bdi>}>{body}</Tooltip> : body;
}
