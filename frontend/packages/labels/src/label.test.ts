import { afterEach, describe, expect, it, vi } from 'vitest';

import { isRtlLocale, label } from './label';

describe('label', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('returns the English label by default', () => {
    expect(label('module.incident_management')).toBe('Incident Management');
  });

  it('returns the Arabic label for ar', () => {
    expect(label('module.incident_management', 'ar')).toBe('إدارة الحوادث');
  });

  it('falls back to English when the locale lacks the key', () => {
    expect(label('module.incident_management', 'ur')).toBe('Incident Management');
  });

  it('a plural-only key with a count finds its label and warns nothing', () => {
    // Only `_one`/`_other` exist: probing the template without the count must not report it
    // missing (the polish bundle's labels nit).
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const text = label('purchase_order.receive_page.open_lines', 'en', { count: 3 });
    expect(text.replace(/[\u2066-\u2069]/g, '')).toBe('3 lines to receive');
    expect(label('purchase_order.receive_page.open_lines', 'ar', { count: 1 })).toBe(
      'بند واحد للاستلام',
    );
    expect(warn).not.toHaveBeenCalled();
  });

  it('humanizes unknown codes and warns once', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);

    expect(label('UNKNOWN_STATUS_CODE')).toBe('Unknown Status Code');
    expect(label('UNKNOWN_STATUS_CODE')).toBe('Unknown Status Code');

    expect(warn).toHaveBeenCalledTimes(1);
  });

  it('marks Arabic and Urdu as right-to-left', () => {
    expect(isRtlLocale('ar')).toBe(true);
    expect(isRtlLocale('ur')).toBe(true);
    expect(isRtlLocale('en')).toBe(false);
  });
});

describe('licence limits', () => {
  it('every limit has an Arabic and an Urdu label (shown on licence and usage screens)', async () => {
    const { en } = await import('./resources/en');
    const { ar } = await import('./resources/ar');
    const { ur } = await import('./resources/ur');
    const keys = Object.keys(en).filter((key) => key.startsWith('limit.'));
    expect(keys.length).toBeGreaterThan(0);
    for (const key of keys) {
      expect(ar[key as keyof typeof ar], key).toBeTruthy();
      expect(ur[key as keyof typeof ur], key).toBeTruthy();
    }
  });
});
