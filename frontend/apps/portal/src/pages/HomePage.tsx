import { AppstoreOutlined, BulbOutlined, ExclamationCircleOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { Alert, Card, Col, Flex, Grid as AntGrid, Input, Row, Skeleton, Typography } from 'antd';
import type { ReactNode } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';

import {
  portalKeys,
  useCatalogItemList,
  usePopularCatalogItems,
  usePortalSummary,
  useSession,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { usePersonalChannel } from '@supportx/realtime';
import {
  brandText,
  FROM_CONSOLE,
  KpiTile,
  useAppearance,
  useLabel,
  useLicence,
} from '@supportx/ui';

import { AnnouncementsList } from './announcements/AnnouncementsList';
import { ItemCard } from './catalog/cards';

// The home page's counts, refreshed live and on every catch-up (§8.3).
const SUMMARY = [...portalKeys.all, 'summary'] as const;

/** One of the three starting points (REQ-PRT-002 AC2). */
function Start({
  to,
  icon,
  title,
  hint,
  testId,
}: {
  to: string;
  icon: ReactNode;
  title: string;
  hint: string;
  testId: string;
}) {
  return (
    <Link to={to} data-testid={testId} style={{ display: 'block' }}>
      <Card size="small" hoverable style={{ height: '100%' }}>
        <Flex gap={12} align="flex-start">
          <span aria-hidden style={{ fontSize: 24 }}>
            {icon}
          </span>
          <Flex vertical gap={2}>
            <Typography.Text strong>{title}</Typography.Text>
            <Typography.Text type="secondary">{hint}</Typography.Text>
          </Flex>
        </Flex>
      </Card>
    </Link>
  );
}

/**
 * My open requests per kind and status, approvals waiting and open tasks; live on my channel.
 * With service requests licensed: their tile and the approvals tile too.
 */
function Summary({ serviceRequests }: { serviceRequests: boolean }) {
  const t = useLabel();
  const listFormat = useListFormat();
  const summary = usePortalSummary();
  const data = summary.data;
  // REQ-PRT-023: the summary's shape while it loads, so the page does not jump when it arrives.
  if (summary.isPending) {
    return (
      <Row gutter={[12, 12]} data-testid="portal-summary-loading" aria-busy="true">
        {[0, 1, 2, 3].map((n) => (
          <Col xs={12} md={6} key={n}>
            <Card size="small">
              <Skeleton active title={false} paragraph={{ rows: 2 }} />
            </Card>
          </Col>
        ))}
      </Row>
    );
  }
  if (data === undefined) return null;
  // R-04 (Haider 12-17): the console's KPI cards, each opening its list as a real link.
  // QA-1223-3: every card in a row as tall as the tallest, so a status line under one number
  // never leaves the others short.
  const card = (to: string | null, testId: string, tile: ReactNode) => (
    <Col xs={12} md={6} style={{ display: 'flex' }}>
      {to === null ? (
        <div data-testid={testId} style={{ flex: 1 }}>
          {tile}
        </div>
      ) : (
        <Link to={to} data-testid={testId} style={{ display: 'block', flex: 1 }}>
          {tile}
        </Link>
      )}
    </Col>
  );
  // G1: one card per "My requests" tab, counted as that tab lists them (open_by_type), so the
  // number on the card is the number of rows the tab it opens shows.
  const open = (kind: 'incident' | 'service_request', to: string, label: string) => {
    const rows = data.open_by_type.filter((e) => e.type === kind);
    return card(
      to,
      `portal-summary-open-${kind}`,
      <KpiTile
        fill
        wrapLabel
        label={label}
        value={rows.reduce((n, e) => n + e.count, 0)}
        hint={listFormat(rows.map((e) => `${t(`portal_status.${e.status}`)}: ${String(e.count)}`))}
      />,
    );
  };
  return (
    <section aria-labelledby="summary-heading" data-testid="portal-summary">
      <Typography.Title level={2} id="summary-heading">
        {t('portal.home.summary')}
      </Typography.Title>
      <Row gutter={[12, 12]}>
        {open('incident', '/requests', t('portal.home.open_issues'))}
        {serviceRequests &&
          open('service_request', '/service-requests', t('portal.home.open_service_requests'))}
        {/* As the menu's Approvals entry: only for someone who approves (Haider, 12-15). */}
        {serviceRequests &&
          (data.approvals > 0 || data.may_approve || data.decided_recently > 0) &&
          card(
            '/approvals',
            'portal-summary-approvals',
            <KpiTile
              fill
              wrapLabel
              label={t('portal.home.approvals')}
              value={data.approvals}
              tone={data.approvals > 0 ? 'warning' : 'default'}
            />,
          )}
        {card(
          null,
          'portal-summary-due-soon',
          <KpiTile
            fill
            wrapLabel
            label={t('portal.home.due_soon')}
            value={data.due_soon}
            tone={data.due_soon > 0 ? 'warning' : 'default'}
          />,
        )}
        {data.tasks > 0 &&
          card(
            '/tasks',
            'portal-summary-tasks',
            <KpiTile fill wrapLabel label={t('portal.home.tasks')} value={data.tasks} />,
          )}
      </Row>
    </section>
  );
}

/**
 * R-05 (Haider 12-17): the home's cards on one even grid (one, two or three across), the
 * starting points and the items alike, so no row ends with a lone card of another width.
 */
function HomeGrid({ children, testId }: { children: ReactNode[]; testId?: string }) {
  return (
    <Row gutter={[12, 12]} data-testid={testId}>
      {children.map((child, n) => (
        <Col xs={24} sm={12} lg={8} key={n}>
          {child}
        </Col>
      ))}
    </Row>
  );
}

/** Featured and most requested items (REQ-CAT-027), shown when the tenant has the catalog. */
function Items() {
  const t = useLabel();
  const featured = useCatalogItemList({ featured: true });
  const popular = usePopularCatalogItems();
  const featuredItems = (featured.data ?? []).filter((i) => i.enabled).slice(0, 6);
  const shown = new Set(featuredItems.map((i) => i.id));
  const popularItems = (popular.data ?? []).filter((i) => !shown.has(i.id));
  if (featured.isPending || popular.isPending) {
    return (
      <div data-testid="portal-items-loading" aria-busy="true">
        <Skeleton active paragraph={{ rows: 3 }} />
      </div>
    );
  }
  return (
    <>
      {featuredItems.length > 0 && (
        <section aria-labelledby="featured-heading" data-testid="portal-featured">
          <Typography.Title level={2} id="featured-heading">
            {t('portal.home.featured')}
          </Typography.Title>
          <HomeGrid>
            {featuredItems.map((item) => (
              <ItemCard key={item.id} item={item} />
            ))}
          </HomeGrid>
        </section>
      )}
      {popularItems.length > 0 && (
        <section aria-labelledby="popular-heading" data-testid="portal-popular">
          <Typography.Title level={2} id="popular-heading">
            {t('portal.home.popular')}
          </Typography.Title>
          <HomeGrid>
            {popularItems.map((item) => (
              <ItemCard key={item.id} item={item} />
            ))}
          </HomeGrid>
        </section>
      )}
    </>
  );
}

/**
 * Portal home (WP-032 D1, REQ-PRT-002): a greeting with one search box, three starting points
 * (report an issue, request something, find an answer), a live summary of my requests,
 * approvals and tasks, featured and most requested items, and the announcements live for me.
 */
export function HomePage() {
  const t = useLabel();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { locale, mode, branding } = useAppearance();
  const welcome = brandText(branding, 'welcomeText', locale);
  const screens = AntGrid.useBreakpoint();
  // A phone, as the layout decides it: the short placeholder fits the narrow box (Haider 12-16).
  const phone = screens.md === false && (screens.xs === true || screens.sm === true);
  const session = useSession().data;
  const licence = useLicence();
  const catalog = licence.has('service_request');
  const [params] = useSearchParams();
  const fromConsole = `from=${params.get('from') ?? ''}` === FROM_CONSOLE;
  // Anything about my records or approvals: the counts follow within a second (AC1).
  usePersonalChannel(
    (event) => {
      if (event.covered === true) return; // the hook refreshed the counts already (§8.3)
      void queryClient.invalidateQueries({ queryKey: SUMMARY });
    },
    { covers: [SUMMARY] },
  );
  return (
    <>
      {fromConsole && (
        // Sent here from the console, which is for the service desk (D-129, QA10).
        <Alert
          type="info"
          showIcon
          closable
          message={t('portal.from_console')}
          style={{ marginBottom: 16 }}
          data-testid="portal-from-console"
        />
      )}
      {/* Welcome band in the brand gradient; white text on it reaches 4.97:1 at its lightest
          (branding.md). High contrast shows plain black on white instead. */}
      <section
        data-testid="portal-welcome"
        style={{
          borderRadius: 12,
          padding: '28px 32px',
          marginBottom: 32,
          ...(mode === 'high_contrast'
            ? { border: '2px solid #000000' }
            : {
                backgroundImage: `linear-gradient(90deg, ${branding.gradient[0]}, ${branding.gradient[1]})`,
                color: '#ffffff',
              }),
        }}
      >
        <Typography.Title level={1} style={{ color: 'inherit', marginTop: 0 }}>
          {t('home.title', { name: session?.user.display_name ?? '' })}
        </Typography.Title>
        {/* The tenant's welcome text only (WP-017, REQ-PRT-016). Haider 12-16: no portal name in
            the banner; the header already names the portal. */}
        {welcome !== undefined && (
          <Typography.Paragraph
            style={{ color: 'inherit', marginBottom: 0, fontSize: 16, whiteSpace: 'pre-line' }}
          >
            {welcome}
          </Typography.Paragraph>
        )}
        <Input.Search
          size="large"
          enterButton
          allowClear
          placeholder={t(phone ? 'portal.search.placeholder_phone' : 'portal.search.placeholder')}
          aria-label={t('portal.search.label')}
          data-testid="portal-home-search"
          style={{ marginTop: 16, maxWidth: 640 }}
          onSearch={(value) => {
            const text = value.trim();
            if (text !== '') void navigate(`/search?q=${encodeURIComponent(text)}`);
          }}
        />
      </section>
      <div style={{ marginBottom: 32 }}>
        <HomeGrid>
          {[
            <Start
              key="report"
              to="/requests/new"
              icon={<ExclamationCircleOutlined />}
              title={t('portal.home.report')}
              hint={t('portal.home.report_hint')}
              testId="portal-start-report"
            />,
            ...(catalog
              ? [
                  <Start
                    key="request"
                    to="/catalog"
                    icon={<AppstoreOutlined />}
                    title={t('portal.home.request')}
                    hint={t('portal.home.request_hint')}
                    testId="portal-start-request"
                  />,
                ]
              : []),
            <Start
              key="answer"
              to="/search"
              icon={<BulbOutlined />}
              title={t('portal.home.answer')}
              hint={t('portal.home.answer_hint')}
              testId="portal-start-answer"
            />,
          ]}
        </HomeGrid>
      </div>
      <Flex vertical gap={32} style={{ marginBottom: 32 }}>
        <Summary serviceRequests={catalog} />
        {catalog && <Items />}
      </Flex>
      <AnnouncementsList level={2} />
    </>
  );
}
