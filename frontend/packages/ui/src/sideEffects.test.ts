import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

// package.json declares `"sideEffects": false` (12-22, the portal's first-load budget,
// REQ-PRT-023): the bundler may then drop any module of this package that nothing imports BY
// NAME, which took ~112 KB gzip off the portal's first load and ~118 KB off the console's. That
// is only safe while no module here works by being imported: no bare import of our own files or
// of CSS, and no code that runs at the top level of a module. This test keeps it so. Bare
// imports of OTHER packages (dayjs's locales) are fine: their own package.json decides.

const root = dirname(fileURLToPath(import.meta.url));

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === 'test' ? [] : sources(path);
    return /\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

describe('nothing in @supportx/ui depends on being imported for its side effects', () => {
  const files = sources(root);

  it('finds the sources', () => {
    expect(files.length).toBeGreaterThan(50);
  });

  it('imports none of its own files or any stylesheet bare', () => {
    const bare = files.flatMap((file) =>
      [...readFileSync(file, 'utf8').matchAll(/^import\s+['"]([^'"]+)['"];?\s*$/gm)]
        .map((m) => m[1] ?? '')
        .filter((target) => target.startsWith('.') || target.endsWith('.css'))
        .map((target) => `${relative(root, file)}: import '${target}'`),
    );
    expect(bare).toEqual([]);
  });

  it('runs no code at the top level of a module', () => {
    const calls = files.flatMap((file) =>
      readFileSync(file, 'utf8')
        .split('\n')
        .map((line, at) => ({ line, at }))
        .filter(({ line }) => /^(void |await )?[A-Za-z_$][\w$.]*\s*\(/.test(line))
        .map(({ line, at }) => `${relative(root, file)}:${String(at + 1)}: ${line.trim()}`),
    );
    expect(calls).toEqual([]);
  });
});
