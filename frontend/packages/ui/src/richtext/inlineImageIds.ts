/**
 * File IDs of the inline images in editor HTML (to attach the drafts when saving).
 *
 * Its own module, free of the editor: the richtext barrel re-exports it, and importing it from
 * inlineImage.ts (which imports Tiptap) put the whole editor into every app's first load (the
 * portal went over its budget, REQ-PRT-023; #973's queue run, 12-16).
 */
export function inlineImageIds(html: string): string[] {
  return [...html.matchAll(/<img[^>]*\bdata-file-id="([0-9a-fA-F-]{36})"/g)].flatMap((m) =>
    m[1] === undefined ? [] : [m[1]],
  );
}
