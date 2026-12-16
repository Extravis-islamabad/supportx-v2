import {
  ApiError,
  readCart,
  useCheckCartLine,
  useSaveCart,
  type CartLine,
} from '@supportx/api-client';

/** At most this many items in a cart (spec 02 §limits), as the server says too. */
export const CART_MAX = 20;

/** What the form holds that a cart line can't keep: the reason's label key, or null. */
export function cartBlock(form: {
  asksForFiles: boolean;
  forSomeoneElse: boolean;
  assets: boolean;
  neededBy: boolean;
  files: boolean;
}): string | null {
  // A cart keeps no upload IDs (lane B's rules); the rest belong to one request, not an order.
  if (form.asksForFiles || form.files) return 'portal.cart.why.files';
  if (form.forSomeoneElse) return 'portal.cart.why.someone_else';
  if (form.assets) return 'portal.cart.why.assets';
  if (form.neededBy) return 'portal.cart.why.needed_by';
  return null;
}

/**
 * Put a line in the cart: checked first as submit would check it (the server leaves no trace),
 * then saved at the cart's current version; if another tab saved in between, read and try once
 * more. `replace` swaps the line at that index (Edit from the cart page).
 */
export function useAddToCart() {
  const check = useCheckCartLine();
  const save = useSaveCart();
  const add = async (line: CartLine, replace?: number): Promise<void> => {
    await check.mutateAsync(line);
    for (let attempt = 0; ; attempt += 1) {
      const cart = await readCart(); // now, not a cached copy: the version must be current
      const lines =
        replace === undefined
          ? [...cart.lines, line]
          : cart.lines.map((kept, i) => (i === replace ? line : kept));
      try {
        await save.mutateAsync({ lines, version: cart.version });
        return;
      } catch (error) {
        const stale = error instanceof ApiError && error.status === 409;
        if (!stale || attempt > 0) throw error;
      }
    }
  };
  return { add, pending: check.isPending || save.isPending };
}
