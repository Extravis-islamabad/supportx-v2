import { Button, Flex, Result, Spin, Typography } from 'antd';
import { useEffect, type ReactNode } from 'react';

import {
  loginUrl,
  sessionRefusalCode,
  setClientApp,
  setPreferredTimeZone,
  useIdentityGuard,
  useSession,
  type App,
  type MeResponse,
} from '@supportx/api-client';
import { label, LOCALES, type Locale } from '@supportx/labels';

import { useAppearance, useLabel } from './appearance';
import { ReauthDialog } from './reauth/ReauthDialog';
import { BrandedPage, BrandLogo } from './brand';
import { IdleWatcher } from './IdleWatcher';
import { rememberLocale } from './themeMode';

const CONSOLE_REQUESTER_ONLY = 'console_requester_only';
/** The portal home's query when the console sent a requester there (it says why). */
export const FROM_CONSOLE = 'from=console';

export interface SessionGateProps {
  app: App;
  children: (session: MeResponse) => ReactNode;
  /** Replaceable for tests; defaults to a real browser navigation. */
  navigate?: (url: string) => void;
}

function isLocale(value: string): value is Locale {
  return (LOCALES as readonly string[]).includes(value);
}

const defaultNavigate = (url: string): void => {
  window.location.assign(url);
};

/** `?auth_error=<code>` set by the BFF when a browser login failed (e.g. no organization). */
function loginErrorCode(): string | null {
  const code = new URLSearchParams(window.location.search).get('auth_error');
  return code !== null && /^[a-z_]{1,64}$/.test(code) ? code : null;
}

/**
 * Renders its children only for a logged-in user. Without a session the browser goes to the
 * BFF login (which sends it to Keycloak and back to the same page). The UI language, and with
 * it the text direction, follows the user's locale from the session.
 */
export function SessionGate({ app, children, navigate = defaultNavigate }: SessionGateProps) {
  const t = useLabel();
  const { locale, setLocale } = useAppearance();
  const session = useSession();
  // Another identity took this browser's session: drop the old one's records (P1-20).
  useIdentityGuard();
  const me = session.data;
  const userLocale = me?.user.locale;
  const userZone = me?.user.time_zone ?? null;
  const loginError = loginErrorCode();

  // Every call says which app made it (history shows "UI") and in which time zone the user
  // lives ("today" in filters): the profile's zone, else the browser's.
  useEffect(() => {
    setClientApp(app);
  }, [app]);
  useEffect(() => {
    setPreferredTimeZone(userZone);
  }, [userZone]);

  useEffect(() => {
    if (session.isSuccess && me === null && loginError === null) {
      // A requester-only person on the console goes to the portal, which signs them in on
      // Keycloak's own session and says why (D-129, QA10), never to a password page.
      if (app === 'console' && sessionRefusalCode() === CONSOLE_REQUESTER_ONLY) {
        navigate(loginUrl('portal', `/?${FROM_CONSOLE}`));
        return;
      }
      const here = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      navigate(loginUrl(app, here));
    }
  }, [session.isSuccess, me, app, navigate, loginError]);

  useEffect(() => {
    if (userLocale !== undefined && isLocale(userLocale)) {
      setLocale(userLocale);
      rememberLocale(userLocale); // the next visit's loading screen is in it (V-01)
    }
    // setLocale is recreated with the appearance context; only a new user locale should apply.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional: apply once per locale
  }, [userLocale]);

  if (loginError !== null && !me) {
    // A failed login: explain it (translated) instead of bouncing straight back to Keycloak.
    return (
      <BrandedPage>
        <Result
          status="403"
          title={label(`errors.${loginError}`, locale)}
          extra={
            <Button
              type="primary"
              onClick={() => {
                navigate(loginUrl(app, '/'));
              }}
            >
              {t('auth.sign_in_again')}
            </Button>
          }
        />
      </BrandedPage>
    );
  }
  if (session.isError) {
    return (
      <BrandedPage>
        <Result
          status="warning"
          title={t('auth.session_error')}
          extra={
            <Button
              onClick={() => {
                void session.refetch();
              }}
            >
              {t('auth.retry')}
            </Button>
          }
        />
      </BrandedPage>
    );
  }
  if (me === undefined || me === null) {
    return (
      // The page's own background (the theme's), the logo, a spinner and the words under it:
      // never a grey box round them (QA 2026-11-12 V-01).
      <Flex
        vertical
        justify="center"
        align="center"
        gap={16}
        role="status"
        aria-live="polite"
        style={{ minHeight: '100vh' }}
        data-testid="session-loading"
      >
        <BrandLogo height={40} />
        <Spin />
        <Typography.Text type="secondary">
          {t(me === null ? 'auth.redirecting_to_login' : 'auth.checking_session')}
        </Typography.Text>
      </Flex>
    );
  }
  return (
    <>
      {children(me)}
      {me.idle_timeout_seconds != null && <IdleWatcher idleSeconds={me.idle_timeout_seconds} />}
      {/* A sensitive change asks for a recent sign-in (REQ-SEC-027): confirmed in a pop-up. */}
      <ReauthDialog />
    </>
  );
}
