import { render } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { describe, expect, it } from 'vitest';

import { Drawer } from './Drawer';

function panel(direction: 'ltr' | 'rtl', placement?: 'left' | 'right' | 'top' | 'bottom') {
  render(
    <ConfigProvider direction={direction}>
      <Drawer open placement={placement} title="Panel">
        body
      </Drawer>
    </ConfigProvider>,
  );
  const root = document.querySelector('.ant-drawer');
  return ['left', 'right', 'top', 'bottom'].find((side) =>
    root?.classList.contains(`ant-drawer-${side}`),
  );
}

describe('Drawer (coordinator, 2026-11-13)', () => {
  it('opens at the end of the reading direction: right in English, left in Arabic', () => {
    expect(panel('ltr')).toBe('right');
    document.body.innerHTML = '';
    expect(panel('rtl')).toBe('left');
  });

  it('keeps a placement given on purpose', () => {
    expect(panel('rtl', 'right')).toBe('right');
    document.body.innerHTML = '';
    expect(panel('ltr', 'bottom')).toBe('bottom');
  });
});

describe('Drawer footer (lane B, #970 QA)', () => {
  function footer(styles?: { footer?: { padding?: string } }) {
    render(
      <Drawer open title="Panel" footer={<button type="button">Save</button>} styles={styles}>
        body
      </Drawer>,
    );
    return document.querySelector<HTMLElement>('.ant-drawer-footer');
  }

  it('gives every drawer a roomier footer so Save never sits on the edge', () => {
    expect(footer()?.style.padding).toBe('12px 24px');
  });

  it("keeps a caller's own footer style", () => {
    expect(footer({ footer: { padding: '4px' } })?.style.padding).toBe('4px');
  });
});
