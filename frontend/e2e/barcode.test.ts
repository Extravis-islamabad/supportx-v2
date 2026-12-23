import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  barcodeFrame,
  CODE128_PATTERNS,
  code128BModules,
  code128BValues,
} from './tests/barcode.ts';

const bits = (modules: boolean[]) => modules.map((bar) => (bar ? '1' : '0')).join('');

void test('the Code 128 table: 107 symbols, 11 modules each (the stop 13), bars even', () => {
  assert.equal(CODE128_PATTERNS.length, 107);
  CODE128_PATTERNS.forEach((pattern, value) => {
    const widths = Array.from(pattern, Number);
    const total = widths.reduce((a, b) => a + b, 0);
    assert.equal(total, value === 106 ? 13 : 11, `symbol ${String(value)}`);
    const bars = widths.filter((_, i) => i % 2 === 0).reduce((a, b) => a + b, 0);
    assert.equal(bars % 2, 0, `symbol ${String(value)} bars`);
  });
  assert.equal(new Set(CODE128_PATTERNS).size, 107, 'every symbol is different');
});

void test('"AB" encodes as worked out by hand from the published table', () => {
  // Start B 104; A = 33, B = 34; checksum (104 + 1·33 + 2·34) mod 103 = 205 mod 103 = 102.
  assert.deepEqual(code128BValues('AB'), [104, 33, 34, 102, 106]);
  assert.equal(
    bits(code128BModules('AB')),
    [
      '11010010000', // start B
      '10100011000', // A
      '10001011000', // B
      '11110101110', // checksum 102
      '1100011101011', // stop
    ].join(''),
  );
});

void test('a purchase order number reads back from its modules, checksum included', () => {
  const text = 'PO-2026-0007';
  const modules = bits(code128BModules(text));
  const symbols: number[] = [];
  for (let at = 0; at < modules.length - 13; at += 11) {
    const chunk = modules.slice(at, at + 11);
    // Run lengths of the chunk back to a width pattern, then to its value.
    const runs =
      chunk
        .match(/1+|0+/g)
        ?.map((run) => String(run.length))
        .join('') ?? '';
    symbols.push(CODE128_PATTERNS.indexOf(runs));
  }
  const [start, ...rest] = symbols;
  const check = rest.pop();
  assert.equal(start, 104);
  assert.equal(String.fromCharCode(...rest.map((v) => v + 32)), text);
  const sum = rest.reduce((total, v, i) => total + (i + 1) * v, 104);
  assert.equal(check, sum % 103);
  assert.equal(modules.slice(-13), '1100011101011');
});

void test('a frame is one 640×480 4:2:0 picture', () => {
  assert.equal(barcodeFrame('PO-2026-0007').length, 640 * 480 * 1.5);
  assert.throws(() => code128BValues('é'));
});
