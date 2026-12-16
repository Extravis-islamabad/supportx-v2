import {
  ConfigProvider,
  App as AntApp,
  Alert,
  Button,
  Flex,
  Form,
  Input,
  InputNumber,
  Skeleton,
  Typography,
} from 'antd';
import { useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';

import {
  ApiError,
  useCatalogItem,
  usePortalRequestAgain,
  useRaiseServiceRequest,
  useSession,
} from '@supportx/api-client';
import { answersToSend, asFormRules, ruledItemForm, withRuleValues } from '@supportx/forms';
import {
  DateTimeField,
  FormFooter,
  SPACE,
  ItemQuestions,
  RichTextView,
  lengthLimit,
  markHandled,
  reportError,
  requesterQuestions,
  sentAnswers,
  startingAnswers,
  textIn,
  useAppearance,
  useDateTime,
  useLabel,
  type QuestionValue,
  useLicence,
} from '@supportx/ui';

import { AttachFiles } from '../requests/attachFiles';
import { useFilesToAttach } from '../requests/useFilesToAttach';
import { ForWhom } from '../requests/ForWhom';
import { FormCard } from '../FormCard';
import { deliveryText } from './delivery';
import { ReviewStep, type ReviewLine } from './ReviewStep';
import { estimateOf, moneyText, periodText, priceText } from './price';
import { FORM_COLUMN } from '../formColumn';
import { AssetsField } from '../requests/AssetsField';
import { PreviewLocked } from '../../preview/PreviewLocked';

const SUBJECT_MAX = 250;

/**
 * Request one catalog item in the portal (WP-031; REQ-SR-001..003): its summary, then its
 * description first (self-service before the form, D-138), then the questions meant for the
 * requester, for themselves or someone they may raise for. The new request opens at once.
 * One Idempotency-Key per form, so a double tap never makes two.
 */

/** The calendar day ("2026-12-18") an instant falls on in a zone, for `formatDay`. */
function dayIn(iso: string, zone: string): string {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: zone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date(iso));
}

/** An SLA short enough that the hour matters: minutes, or hours under a day. */
function underADay(target: { amount: number; unit: string } | null | undefined): boolean {
  if (target == null) return false;
  if (target.unit === 'minutes') return target.amount < 24 * 60;
  return target.unit === 'hours' && target.amount < 24;
}

