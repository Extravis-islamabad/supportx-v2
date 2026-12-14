import type { AssetState } from '@supportx/api-client';
import type { Tone } from '@supportx/ui';

/** The state chip's tone by the state's category (D-155: what needs attention stands out),
 *  the same on the list and on the record (R4-18). */
export const STATE_TONES: Record<AssetState['category'], Tone> = {
  in_stock: 'info',
  in_use: 'success',
  in_repair: 'warning',
  retired: 'default',
  disposed: 'default',
};
