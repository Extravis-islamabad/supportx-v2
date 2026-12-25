import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { AiText } from './AiText';
import { aiBlocks } from './aiBlocks';

describe('AiText (A-09)', () => {
  it('turns "- " lines into one list, capitalised, and keeps other lines as paragraphs', () => {
    expect(
      aiBlocks(
        'the printer jams.\n- has tried a new tray\n- restarted it\n\nnext: call the vendor',
      ),
    ).toEqual([
      { kind: 'text', text: 'The printer jams.' },
      { kind: 'list', items: ['Has tried a new tray', 'Restarted it'] },
      { kind: 'text', text: 'Next: call the vendor' },
    ]);
  });

  it('renders real list items, never the dashes, and text only', () => {
    render(<AiText text={'- has tried <b>x</b>\n- second'} testId="t" />);
    const items = screen.getByTestId('t').querySelectorAll('li');
    expect([...items].map((li) => li.textContent)).toEqual(['Has tried <b>x</b>', 'Second']);
    expect(screen.getByTestId('t').querySelector('b')).toBeNull(); // the model's words are text
  });

  it('leaves a script with no capitals as it is', () => {
    expect(aiBlocks('- جرّب درجًا جديدًا')).toEqual([{ kind: 'list', items: ['جرّب درجًا جديدًا'] }]);
  });
});
