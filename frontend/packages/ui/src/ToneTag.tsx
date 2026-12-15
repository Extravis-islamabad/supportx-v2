import { Tag } from 'antd';
import type { ReactNode } from 'react';

import { useAppearance } from './appearance';
import { TAG_TONES, type Tone, type ToneColours } from './tones';

/** A tag in a readable tone of the current theme (QA BUG-01; palette and checks in tones.ts). */
export function ToneTag({
  tone,
  icon,
  children,
  testId,
  wrap = false,
}: {
  tone: Tone;
  icon?: ReactNode;
  children: ReactNode;
  testId?: string;
  /** A long value (a tenant's own state name) wraps inside its card instead of running past it. */
  wrap?: boolean;
}) {
  const { mode } = useAppearance();
  // A tone looked up from data (a status the map does not know yet, a partial answer) falls
  // back to the neutral one: a tag's colour never takes the whole page down.
  const palette: Partial<Record<string, ToneColours>> = TAG_TONES[mode];
  const colours = palette[tone] ?? TAG_TONES[mode].default;
  return (
    <Tag
      icon={icon}
      data-tone={tone}
      data-testid={testId}
      style={{
        color: colours.color,
        background: colours.background,
        borderColor: colours.border,
        marginInlineEnd: 0,
        ...(wrap ? { whiteSpace: 'normal', overflowWrap: 'anywhere', maxWidth: '100%' } : {}),
      }}
    >
      {children}
    </Tag>
  );
}
