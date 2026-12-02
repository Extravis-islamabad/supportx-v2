import { InfoCircleOutlined } from '@ant-design/icons';
import { useLabels } from '@supportx/labels';
import { Typography } from 'antd';

/**
 * The one notice every AI answer and draft carries (REQ-AI-047): AI can be wrong, a person should
 * check. Part of the result's layout (rendered with it, never after it loads), so it never moves
 * content under the pointer; in the reader's language and direction.
 */
export function AiNotice() {
  const t = useLabels();
  return (
    <Typography.Text type="secondary" style={{ fontSize: 12 }} data-testid="ai-notice">
      <InfoCircleOutlined aria-hidden style={{ marginInlineEnd: 4 }} />
      {t('ai.notice.can_be_wrong')}
    </Typography.Text>
  );
}
