import { Button, Form, Input, Tag, Typography } from 'antd';
import { useState, type ReactNode } from 'react';
import { useNavigate, useSearchParams } from 'react-router';

import {
  ApiError,
  useCatalogCategories,
  useCatalogItem,
  useCatalogItems,
  useKnownAsset,
  useKnownUser,
  useRaiseServiceRequest,
  useSession,
} from '@supportx/api-client';
import { answersToSend, asFormRules, ruledItemForm, withRuleValues } from '@supportx/forms';
import {
  FormPage,
  FormSection,
  lengthLimit,
  LibraryPage,
  PageHeader,
  ItemQuestions,
  markHandled,
  reportError,
  requesterQuestions,
  RichTextView,
  sentAnswers,
  startingAnswers,
  textIn,
  useAppearance,
  useLabel,
  type LibraryGroup,
  type LibraryItem,
  type QuestionValue,
  useLicence,
} from '@supportx/ui';

import { useFormKey } from '../formKey';
import { UserPicker } from '../incidents/pickers';
import { pickedOf } from '../assets/raise';
import { KnownCiLine } from '../../KnownCiLine';
import { useRaisedFromCi } from '../../raisedFromCi';
import { AssetPickerField } from '../incidents/RecordAssets';
import { plainText } from '../incidents/writingText';
import { CatalogCards } from './CatalogCards';
import { deliveryText, itemName } from './items';

const SUBJECT_MAX = 250;

/**
 * Raise a service request from the catalog (WP-030, REQ-SR-010): search the items the technician
 * may raise (technician-only items included), then the item's form with the requester picked.
 * The item decides the status, priority and group on the server; one Idempotency-Key per form.
 */
