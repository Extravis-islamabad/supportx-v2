import { EnvironmentOutlined } from '@ant-design/icons';
import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { renderUi } from '../test/render';
import { ChipValue } from './ChipValue';
import { initials } from './initials';
import { LevelMeter } from './LevelMeter';
import { PersonValue } from './PersonValue';

// The record panel's field renderers (QA 12-12, Haider: "plain black text"). Each keeps the value
// as text a screen reader reads; the avatar, icon and bars are decoration.

describe('initials', () => {
  it('takes up to two, upper case', () => {
    expect(initials('sana malik')).toBe('SM');
    expect(initials('Omar  Farooq Khan')).toBe('OF');
    expect(initials('Zainab')).toBe('Z');
    expect(initials('')).toBe('');
  });
});

describe('PersonValue', () => {
  it('shows an avatar and the name, the avatar hidden from screen readers', () => {
    renderUi(<PersonValue name="Sana Malik" email="sana@example.test" testId="who" />);
    expect(screen.getByTestId('who').textContent).toBe('Sana Malik');
    const avatar = document.querySelector('.ant-avatar');
    expect(avatar?.getAttribute('aria-hidden')).toBe('true');
    expect(avatar?.textContent).toBe('SM');
  });

  it('reads nobody as the given words, with a dashed avatar', () => {
    renderUi(<PersonValue name={null} nobody="Not assigned" testId="who" />);
    expect(screen.getByTestId('who').textContent).toBe('Not assigned');
    expect(document.querySelector('[data-person="nobody"]')).not.toBeNull();
    expect(document.querySelector('.ant-avatar')?.getAttribute('aria-hidden')).toBe('true');
  });

  it('isolates a name in another script (RTL)', () => {
    renderUi(<PersonValue name="مريم سعيد" testId="who" />, { locale: 'ar' });
    expect(screen.getByTestId('who').tagName).toBe('BDI');
  });
});

describe('ChipValue', () => {
  it('shows the icon as decoration and the words as the value', () => {
    renderUi(
      <ChipValue icon={<EnvironmentOutlined />} testId="chip">
        Islamabad headquarters
      </ChipValue>,
    );
    const chip = screen.getByTestId('chip');
    expect(chip.textContent).toBe('Islamabad headquarters');
    expect(chip.querySelector('[aria-hidden="true"] .anticon')).not.toBeNull();
    expect(chip.querySelector('bdi')?.textContent).toBe('Islamabad headquarters');
  });
});

describe('LevelMeter', () => {
  it('fills as many bars as the level, out of the scale, and reads its words', () => {
    renderUi(
      <LevelMeter level={2} of={4} testId="meter">
        A team
      </LevelMeter>,
    );
    const meter = screen.getByTestId('meter');
    expect(meter.textContent).toBe('A team');
    const bars = meter.querySelectorAll('[data-filled]');
    expect(bars).toHaveLength(4);
    expect([...bars].map((b) => b.getAttribute('data-filled'))).toEqual([
      'true',
      'true',
      'false',
      'false',
    ]);
    expect(meter.querySelector('[aria-hidden="true"]')).not.toBeNull();
  });

  it('fills nothing for an unknown level (never a wrong one)', () => {
    renderUi(
      <LevelMeter level={0} of={4} testId="meter">
        Unknown value
      </LevelMeter>,
    );
    const filled = screen.getByTestId('meter').querySelectorAll('[data-filled="true"]');
    expect(filled).toHaveLength(0);
  });
});
