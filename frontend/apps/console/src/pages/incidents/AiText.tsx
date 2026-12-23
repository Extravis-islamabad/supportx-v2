import { Typography } from 'antd';
import type { CSSProperties } from 'react';

import { aiBlocks } from './aiBlocks';

/**
 * A-09 (Haider 12-17): an AI answer's plain text as a reader expects it: "- " lines as real
 * bullets and every line starting with a capital. Text only, never HTML (the model's words are
 * not trusted markup).
 */
export function AiText({
  text,
  testId,
  live = false,
  style,
}: {
  text: string | null;
  testId: string;
  live?: boolean;
  style?: CSSProperties;
}) {
  return (
    <div dir="auto" aria-live={live ? 'polite' : undefined} data-testid={testId} style={style}>
      {aiBlocks(text ?? '').map((block, n) =>
        block.kind === 'list' ? (
          <ul key={n} style={{ marginBlock: '0 8px', paddingInlineStart: 20 }}>
            {block.items.map((item, i) => (
              <li key={i}>{item}</li>
            ))}
          </ul>
        ) : (
          <Typography.Paragraph key={n} style={{ marginBottom: 8 }}>
            {block.text}
          </Typography.Paragraph>
        ),
      )}
    </div>
  );
}
