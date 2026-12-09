import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { AppearanceProvider } from '../AppearanceProvider';
import { SectionNav } from './SectionNav';

// QA P4-10: at 390 px the links wrap to a second line, and that line was not underlined, as
// the rule was the nav's own bottom border. Each link now carries it.
describe('section links', () => {
  it('each carry the rule, so every line is underlined', () => {
    const { getAllByRole } = render(
      <AppearanceProvider initialMode="light">
        <SectionNav
          label="Automation"
          active="triggers"
          onNavigate={() => undefined}
          items={['business-rules', 'triggers', 'routing'].map((key) => ({
            key,
            label: key,
            path: `/${key}`,
          }))}
        />
      </AppearanceProvider>,
    );
    for (const link of getAllByRole('link')) {
      expect(link.style.borderBottomStyle).toBe('solid');
      expect(link.style.borderBottomColor).not.toBe('transparent');
    }
  });
});
