import { Segmented, Select, Space, Switch, Typography } from 'antd';

import type { NavLayout } from '@supportx/api-client';
import { LOCALES, type Locale } from '@supportx/labels';

import { useAppearance, useLabel } from './appearance';
import { NAV_LAYOUTS } from './shell/nav';
import { THEME_MODES, type ThemeMode } from './theme';

export interface AppearanceControlsProps {
  /** The user's navigation layout; with `onNavLayoutChange` the choice is offered (console). */
  navLayout?: NavLayout;
  onNavLayoutChange?: (layout: NavLayout) => void;
  /** Store the language with the user (QA BUG-04); without it the choice lasts this visit. */
  onLocaleChange?: (locale: Locale) => void;
  /** Store the theme with the user (WP-042); without it the choice stays in this browser. */
  onModeChange?: (mode: ThemeMode) => void;
  /** The languages the tenant offers (WP-042, REQ-ADM-052); all of them when not given. */
  languages?: readonly string[];
  /** One control per row: a narrow panel that leaves the page title visible (QA C5). */
  vertical?: boolean;
}

/** Theme mode, navigation layout, RTL switch and language picker. */
export function AppearanceControls({
  navLayout,
  onNavLayoutChange,
  onLocaleChange,
  onModeChange,
  languages = LOCALES,
  vertical = false,
}: AppearanceControlsProps) {
  const { mode, direction, locale, setMode, setDirection, setLocale } = useAppearance();
  const t = useLabel();
  // In the menu's narrow popover the label goes above its control, so the longest choices
  // ("Compact side bar", "شريط جانبي مضغوط") fit without running past its edge (QA 12-12).
  const group = vertical ? ({ direction: 'vertical', size: 4 } as const) : {};

  return (
    <Space
      size={vertical ? 'middle' : 'large'}
      direction={vertical ? 'vertical' : 'horizontal'}
      wrap={!vertical}
      data-testid="appearance-controls"
    >
      {navLayout !== undefined && onNavLayoutChange !== undefined && (
        <Space {...group}>
          <Typography.Text id="appearance-navigation-label">
            {t('appearance.navigation')}
          </Typography.Text>
          <Segmented
            aria-labelledby="appearance-navigation-label"
            data-testid="nav-layout"
            value={navLayout}
            onChange={onNavLayoutChange}
            options={NAV_LAYOUTS.map((value) => ({ value, label: t(`nav_layout.${value}`) }))}
          />
        </Space>
      )}
      <Space {...group}>
        <Typography.Text id="appearance-theme-label">{t('appearance.theme')}</Typography.Text>
        <Segmented
          aria-labelledby="appearance-theme-label"
          value={mode}
          onChange={(next: ThemeMode) => {
            setMode(next);
            onModeChange?.(next);
          }}
          options={THEME_MODES.map((value) => ({ value, label: t(`appearance.theme.${value}`) }))}
        />
      </Space>
      <Space>
        <Typography.Text>{t('appearance.right_to_left')}</Typography.Text>
        <Switch
          aria-label={t('appearance.right_to_left')}
          checked={direction === 'rtl'}
          onChange={(checked) => {
            setDirection(checked ? 'rtl' : 'ltr');
          }}
        />
      </Space>
      <Select
        aria-label={t('appearance.language')}
        data-testid="language-select"
        value={locale}
        onChange={(next: Locale) => {
          setLocale(next);
          onLocaleChange?.(next);
        }}
        options={LOCALES.filter((value) => value === locale || languages.includes(value)).map(
          (value) => ({ value, label: t(`locale.${value}`) }),
        )}
        style={{ minWidth: 120 }}
      />
    </Space>
  );
}
