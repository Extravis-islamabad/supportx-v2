import type { Priority } from '@supportx/api-client';
import { PRIORITY_TOKENS } from '@supportx/ui';

// The fallback colour of each priority while the tenant's own colours load (WP-020c): one map for
// priority tags and report charts, so P1 is the same red everywhere (REQ-RPT-044 AC2). The values
// are the design system's (VMQA-55), the same the server's PDF reports read.
export const PRIORITY_COLOURS: Record<Priority, string> = {
  p1: PRIORITY_TOKENS.p1.colour,
  p2: PRIORITY_TOKENS.p2.colour,
  p3: PRIORITY_TOKENS.p3.colour,
  p4: PRIORITY_TOKENS.p4.colour,
};
