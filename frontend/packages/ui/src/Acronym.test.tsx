import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { Acronym } from './Acronym';
import { AppShell } from './shell';
import { renderUi } from './test/render';

// Product owner, 2026-12-14: Urdu keeps industry acronyms (CMDB, SLA, CAB) in Latin letters and
// explains them in a tooltip (docs/guides/urdu-review.md).

const noop = () => undefined;

describe('Acronyms keep their letters and explain themselves', () => {
  it('the sidebar names CMDB in Latin letters in Urdu, with the full meaning on hover', async () => {
    renderUi(
      <AppShell
        nav={[
          {
            key: 'cmdb',
            path: '/cmdb',
            labelKey: 'nav.cmdb',
            meaningKey: 'term.cmdb',
            locked: false,
          },
        ]}
        activeKey={undefined}
        onNavigate={noop}
        header={() => <header />}
        layout="side"
      >
        <p>page</p>
      </AppShell>,
      { locale: 'ur' },
    );
    const item = await screen.findByTestId('nav-cmdb');
    const abbr = within(item).getByTestId('acronym');
    expect(abbr.textContent).toBe('CMDB');
    // A menu item is already a keyboard stop: the acronym inside it is not a second one.
    expect(abbr.hasAttribute('tabindex')).toBe(false);
    fireEvent.mouseEnter(abbr);
    expect(await screen.findByText('کنفیگریشن مینجمنٹ ڈیٹا بیس')).toBeTruthy();
  });

  it('a focusable acronym opens its meaning from the keyboard too', async () => {
    renderUi(
      <Acronym meaning="Service Level Agreement" focusable>
        SLA
      </Acronym>,
    );
    const abbr = screen.getByTestId('acronym');
    expect(abbr.getAttribute('tabindex')).toBe('0');
    fireEvent.focus(abbr);
    expect(await screen.findByText('Service Level Agreement')).toBeTruthy();
  });
});
