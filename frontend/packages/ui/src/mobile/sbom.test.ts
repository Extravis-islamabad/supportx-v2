import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';
import { ZXING_CPP_COMMIT, ZXING_WASM_SHA256, ZXING_WASM_VERSION } from 'zxing-wasm/reader';

// Haider's scanner conditions (12-21), proven here so they can't drift:
// - the web image's SBOM lists what the scanner bundles: the two npm packages AND the zxing-cpp
//   engine compiled into the WebAssembly (an image scan sees neither), from
//   deploy/sbom/web-bundled.cdx.json, merged into the image's SBOM by cluster.yml;
// - the packages are pinned exactly (no ranges), and only versions at least two weeks old were
//   taken (their publish dates are in the PR: 2026-11-24 for both).

interface Component {
  name: string;
  version: string;
  purl: string;
  licenses: { license: { id: string } }[];
  hashes?: { alg: string; content: string }[];
}

const read = (relative: string): unknown =>
  JSON.parse(readFileSync(new URL(relative, import.meta.url), 'utf8'));

const bom = read('../../../../../deploy/sbom/web-bundled.cdx.json') as { components: Component[] };
const pkg = read('../../package.json') as { dependencies: Record<string, string> };
const detector = read('../../node_modules/barcode-detector/package.json') as { version: string };
const byName = new Map(bom.components.map((c) => [c.name, c]));

describe('the scanner in the SBOM', () => {
  it('pins both packages exactly, as the SBOM names them', () => {
    for (const name of ['barcode-detector', 'zxing-wasm']) {
      const pinned = pkg.dependencies[name];
      expect(pinned, name).toMatch(/^\d+\.\d+\.\d+$/); // never ^ or ~
      expect(byName.get(name)?.version, name).toBe(pinned);
      expect(byName.get(name)?.purl, name).toBe(`pkg:npm/${name}@${String(pinned)}`);
    }
  });

  it('matches what is installed: a bump without an SBOM update fails here', () => {
    expect(byName.get('barcode-detector')?.version).toBe(detector.version);
    expect(byName.get('zxing-wasm')?.version).toBe(ZXING_WASM_VERSION);
    expect(byName.get('zxing-wasm')?.hashes?.[0]).toEqual({
      alg: 'SHA-256',
      content: ZXING_WASM_SHA256,
    });
    // The C++ engine inside the WebAssembly, at the commit this zxing-wasm was built from.
    const engine = byName.get('zxing-cpp');
    expect(engine?.version).toBe(ZXING_CPP_COMMIT);
    expect(engine?.purl).toBe(`pkg:github/zxing-cpp/zxing-cpp@${ZXING_CPP_COMMIT}`);
  });

  it('names each licence', () => {
    expect(byName.get('barcode-detector')?.licenses[0]?.license.id).toBe('MIT');
    expect(byName.get('zxing-wasm')?.licenses[0]?.license.id).toBe('MIT');
    expect(byName.get('zxing-cpp')?.licenses[0]?.license.id).toBe('Apache-2.0');
  });
});
