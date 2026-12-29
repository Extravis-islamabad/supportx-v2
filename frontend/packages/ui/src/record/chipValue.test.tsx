import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { renderUi } from '../test/render';
import { ChipValue } from './ChipValue';

describe('ChipValue oneLine (A-12)', () => {
  it('keeps a long site name on one line with the whole name on hover', () => {
    renderUi(
      <ChipValue icon={<span />} oneLine>
        Islamabad / headquarters
      </ChipValue>,
    );
    const value = screen.getByText('Islamabad / headquarters');
    expect(value.style.whiteSpace).toBe('nowrap');
    expect(value.style.textOverflow).toBe('ellipsis');
    expect(value.getAttribute('title')).toBe('Islamabad / headquarters');
  });

  it('a path may still wrap when not one line', () => {
    renderUi(<ChipValue icon={<span />}>Hardware › Printers › Jams</ChipValue>);
    expect(screen.getByText('Hardware › Printers › Jams').style.whiteSpace).toBe('');
  });
});