export function CatalogItemPage() {
  const t = useLabel();
  const { locale, intlLocale } = useAppearance();
  const { message, modal } = AntApp.useApp();
  const navigate = useNavigate();
  const { id } = useParams();
  const session = useSession().data;
  const loaded = useCatalogItem(id);
  const raise = useRaiseServiceRequest();
  const files = useFilesToAttach();
  const [assetIds, setAssetIds] = useState<string[]>([]);
  // Cancel asks before throwing away what was typed or chosen (QA 12-13 P-09). Read from the
  // form's own state when Cancel is clicked (`edited`, below), never set from the input event:
  // R5-UX-44, a capture handler setting state as the first key went in made React drop that
  // keystroke in a real browser (the field read "otepad++"; a paste was lost entirely).
  const cancel = () => {
    if (!edited()) {
      void navigate('/catalog');
      return;
    }
    modal.confirm({
      title: t('settings.discard_title'),
      content: t('settings.discard_body'),
      okText: t('settings.discard'),
      okButtonProps: { danger: true, 'data-testid': 'portal-cat-discard' },
      cancelText: t('settings.keep_editing'),
      onOk: () => void navigate('/catalog'),
    });
  };
  const licence = useLicence();
  const hasAssets = licence.has('assets');
  const { format, formatDay, zone } = useDateTime();
  // "Request again" (WP-047a S1; REQ-SR-016): ?again=<request id> fills the form from it.
  const [search] = useSearchParams();
  const again = usePortalRequestAgain(search.get('again'));
  const [quantity, setQuantity] = useState<number | null>(null);
  const [neededBy, setNeededBy] = useState<string | null>(null);
  const [key] = useState(() => crypto.randomUUID());
  const item = loaded.data;
  const questions = useMemo(() => requesterQuestions(item?.questions ?? []), [item]);
  const [answers, setAnswers] = useState<Record<string, QuestionValue> | null>(null);
  const [subject, setSubject] = useState<string | null>(null);
  const [onBehalf, setOnBehalf] = useState<string | null>(null);
  const [onBehalfName, setOnBehalfName] = useState<string | null>(null);
  const [problems, setProblems] = useState<Record<string, string>>({});
  // G6 (the coordinator's portal review): Send first shows "Check your request"; the form stays
  // filled behind it. Back returns the focus to Send and says so to screen readers.
  const [reviewing, setReviewing] = useState(false);
  const [backAgain, setBackAgain] = useState(false);
  const sendButton = useRef<HTMLButtonElement>(null);
  // What the person changed from the form as it opened: an answer, the title, for whom, the
  // quantity, needed-by, assets or files. A picker's own search text is never in this state, so
  // typing there alone is not an edit (as before).
  function edited(): boolean {
    return (
      answers !== null ||
      subject !== null ||
      onBehalf !== null ||
      quantity !== null ||
      neededBy !== null ||
      assetIds.length > 0 ||
      files.files.length > 0
    );
  }

  if (loaded.isLoading) return <Skeleton active />;
  if (item === undefined || session == null) {
    return (
      <Flex vertical gap={12}>
        <Link to="/catalog">{t('portal.catalog.back')}</Link>
        <Alert type="warning" showIcon message={t('errors.catalog_item_not_found')} />
      </Flex>
    );
  }
  const earlier = again.data?.available === true ? again.data.answers : {};
  // The earlier answers are the requester's own, fitted by the server to the form as it is now.
  const shown = answers ?? {
    ...startingAnswers(questions),
    ...(earlier as Record<string, QuestionValue>),
  };
  const name = textIn(item.names, locale);
  // An item with a subject template fills the subject from the answers when none is typed.
  const templated = item.subject_template != null && item.subject_template !== '';
  const typed = subject ?? (templated ? '' : name);
  // REQ-SR-014 (Professional): the server refuses it without the catalogue feature too.
  const asksQuantity = item.max_quantity != null && licence.has('catalog');
  const expectedAt = item.expected_delivery?.at ?? null;
  const neededEarlier = neededBy !== null && expectedAt !== null && neededBy < expectedAt;
  const description = textIn(item.descriptions, locale);
  // WP-047b S2a (REQ-CAT-011): the item's form rules decide what is shown and required, live;
  // the server enforces the same rules and refuses answers to hidden questions.
  const ruled = ruledItemForm(
    questions,
    (item.form_sections ?? []).map((s) => s.key),
    asFormRules(item.form_rules ?? []),
    shown,
    asksQuantity ? (quantity ?? 1) : null,
  );
  const missing = questions.filter((q) => {
    const value = withRuleValues(ruled, shown)[q.key];
    return (
      ruled.required.has(q.key) &&
      (value == null || value === '' || (Array.isArray(value) && value.length === 0))
    );
  });
  const ready = (templated || typed.trim() !== '') && missing.length === 0;
  // What is still missing, said beside the disabled button (Haider, 2026-11-10).
  const why =
    !templated && typed.trim() === ''
      ? t('requests.why.subject')
      : missing.length > 0
        ? t('requests.why.answers')
        : null;
  // What is included: the steps a requester may see; and who approves it first.
  const included = item.plan
    .filter((step) => !step.internal)
    .map((step) => textIn(step.title, locale))
    .filter((title) => title !== '');
  const delivery = deliveryText(t, item.expected_delivery);
  // WP-047b S1 (REQ-CAT-020, D-184): shown only when the tenant shows prices (the server says).
  const price = priceText(t, item, intlLocale);
  const estimate = estimateOf(item, shown, asksQuantity ? (quantity ?? 1) : null);
  // The approval path as the item gives it to requesters (the server's data, never guessed):
  // nothing when the tenant hides approvals from them (REQ-SR-024 AC3).
  const approval = !item.requesters_see_approval
    ? null
    : item.approval === null || item.approval.approvers.length === 0
      ? t('portal.catalog.no_approval')
      : item.approval.approvers.some((a) => a.kind === 'requested_for_manager')
        ? t('portal.catalog.manager_approves')
        : t('portal.catalog.someone_approves');
  const estimateWords =
    estimate === null
      ? null
      : periodText(
          t,
          moneyText(estimate.toFixed(2), item.currency, intlLocale) ?? '',
          item.price_period,
        );
  const facts: ReviewLine[] = [
    ...(asksQuantity
      ? [{ key: 'quantity', label: t('portal.catalog.quantity'), value: String(quantity ?? 1) }]
      : []),
    ...(item.asks_needed_by && neededBy !== null
      ? [{ key: 'needed-by', label: t('portal.catalog.needed_by'), value: format(neededBy) }]
      : []),
    ...(estimateWords !== null
      ? [{ key: 'estimate', label: t('work_item.field.estimated_cost'), value: estimateWords }]
      : []),
    ...(approval !== null
      ? [{ key: 'approval', label: t('portal.catalog.review.approval'), value: approval }]
      : []),
    ...(delivery !== null
      ? [{ key: 'delivery', label: t('portal.catalog.review.delivery'), value: delivery }]
      : []),
  ];

  // An item without the key (published before 0274) reviews, as before (lane A).
  const reviews = item.review_step;
  // One idempotency key for the filled form (`key`): back and send again never makes two.
  const send = () => {
    setProblems({});
    raise.mutate(
      {
        key,
        body: {
          ...(typed.trim() !== '' ? { subject: typed.trim() } : {}),
          ...(asksQuantity ? { quantity: quantity ?? 1 } : {}),
          ...(item.asks_needed_by && neededBy !== null ? { needed_by: neededBy } : {}),
          requester_id: session.user.id,
          catalog_item_id: item.id,
          answers: answersToSend(ruled, sentAnswers(shown)),
          confirm_lose_access: false,
          ...(onBehalf !== null ? { on_behalf_of_id: onBehalf } : {}),
          ...(assetIds.length > 0 ? { asset_ids: assetIds } : {}),
        },
      },
      {
        onSuccess: (made) => {
          void message.success(t('portal.catalog.sent', { id: made.display_id }));
          // The files go to the new request, then what happens next (WP-032 D4, D5).
          void files
            .attach(made.id)
            .then(() => navigate(`/service-requests/${made.id}?submitted=1`, { replace: true }));
        },
        onError: (error) => {
          if (error instanceof ApiError && error.status === 422) {
            markHandled(error);
            setReviewing(false); // the problems are shown on the form, beside their fields
            setProblems(
              Object.fromEntries(
                error.fieldErrors.map((f) => [
                  f.field.replace(/^body\.answers\./, ''),
                  t(f.message_key, f.params ?? {}),
                ]),
              ),
            );
            return;
          }
          reportError(error);
        },
      },
    );
  };

  return (
    <Flex vertical gap={16} style={FORM_COLUMN}>
      <Link to="/catalog">{t('portal.catalog.back')}</Link>
      <Flex vertical gap={4}>
        <Typography.Title level={1} style={{ margin: 0 }}>
          {name}
        </Typography.Title>
        <Typography.Text type="secondary">{textIn(item.summaries, locale)}</Typography.Text>
        {price !== null && (
          <Typography.Text strong data-testid="portal-cat-price">
            {price}
          </Typography.Text>
        )}
      </Flex>
      {description !== '' && (
        <section aria-label={t('portal.catalog.about')} data-testid="portal-cat-description">
          <RichTextView html={description} />
        </section>
      )}
      {(included.length > 0 || approval !== null || delivery !== null) && (
        <FormCard testId="portal-cat-context">
          {included.length > 0 && (
            <div data-testid="portal-cat-included">
              <Typography.Text strong>{t('requests.context.included')}</Typography.Text>
              <ul style={{ marginTop: 4, marginBottom: approval === null ? 0 : 12 }}>
                {included.map((title) => (
                  <li key={title}>
                    <bdi dir="auto">{title}</bdi>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {approval !== null && (
            <Typography.Paragraph style={{ margin: 0 }} data-testid="portal-cat-approval">
              {approval}
            </Typography.Paragraph>
          )}
          {/* One delivery line (the coordinator's review): the expected date when the SLA gives
              one, with its time only for an SLA under a day; else how long it usually takes. */}
          {expectedAt !== null && (
            <Typography.Paragraph style={{ margin: 0 }} data-testid="portal-cat-expected">
              {t('portal.catalog.expected_on', {
                date: underADay(item.expected_delivery)
                  ? format(expectedAt)
                  : formatDay(dayIn(expectedAt, zone)),
              })}
            </Typography.Paragraph>
          )}
          {expectedAt === null && delivery !== null && (
            <Typography.Paragraph
              style={{ margin: approval === null ? 0 : '8px 0 0' }}
              data-testid="portal-cat-delivery"
            >
              {delivery}
            </Typography.Paragraph>
          )}
        </FormCard>
      )}
      {again.data?.available === false && again.data.reason != null && (
        <Alert
          type="warning"
          showIcon
          message={t(`errors.${again.data.reason}`)}
          data-testid="portal-cat-again-unavailable"
        />
      )}
      {again.data?.available === true && again.data.dropped.length > 0 && (
        <Alert
          type="info"
          showIcon
          message={t('portal.catalog.again_dropped', { count: again.data.dropped.length })}
          data-testid="portal-cat-again-dropped"
        />
      )}
      {/* Says where the person is when the step changes (the heading takes the focus). */}
      <div aria-live="polite" className="sx-visually-hidden" data-testid="portal-cat-announce">
        {reviewing
          ? t('portal.catalog.review.title')
          : backAgain
            ? t('portal.catalog.review.back_announce')
            : ''}
      </div>
      {reviewing && (
        <ReviewStep
          forWhom={
            onBehalf === null
              ? t('portal.report.for_me')
              : (onBehalfName ?? t('portal.report.for_someone_else'))
          }
          title={typed.trim() !== '' ? typed.trim() : null}
          questions={questions.filter((q) => ruled.shown.has(q.key))}
          answers={withRuleValues(ruled, shown)}
          locale={locale}
          files={files.files.map((f) => f.name)}
          facts={facts}
          sending={raise.isPending || files.sending}
          onBack={() => {
            setReviewing(false);
            setBackAgain(true);
            // Back on the form, at the button that opened the review.
            window.setTimeout(() => sendButton.current?.focus(), 0);
          }}
          onSend={send}
        />
      )}
      <div style={reviewing ? { display: 'none' } : undefined}>
        <FormCard testId="portal-cat-form">
          <div style={{ display: 'contents' }}>
            <Form
              layout="vertical"
              requiredMark
              onFinish={() => {
                if (!ready) return;
                // D-237: a very simple item may skip "Check your request" (its own setting; on
                // unless the admin turned it off). The server checks the request the same way.
                if (!reviews) {
                  send();
                  return;
                }
                setBackAgain(false);
                setReviewing(true);
              }}
            >
              <Form.Item label={t('portal.report.for_whom')}>
                <ForWhom value={onBehalf} onChange={setOnBehalf} onName={setOnBehalfName} />
              </Form.Item>
              {/* G6: an item that names its requests from the answers makes the title optional and
                says so, rather than a required field whose placeholder said it was filled in. */}
              <Form.Item
                label={t(templated ? 'portal.request.subject_optional' : 'portal.request.subject')}
                htmlFor="portal-cat-subject"
                required={!templated}
                extra={templated ? t('portal.catalog.subject_from_answers_hint') : undefined}
              >
                <Input
                  id="portal-cat-subject"
                  size="large"
                  value={typed}
                  count={lengthLimit(SUBJECT_MAX)}
                  onChange={(event) => {
                    setSubject(event.target.value);
                  }}
                  data-testid="portal-cat-subject"
                />
              </Form.Item>
              {/* The questions' inputs at the subject's size (QA 12-14 R4-11). */}
              <ConfigProvider componentSize="large">
                <ItemQuestions
                  questions={questions}
                  sections={item.form_sections ?? []}
                  shown={ruled.shown}
                  required={ruled.required}
                  answers={withRuleValues(ruled, shown)}
                  onChange={(qKey, value) => {
                    setAnswers({ ...shown, [qKey]: value });
                  }}
                  problems={problems}
                  locale={locale}
                  forUser={onBehalf}
                  testId="portal-cat-questions"
                />
              </ConfigProvider>
              {asksQuantity && (
                <Form.Item
                  label={t('portal.catalog.quantity')}
                  htmlFor="portal-cat-quantity"
                  extra={t('portal.catalog.quantity_max', { max: item.max_quantity ?? 1 })}
                  validateStatus={problems['body.quantity'] !== undefined ? 'error' : undefined}
                  help={problems['body.quantity']}
                >
                  <InputNumber
                    id="portal-cat-quantity"
                    min={1}
                    max={item.max_quantity ?? 1}
                    precision={0}
                    value={quantity ?? 1}
                    onChange={(value) => {
                      setQuantity(value);
                    }}
                    data-testid="portal-cat-quantity"
                  />
                </Form.Item>
              )}
              {estimate !== null && (
                <Typography.Text data-testid="portal-cat-estimate">
                  {t('portal.catalog.estimate', {
                    amount: periodText(
                      t,
                      moneyText(estimate.toFixed(2), item.currency, intlLocale) ?? '',
                      item.price_period,
                    ),
                  })}
                </Typography.Text>
              )}
              {item.asks_needed_by && (
                <Form.Item
                  label={t('portal.catalog.needed_by')}
                  htmlFor="portal-cat-needed-by"
                  validateStatus={neededEarlier ? 'warning' : undefined}
                  help={neededEarlier ? t('portal.catalog.needed_earlier') : undefined}
                >
                  <DateTimeField
                    id="portal-cat-needed-by"
                    value={neededBy}
                    onChange={setNeededBy}
                    testId="portal-cat-needed-by"
                  />
                </Form.Item>
              )}
              {/* REQ-AST-025: the assets it is about, the person's own only (AC1). */}
              {hasAssets && (
                <Form.Item label={t('work_item.field.asset_ids')} htmlFor="portal-cat-assets">
                  <AssetsField
                    id="portal-cat-assets"
                    value={assetIds}
                    onChange={setAssetIds}
                    forUser={onBehalf}
                    testId="portal-cat-assets"
                  />
                </Form.Item>
              )}
              <Form.Item label={t('portal.report.files')}>
                <AttachFiles
                  files={files.files}
                  keep={files.keep}
                  remove={files.remove}
                  testId="portal-cat"
                />
              </Form.Item>
              {/* Template B's footer (D-147, Haider 2026-11-10): Cancel, then the request. */}
              <FormFooter
                testId="portal-cat-footer"
                inset={SPACE.sm}
                notice={
                  why === null ? undefined : (
                    <Typography.Text
                      type="secondary"
                      id="portal-cat-why"
                      data-testid="portal-cat-why"
                    >
                      {why}
                    </Typography.Text>
                  )
                }
                cancel={
                  <Button size="large" onClick={cancel} data-testid="portal-cat-cancel">
                    {t('actions.cancel')}
                  </Button>
                }
                primary={
                  <PreviewLocked>
                    <Button
                      type="primary"
                      size="large"
                      htmlType="submit"
                      ref={sendButton}
                      disabled={!ready}
                      loading={raise.isPending || files.sending}
                      aria-describedby={why === null ? undefined : 'portal-cat-why'}
                      data-testid="portal-cat-send"
                    >
                      {reviews ? t('portal.catalog.review.open') : t('portal.catalog.send')}
                    </Button>
                  </PreviewLocked>
                }
              />
            </Form>
          </div>
        </FormCard>
      </div>
    </Flex>
  );
}
