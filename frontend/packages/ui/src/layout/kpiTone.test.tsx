import { render, screen } from '@testing-library/react';
import { theme } from 'antd';
import { describe, expect, it } from 'vitest';

import { buildTheme } from '../theme';
import { contrastRatio, kpiToneColour } from '../tones';
import { KpiTile } from './ListPage';

// #897: a KPI tile in "warning" failed axe colour contrast on a light card (Ant Design's
// warning text is 1.9:1). Each tone is measured on the card itself, in every mode: axe skips
// contrast on Arabic text, so this check is what covers the Arabic screens (lane B).
// The app's own card colour per mode (buildTheme; dark is #1C1D23), never Ant Design's default.
const card = (mode: 'light' | 'dark' | 'high_contrast') =>
  theme.getDesignToken(buildTheme(mode)).colorBgContainer;

describe('a KPI tile tone', () => {
  for (const mode of ['light', 'dark', 'high_contrast'] as const) {
    for (const tone of ['danger', 'warning', 'success'] as const) {
      it(`${tone} reads at 4.5:1 or more on the ${mode} card`, () => {
        const ratio = contrastRatio(kpiToneColour(mode, tone, '#000000'), card(mode));
        expect(ratio).toBeGreaterThanOrEqual(4.5);
      });
    }
  }
});

describe('a KPI tile outside an appearance provider', () => {
  it('still renders, in the light theme', () => {
    render(<KpiTile label="Locked sign-ins" value={3} tone="warning" testId="tile" />);
    const value = screen.getByText('3');
    expect(value.style.color).toBe('rgb(135, 77, 0)'); // #874d00, the light warning tone
  });
});
