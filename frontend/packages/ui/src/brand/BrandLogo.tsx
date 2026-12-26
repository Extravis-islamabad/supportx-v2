import { Typography } from 'antd';

import { useAppearance, useLabel } from '../appearance';
import { brandText } from './texts';
import { logoFor, type LogoVariant } from './logos';

/** The light plate behind a light-only logo on a dark surface (its own colours stay as drawn). */
const LOGO_PLATE = '#FFFFFF';

export interface BrandLogoProps {
  variant?: LogoVariant;
  /** Rendered height in CSS pixels (the files are drawn at three times the usual sizes). */
  height?: number;
  /** What it sits on: `dark` (the navigation, in every mode) always takes the white-text logo. */
  surface?: 'page' | 'dark';
}

/**
 * The product's (or, with WP-017, the tenant's) logo in the version that suits the current
 * theme: dark text on light, white text on dark, one colour in high contrast. Its accessible
 * name is the product name. Without an icon file the narrow variant shows the short name.
 */
export function BrandLogo({ variant = 'full', height = 32, surface = 'page' }: BrandLogoProps) {
  const t = useLabel();
  const { mode, branding, locale } = useAppearance();
  const onDark = surface === 'dark' || mode === 'dark';
  const src = logoFor(branding.logos, onDark ? 'dark' : mode, variant);
  // VMQA-75: a tenant that uploaded only its light logo (dark text) would vanish on the navy
  // navigation or a dark page. That logo sits on a small light plate there, so its own colours
  // read as designed; a logo with its dark variant (SupportX's own) needs none.
  const plate = variant === 'full' && onDark && branding.logos.fullOnDark === undefined;
  const name = brandText(branding, 'productName', locale);
  if (src === undefined) {
    return (
      <Typography.Text
        strong
        style={{
          fontSize: 18,
          whiteSpace: 'nowrap',
          color: surface === 'dark' ? '#FFFFFF' : undefined,
        }}
      >
        {name ?? t('product.short_name')}
      </Typography.Text>
    );
  }
  const image = (
    <img
      src={src}
      alt={name ?? t('product.name')}
      data-testid={`brand-logo-${variant}`}
      style={{ display: 'block', height, width: 'auto', maxWidth: '100%' }}
    />
  );
  if (!plate) return image;
  return (
    <span
      data-testid="brand-logo-plate"
      style={{
        display: 'inline-block',
        maxWidth: '100%',
        background: LOGO_PLATE,
        borderRadius: 6,
        padding: '3px 8px',
      }}
    >
      {image}
    </span>
  );
}
