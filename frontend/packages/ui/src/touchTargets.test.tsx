import { render, screen } from '@testing-library/react';
import { Button } from 'antd';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AppearanceProvider } from './AppearanceProvider';

// R-03 (the coordinator, 12-21): one dense design for a mouse, but touch targets stay 40 px+ on
// phones in every app. Below `md` the provider serves the comfortable scale at the large size.

function viewport(width: number) {
  vi.stubGlobal('matchMedia', (query: string) => {
    const min = /min-width:\s*([\d.]+)px/.exec(query);
    const max = /max-width:\s*([\d.]+)px/.exec(query);
    const matches =
      (min === null || width >= Number(min[1])) && (max === null || width <= Number(max[1]));
    return {
      matches,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    };
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('touch targets (R-03)', () => {
  it('a phone gets large controls, even in the dense console scale', () => {
    viewport(390);
    render(
      <AppearanceProvider density="compact">
        <Button data-testid="action">Send</Button>
      </AppearanceProvider>,
    );
    expect(screen.getByTestId('action').className).toContain('ant-btn-lg');
  });

  it('a desktop keeps the dense size', () => {
    viewport(1440);
    render(
      <AppearanceProvider density="compact">
        <Button data-testid="action">Send</Button>
      </AppearanceProvider>,
    );
    expect(screen.getByTestId('action').className).not.toContain('ant-btn-lg');
  });
});
