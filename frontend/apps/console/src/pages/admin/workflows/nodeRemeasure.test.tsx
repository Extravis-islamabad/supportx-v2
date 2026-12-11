import { render } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { AppearanceProvider } from '@supportx/ui';

// QA P4-09: Start drawn before the step types loaded had no output handle; when its outputs
// arrive React Flow must measure it again, or its link is never drawn. The canvas can't lay
// out in jsdom, so this checks the node asks for that.
const remeasure = vi.fn();
vi.mock('@supportx/flow', async (actual) => ({
  ...(await actual<typeof import('@supportx/flow')>()),
  Handle: ({ children }: { children?: ReactNode }) => <span>{children}</span>,
  useUpdateNodeInternals: () => remeasure,
}));

const { NodeView } = await import('./NodeView');

function node(ports: string[]) {
  const props = {
    id: 'n1',
    data: { nodeType: 'start', config: {}, ports },
    selected: false,
  } as unknown as Parameters<typeof NodeView>[0]; // only what the view reads
  return (
    <AppearanceProvider initialMode="light">
      <NodeView {...props} />
    </AppearanceProvider>
  );
}

describe('a workflow step on the canvas', () => {
  it('is measured again when its outputs arrive', () => {
    const view = render(node([]));
    remeasure.mockClear();
    view.rerender(node(['next']));
    expect(remeasure).toHaveBeenCalledWith('n1');
  });
});
