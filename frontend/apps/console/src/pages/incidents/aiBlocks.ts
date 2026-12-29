const BULLET = /^\s*(?:[-*•]|\d+[.)])\s+/;

/** The line's first letter in capitals, in its own locale's rules (a script with no case: as is). */
function capitalised(line: string): string {
  const first = line.charAt(0);
  return first === '' ? line : first.toLocaleUpperCase() + line.slice(1);
}

export type Block = { kind: 'list'; items: string[] } | { kind: 'text'; text: string };

/** The model's plain text in blocks: runs of bullet lines become one list, the rest paragraphs. */
export function aiBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (line === '') continue;
    const last = blocks.at(-1);
    if (BULLET.test(line)) {
      const item = capitalised(line.replace(BULLET, ''));
      if (last?.kind === 'list') last.items.push(item);
      else blocks.push({ kind: 'list', items: [item] });
    } else {
      blocks.push({ kind: 'text', text: capitalised(line) });
    }
  }
  return blocks;
}
