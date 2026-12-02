import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { AiNotice } from './AiNotice';
import { renderUi } from './test/render';

describe('AiNotice (REQ-AI-047)', () => {
  it('says AI can be wrong, in English', () => {
    renderUi(<AiNotice />);
    expect(screen.getByTestId('ai-notice').textContent).toBe(
      'AI can be wrong. Check it before you rely on it.',
    );
  });

  it('in Arabic, right to left (AC1)', () => {
    renderUi(<AiNotice />, { locale: 'ar' });
    const notice = screen.getByTestId('ai-notice');
    expect(notice.textContent).toBe('قد يخطئ الذكاء الاصطناعي. تحقّق منه قبل الاعتماد عليه.');
    expect(notice.closest('[dir="rtl"]') ?? document.documentElement.dir === 'rtl').toBeTruthy();
  });

  it('in Urdu', () => {
    renderUi(<AiNotice />, { locale: 'ur' });
    expect(screen.getByTestId('ai-notice').textContent).toContain('اے آئی غلط ہو سکتا ہے');
  });
});
