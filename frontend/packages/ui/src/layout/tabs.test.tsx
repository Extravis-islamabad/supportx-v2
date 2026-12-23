import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AppearanceProvider } from '../AppearanceProvider';

import { Tabs } from './Tabs';

// A-10 (Haider 12-17): a tab row that does not fit offers a "More" menu of the tabs out of view.
// Its button sits outside the tab list (axe aria-required-children), at the row's end.

const items = Array.from({ length: 9 }, (_, i) => ({
  key: `t${String(i)}`,
  label: `Tab ${String(i)}`,
  children: `Body ${String(i)}`,
}));

afterEach(() => {
  vi.restoreAllMocks();
});

/** A row 300 px wide holding nine 90 px tabs: the first three are in view. */
function overflowing() {
  vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(900);
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, 'scrollLeft', 'get').mockReturnValue(0);
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
    this: HTMLElement,
  ) {
    const key = this.getAttribute('data-node-key');
    const left = key === null ? 0 : Number(key.slice(1)) * 100;
    const width = key === null ? 300 : 90;
    return {
      left,
      right: left + width,
      top: 0,
      bottom: 40,
      width,
      height: 40,
      x: left,
      y: 0,
    } as DOMRect;
  });
}

async function painted() {
  await act(async () => {
    await new Promise<void>((done) => {
      requestAnimationFrame(() => {
        done();
      });
    });
  });
}

describe('Tabs', () => {
  it('offers "More" outside the tab list, listing only the tabs out of view', async () => {
    overflowing();
    render(
      <AppearanceProvider initialMode="light">
        <Tabs items={items} />
      </AppearanceProvider>,
    );
    await painted();
    const more = screen.getByTestId('tabs-more');
    expect(more.closest('[role="tablist"]')).toBeNull();
    expect(more.getAttribute('aria-label')).toBe('More');
    expect(more.getAttribute('aria-haspopup')).toBe('menu');
    // The scrolling part is narrowed at its end so the button never covers a tab.
    const wrap = document.querySelector<HTMLElement>('.ant-tabs-nav-wrap');
    expect(wrap?.style.marginInlineEnd).toBe('88px');
    fireEvent.click(more);
    const listed = (await screen.findAllByRole('menuitem')).map((m) => m.textContent);
    expect(listed).toEqual(['Tab 3', 'Tab 4', 'Tab 5', 'Tab 6', 'Tab 7', 'Tab 8']);
  });

  it('choosing a tab in "More" opens it', async () => {
    overflowing();
    const scrolled = vi.fn();
    HTMLElement.prototype.scrollIntoView = scrolled;
    let selected = 't0';
    render(
      <AppearanceProvider initialMode="light">
        <Tabs
          items={items}
          onChange={(key) => {
            selected = key;
          }}
        />
      </AppearanceProvider>,
    );
    await painted();
    fireEvent.click(screen.getByTestId('tabs-more'));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Tab 7' }));
    expect(selected).toBe('t7');
    expect(scrolled).toHaveBeenCalled();
  });

  it('a language switch renames the hidden tabs in "More" (#1061 e2e)', async () => {
    overflowing();
    const view = render(
      <AppearanceProvider initialMode="light">
        <Tabs items={items} />
      </AppearanceProvider>,
    );
    await painted();
    const arabic = items.map((item, i) => ({ ...item, label: `تبويب ${String(i)}` }));
    view.rerender(
      <AppearanceProvider initialMode="light">
        <Tabs items={arabic} />
      </AppearanceProvider>,
    );
    act(() => {
      document.querySelector('.ant-tabs-nav-wrap')?.dispatchEvent(new Event('scroll'));
    });
    fireEvent.click(screen.getByTestId('tabs-more'));
    const listed = (await screen.findAllByRole('menuitem')).map((m) => m.textContent);
    expect(listed[0]).toBe('تبويب 3');
  });

  it('a row that fits has no "More"', async () => {
    render(<Tabs items={items.slice(0, 2)} />);
    await painted();
    expect(screen.queryByTestId('tabs-more')).toBeNull();
  });

  it('a pressed tab is chosen by its click without taking focus first', () => {
    overflowing();
    let selected = 't0';
    const view = render(
      <AppearanceProvider initialMode="light">
        <Tabs
          items={items}
          onChange={(key) => {
            selected = key;
          }}
        />
      </AppearanceProvider>,
    );
    const tab = view.getByRole('tab', { name: 'Tab 7' });
    // The press is cancelled (so focus, and Ant Design's scroll reset, never happen) ...
    expect(fireEvent.mouseDown(tab, { button: 0 })).toBe(false);
    // ... and the click still chooses the tab.
    fireEvent.click(tab);
    expect(selected).toBe('t7');
  });
});