export function NewRequestPage() {
  const t = useLabel();
  const { locale } = useAppearance();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const items = useCatalogItems();
  // An item from the address is used only once the catalogue lists it for this person: an
  // unknown or not-allowed one leaves the library open, with no message (REQ-AST-045).
  const asked = params.get('item') ?? undefined;
  const itemId = items.data?.some((i) => i.id === asked) === true ? asked : undefined;
  const categories = useCatalogCategories();
  const item = useCatalogItem(itemId);
  const me = useSession().data?.user.id ?? null;
  const raise = useRaiseServiceRequest();
  const { key, done } = useFormKey('new-request'); // QA-2026-11-11 F-01: kept across a remount
  const [search, setSearch] = useState('');
  const [subject, setSubject] = useState('');
  // Raised from an asset (REQ-AST-045): `?asset=` and `?requester=` (its holder) fill the form
  // once each is known to exist for this person; an unknown one leaves its field as it was.
  const [pickedAssets, setAssetIds] = useState<string[] | null>(null);
  const hasAssets = useLicence().has('assets');
  // Raised from a CI (lane B's Raise menu): `?ci=` links it, once it is known to exist for this
  // person and the plan has the CMDB; else nothing is linked, quietly. The server checks again.
  const knownCi = useRaisedFromCi(params.get('ci'));
  const [pickedRequester, setRequester] = useState<string | null | undefined>(undefined);
  // Why the person it is for may not have it, from the server (QA P4-05).
  const [requesterProblem, setRequesterProblem] = useState<string | null>(null);
  const knownAsset = useKnownAsset(params.get('asset'), hasAssets);
  const knownRequester = useKnownUser(params.get('requester'));
  const knownPicked = knownAsset.data === undefined ? [] : [pickedOf(knownAsset.data)];
  const assetIds = pickedAssets ?? (knownAsset.data === undefined ? [] : [knownAsset.data.id]);
  const requester =
    pickedRequester !== undefined ? pickedRequester : (knownRequester.data?.id ?? me);
  const [answers, setAnswers] = useState<Record<string, QuestionValue> | null>(null);

  if (itemId === undefined || item.data === undefined) {
    // The library template (D-147 template D, QA10-P1-11): a search, then a tab per category
    // with each item's description; only what can be raised now (published service items).
    const raisable = (items.data ?? []).filter(
      (i) => i.status === 'published' && i.kind === 'service',
    );
    // What the library's search reads: the name, summary and description's words (QA10V-01).
    const searchTextOf = (i: (typeof raisable)[number]): string =>
      `${itemName(i, locale)} ${textIn(i.summaries, locale)} ${plainText(textIn(i.descriptions, locale))}`;
    const row = (i: (typeof raisable)[number]): LibraryItem => ({
      key: i.id,
      testId: `sr-row-${i.id}`,
      title: (
        <Button
          type="link"
          style={{ padding: 0 }}
          onClick={() => {
            setParams({ item: i.id });
          }}
          data-testid={`sr-item-${i.id}`}
        >
          {itemName(i, locale)}
        </Button>
      ),
      // The description is rich text: a list shows its words, never its markup (QA10V-01).
      searchText: searchTextOf(i),
      description: plainText(textIn(i.descriptions, locale)) || undefined,
      tags:
        i.audience === 'technicians' ? (
          <Tag>{t('catalog_item_audience.technicians')}</Tag>
        ) : undefined,
    });
    const tops = (categories.data ?? []).filter((c) => c.parent_id === null && c.enabled);
    const under = (top: string): Set<string> => {
      const ids = new Set([top]);
      for (let grew = true; grew;) {
        grew = false;
        for (const c of categories.data ?? []) {
          if (c.parent_id !== null && ids.has(c.parent_id) && !ids.has(c.id)) {
            ids.add(c.id);
            grew = true;
          }
        }
      }
      return ids;
    };
    // Each item in one tab only, its own category's first (lane C's #315 review): "All" then
    // lists it once.
    const home = new Map<string, string>();
    for (const i of raisable) {
      const top = [i.category_id, ...i.extra_category_ids]
        .map((id) => tops.find((c) => id !== null && under(c.id).has(id)))
        .find((c) => c !== undefined);
      if (top !== undefined) home.set(i.id, top.id);
    }
    // The rows stay the library's (its search and tab counts read them); each tab shows them as
    // cards with the item's icon and summary (QA 12-13 R2-7), filtered by the same search text.
    const needle = search.trim().toLocaleLowerCase();
    const cards = (members: typeof raisable, empty: ReactNode) => (
      <CatalogCards
        items={members.filter(
          (i) => needle === '' || searchTextOf(i).toLocaleLowerCase().includes(needle),
        )}
        onPick={(id) => {
          setParams({ item: id });
        }}
        empty={needle === '' ? empty : t('layout.library_no_match')}
      />
    );
    const groups: LibraryGroup[] = tops.map((c) => {
      const members = raisable.filter((i) => home.get(i.id) === c.id);
      return {
        key: c.id,
        label: textIn(c.names, locale),
        items: members.map(row),
        content: cards(members, t('requests.catalog_empty_category')),
      };
    });
    const placed = new Set(groups.flatMap((g) => g.items.map((i) => i.key)));
    const others = raisable.filter((i) => !placed.has(i.id));
    if (others.length > 0 || groups.length === 0) {
      groups.push({
        key: 'other',
        label: t('requests.catalog_other'),
        items: others.map(row),
        content: cards(others, t('layout.library_empty')),
      });
    }
    return (
      <LibraryPage
        testId="sr-catalog"
        header={
          <PageHeader
            title={t('requests.new')}
            back={{ label: t('nav.requests'), onClick: () => void navigate('/requests') }}
          />
        }
        groups={groups}
        search={search}
        onSearch={setSearch}
        searchLabel={t('requests.search_catalog')}
        loading={items.isLoading || categories.isLoading}
      />
    );
  }

  const chosen = item.data;
  // The questions the requester answers (a technician raises it as them, WP-031 plan D6).
  const questions = requesterQuestions(chosen.questions);
  const shown = answers ?? startingAnswers(questions);
  // WP-047b S2a (REQ-CAT-011): the item's form rules, live; the server enforces the same.
  const ruled = ruledItemForm(
    questions,
    (chosen.form_sections ?? []).map((s) => s.key),
    asFormRules(chosen.form_rules ?? []),
    shown,
    null,
  );
  const missing = questions.some((q) => {
    const value = withRuleValues(ruled, shown)[q.key];
    return (
      ruled.required.has(q.key) &&
      (value == null || value === '' || (Array.isArray(value) && value.length === 0))
    );
  });
  // An item with a subject template: left empty, the server builds it from the answers
  // (QA P4-04; work_items' _subject_from_item), so the subject is not needed here.
  const templated = (chosen.subject_template ?? '').trim() !== '';
  const subjectNeeded = subject.trim() === '' && !templated;
  const ready = !subjectNeeded && requester !== null && !missing;
  // What is still missing, said beside the disabled Raise (Haider, 2026-11-10).
  const why = subjectNeeded
    ? t('requests.why.subject')
    : requester === null
      ? t('requests.why.requester')
      : missing
        ? t('requests.why.answers')
        : null;
  const description = textIn(chosen.descriptions, locale);
  // What is included: the fulfilment steps a requester may see (internal ones stay inside).
  const included = chosen.plan
    .filter((step) => !step.internal)
    .map((step) => textIn(step.title, locale))
    .filter((title) => title !== '');
  const approval =
    chosen.approval === null || chosen.approval.approvers.length === 0
      ? null
      : chosen.approval.approvers.some((a) => a.kind === 'requested_for_manager')
        ? t('requests.context.manager_approves')
        : t('requests.context.someone_approves');
  const delivery = deliveryText(t, chosen.expected_delivery);
  const onBehalf = requester !== null && requester !== me;
  const send = () => {
    if (!ready) return;
    raise
      .mutateAsync({
        key,
        body: {
          // Left out when empty: the item's template then makes it (QA P4-04).
          ...(subject.trim() === '' ? {} : { subject: subject.trim() }),
          requester_id: requester,
          catalog_item_id: chosen.id,
          answers: answersToSend(ruled, sentAnswers(shown)),
          confirm_lose_access: false,
          ...(assetIds.length > 0 ? { asset_ids: assetIds } : {}),
          ...(knownCi === undefined ? {} : { ci_ids: [knownCi.id] }),
        },
      })
      .then(
        (made) => {
          done(`/requests/${made.id}`, { replace: true });
        },
        (error: unknown) => {
          // The person it is for may not request this item (REQ-CAT-015 AC2): said at
          // Requested for, not as a bare "some fields need your attention" (QA P4-05).
          const forPerson =
            error instanceof ApiError
              ? error.fieldErrors.find((f) =>
                  ['for_person', 'requester_id'].includes(f.field.replace(/^body\./, '')),
                )
              : undefined;
          if (forPerson !== undefined && error instanceof ApiError) {
            markHandled(error);
            setRequesterProblem(t(forPerson.message_key, forPerson.params ?? {}));
            return;
          }
          reportError(error);
        },
      );
  };
  return (
    // Template B (D-147, Haider 2026-11-10): the item's context, the request, its questions;
    // one footer bar with Cancel before Raise, at the bottom of the window.
    <Form layout="vertical" component="div" requiredMark>
      <FormPage
        testId="sr-new"
        title={itemName(chosen, locale)}
        back={{
          label: t('requests.back_to_catalog'),
          onClick: () => {
            setParams({});
          },
        }}
        description={textIn(chosen.summaries, locale) || undefined}
        notice={
          why === null ? undefined : (
            <Typography.Text type="secondary" id="sr-send-why" data-testid="sr-send-why">
              {why}
            </Typography.Text>
          )
        }
        cancel={
          <Button onClick={() => void navigate('/requests')} data-testid="sr-cancel">
            {t('actions.cancel')}
          </Button>
        }
        primary={
          <Button
            type="primary"
            disabled={!ready}
            loading={raise.isPending}
            onClick={send}
            aria-describedby={why === null ? undefined : 'sr-send-why'}
            data-testid="sr-send"
          >
            {t('requests.send')}
          </Button>
        }
      >
        {(description !== '' || included.length > 0 || approval !== null || delivery !== null) && (
          <FormSection title={t('requests.context.title')} testId="sr-context">
            {description !== '' && (
              <div data-testid="sr-context-description">
                <RichTextView html={description} />
              </div>
            )}
            {included.length > 0 && (
              <div data-testid="sr-context-included">
                <Typography.Text strong>{t('requests.context.included')}</Typography.Text>
                <ul style={{ marginTop: 4 }}>
                  {included.map((title) => (
                    <li key={title}>
                      <bdi dir="auto">{title}</bdi>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {approval !== null && (
              <Typography.Paragraph data-testid="sr-context-approval">
                {approval}
              </Typography.Paragraph>
            )}
            {delivery !== null && (
              <Typography.Paragraph data-testid="sr-context-delivery">
                {delivery}
              </Typography.Paragraph>
            )}
          </FormSection>
        )}
        <FormSection title={t('requests.section.request')} testId="sr-section-request">
          <Form.Item
            label={t('work_item.field.subject')}
            htmlFor="sr-subject"
            required={!templated}
            extra={templated ? t('requests.subject_from_answers') : undefined}
          >
            <Input
              id="sr-subject"
              value={subject}
              count={lengthLimit(SUBJECT_MAX)}
              onChange={(e) => {
                setSubject(e.target.value);
              }}
              data-testid="sr-subject"
            />
          </Form.Item>
          <Form.Item
            label={t('requests.requested_for')}
            htmlFor="sr-requester"
            required
            extra={onBehalf ? t('requests.on_behalf_note') : t('requests.for_yourself_note')}
            validateStatus={requesterProblem === null ? undefined : 'error'}
            help={requesterProblem ?? undefined}
            style={{ maxWidth: 420 }}
          >
            <UserPicker
              id="sr-requester"
              value={requester}
              onChange={(next) => {
                setRequester(next);
                setRequesterProblem(null);
              }}
              testId="sr-requester"
              ariaLabel={t('requests.requested_for')}
            />
          </Form.Item>
          <KnownCiLine name={knownCi?.name} />
          {/* REQ-AST-025: the assets it is about, the person's own first. */}
          {hasAssets && (
            <Form.Item label={t('work_item.field.asset_ids')} htmlFor="sr-assets">
              <AssetPickerField
                id="sr-assets"
                value={assetIds}
                onChange={setAssetIds}
                forUser={requester}
                testId="sr-assets"
                known={knownPicked}
              />
            </Form.Item>
          )}
        </FormSection>
        {questions.length > 0 && (
          <FormSection title={t('requests.section.details')} testId="sr-section-details">
            <div style={{ maxWidth: 560 }}>
              <ItemQuestions
                questions={questions}
                sections={chosen.form_sections ?? []}
                shown={ruled.shown}
                required={ruled.required}
                answers={withRuleValues(ruled, shown)}
                onChange={(qKey, value) => {
                  setAnswers({ ...shown, [qKey]: value });
                }}
                locale={locale}
                forUser={requester}
                testId="sr-questions"
                renderPerson={({ id, value, onChange, disabled }) => (
                  <UserPicker
                    id={id}
                    value={value}
                    onChange={onChange}
                    disabled={disabled}
                    testId={id}
                    ariaLabel={
                      textIn(questions.find((q) => `sr-q-${q.key}` === id)?.label, locale) || id
                    }
                  />
                )}
              />
            </div>
          </FormSection>
        )}
      </FormPage>
    </Form>
  );
}
