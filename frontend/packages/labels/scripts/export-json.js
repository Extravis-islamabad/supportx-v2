/**
 * Writes the label dictionary as JSON for the backend (D-100 D7, ADR-034): exports, report
 * emails and notifications render the same labels as the UI, never a copy of their own.
 *
 *   node packages/labels/scripts/export-json.js <output.json>
 *
 * Plain JavaScript; Node's built-in type stripping loads the TypeScript resources it imports.
 * The JSON is generated, never committed (D-127): `make generated-backend` writes it.
 */
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { pathToFileURL } from 'node:url';

import { SEMANTIC_TOKENS } from '../../ui/src/tokens/semantic.ts';

import { ar } from '../src/resources/ar.ts';
import { en } from '../src/resources/en.ts';
import { ur } from '../src/resources/ur.ts';

/** @returns {Record<string, Record<string, string>>} */
export function dictionary() {
  /** @param {Record<string, string | undefined>} resource */
  const sorted = (resource) =>
    Object.fromEntries(
      Object.entries(resource)
        .filter((entry) => entry[1] !== undefined)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)),
    );
  return { en: sorted(en), ar: sorted(ar), ur: sorted(ur) };
}

// Writes only when run as a script (an import, as by the test, never writes).
const target = process.argv[2];
if (target && process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  writeFileSync(target, `${JSON.stringify(dictionary(), null, 1)}\n`, 'utf8');
  // VMQA-55: the design system's semantic colours, beside the labels, for the PDF reports, with
  // the SupportX primary from the brand's one source (a report header's colour when a tenant's
  // Branding sets none; #1090 follow-up).
  const palette = JSON.parse(
    readFileSync(new URL('../../ui/src/brand/palette.json', import.meta.url), 'utf8'),
  );
  writeFileSync(
    join(dirname(target), 'tokens.json'),
    `${JSON.stringify({ ...SEMANTIC_TOKENS, brand: palette.primary }, null, 1)}\n`,
    'utf8',
  );
}
