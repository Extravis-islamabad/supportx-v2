import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';

/**
 * The source files in the portal's first bundle (WP-066 S2b): what `main.tsx` reaches through
 * static imports. A route's `import()` is left out (its screen brings its own labels through
 * `withLabels`); the shared packages are followed by the names imported from them, through their
 * index's re-exports, so the scan sees the shell's components and not every screen in the
 * package. Derived, so a new piece of the shell is scanned without anyone listing it (the
 * coordinator's #1067 follow-up).
 */

const FRONTEND = resolve(process.cwd(), '..', '..');
const PACKAGES = join(FRONTEND, 'packages');
const EXTENSIONS = ['.tsx', '.ts', '/index.ts', '/index.tsx'];

function sourceOf(base: string): string | null {
  if (/\.(tsx?|ts)$/.test(base) && existsSync(base)) return base;
  for (const ext of EXTENSIONS) {
    const path = base + ext;
    if (existsSync(path)) return path;
  }
  return null;
}

/** A file's source with its comments out: an import or a label key in a comment is not code. */
export function code(path: string): string {
  return readFileSync(path, 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '');
}

interface Imported {
  from: string;
  names: string[] | 'all';
}

/** The file's static imports and re-exports (never `import(...)`), with the names taken. */
function importsOf(text: string): Imported[] {
  const found: Imported[] = [];
  const statement =
    /(?:^|\n)\s*(?:import|export)\s+(type\s+)?([\s\S]*?)\s+from\s+'([^']+)'|(?:^|\n)\s*import\s+'([^']+)'/g;
  for (const match of text.matchAll(statement)) {
    if (match[4] !== undefined) {
      found.push({ from: match[4], names: 'all' });
      continue;
    }
    if (match[1] !== undefined) continue; // `import type`: nothing at run time
    const clause = match[2] ?? '';
    const from = match[3] ?? '';
    const braces = /\{([\s\S]*)\}/.exec(clause);
    if (braces === null || clause.includes('*') || /^\s*\w+\s*(,|$)/.test(clause)) {
      found.push({ from, names: 'all' }); // a default or namespace import, or `export *`
      continue;
    }
    const names = (braces[1] ?? '')
      .split(',')
      .map((part) => part.trim())
      .filter((part) => part !== '' && !part.startsWith('type '))
      .map((part) => part.split(/\s+as\s+/)[0]?.trim() ?? '');
    if (names.length > 0) found.push({ from, names });
  }
  return found;
}

/** The files of a package's index that provide these names (re-exports followed). */
function providers(index: string, names: Set<string>, seen = new Set<string>()): string[] {
  if (seen.has(index)) return [];
  seen.add(index);
  const out: string[] = [];
  for (const entry of importsOf(code(index))) {
    if (!entry.from.startsWith('.')) continue;
    const target = sourceOf(resolve(dirname(index), entry.from));
    if (target === null) continue;
    if (entry.names === 'all') {
      // `export * from './x'`: x provides whatever of the names it exports.
      if (target.endsWith('index.ts') || target.endsWith('index.tsx')) {
        out.push(...providers(target, names, seen));
      } else if ([...names].some((name) => exportsName(target, name))) {
        out.push(target);
      }
    } else if (entry.names.some((name) => names.has(name))) {
      out.push(target);
    }
  }
  return out;
}

function exportsName(path: string, name: string): boolean {
  return new RegExp(
    `export\\s+(?:async\\s+)?(?:function|const|class|let)\\s+${name}\\b|export\\s*\\{[^}]*\\b${name}\\b`,
  ).test(code(path));
}

/** Every file the portal's first bundle reaches from its entry, followed through static imports. */
export function firstBundleFiles(entry: string): string[] {
  const seen = new Set<string>();
  const queue = [entry];
  while (queue.length > 0) {
    const path = queue.pop();
    if (path === undefined || seen.has(path)) continue;
    seen.add(path);
    for (const entry of importsOf(code(path))) {
      if (entry.from.startsWith('.')) {
        const target = sourceOf(resolve(dirname(path), entry.from));
        if (target !== null) queue.push(target);
        continue;
      }
      const pkg = /^@supportx\/([a-z-]+)$/.exec(entry.from)?.[1];
      if (pkg === undefined || pkg === 'labels') continue; // the labels themselves name no screen
      const index = sourceOf(join(PACKAGES, pkg, 'src', 'index'));
      if (index === null) continue;
      if (entry.names === 'all') {
        queue.push(index);
      } else {
        queue.push(...providers(index, new Set(entry.names)));
      }
    }
  }
  return [...seen].filter((path) => !/\.test\.tsx?$/.test(path)).sort();
}
