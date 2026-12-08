import { EditOutlined, StopOutlined } from '@ant-design/icons';
import { Alert, Button, Flex, Input, Segmented, Select, Space, Spin, Typography } from 'antd';
import { useState } from 'react';

import {
  useAiOutcome,
  useAiSettings,
  useStreamedWriting,
  type WritingAnswer,
  type WritingRequest,
} from '@supportx/api-client';
import {
  AiNotice,
  describeError,
  Drawer,
  lengthLimit,
  ToneTag,
  useAccess,
  useLabel,
} from '@supportx/ui';

import { asParagraphs, plainText } from './writingText';

// Writing help in the reply and note editors (WP-038, REQ-INC-136): a draft from an
// instruction, or the text already typed improved. The answer opens in a review panel where it
// can be edited, then Insert, Replace or Discard; nothing is ever sent from here (REQ-AI-044).
// Shown while either feature is on. What the person did is recorded (REQ-AI-034): a draft put
// in the editor is settled when the reply is sent (`onUsed`, draftOutcome.ts), a discarded one
// at once, and one left in a closed panel as "ignored".

const STYLES = ['correct', 'shorter', 'longer', 'formal', 'friendly', 'translate'] as const;
const LANGUAGES = ['en', 'ar', 'ur'] as const;
type Mode = WritingRequest['mode'];
type Style = (typeof STYLES)[number];
type Language = (typeof LANGUAGES)[number];

export function WritingHelp({
  recordId,
  kind,
  html,
  insert,
  replace,
  onUsed,
}: {
  recordId: string;
  kind: WritingRequest['kind'];
  /** The editor's current content (improve mode works on it). */
  html: string;
  insert: (html: string) => void;
  replace: (html: string) => void;
  /** The draft went into the editor: its call and the model's own text, settled on send. */
  onUsed: (callId: string, text: string) => void;
}) {
  const t = useLabel();
  const settings = useAiSettings(true, true);
  // AI access per role (REQ-AI-028): only for a role given "use writing help", live as roles change.
  const { can } = useAccess();
  const on = (code: string) =>
    can('ai.use_writing') && settings.data?.features.find((f) => f.code === code)?.enabled === true;
  const draftOn = on('reply_draft');
  const improveOn = on('text_improve');
  const [open, setOpen] = useState(false);
  // The person's pick, else drafting when it is on (the settings may still be loading at first).
  const [picked, setPicked] = useState<Mode | null>(null);
  const mode: Mode = picked ?? (draftOn ? 'draft' : 'improve');
  const [instruction, setInstruction] = useState('');
  const [style, setStyle] = useState<Style>('correct');
  const [language, setLanguage] = useState<Language | undefined>(undefined);
  const [answer, setAnswer] = useState<WritingAnswer | null>(null);
  // The answer as the person edits it in the review area (REQ-AI-044 AC2).
  const [edited, setEdited] = useState('');
  const help = useStreamedWriting('incident', recordId);
  const outcome = useAiOutcome();
  if (!draftOn && !improveOn) return null;
  const current = plainText(html);
  const shown = (next: WritingAnswer | null) => {
    setAnswer(next);
    setEdited(next?.text ?? '');
  };
  const use = (into: (html: string) => void) => {
    if (answer === null) return;
    into(asParagraphs(edited));
    onUsed(answer.call_id, answer.text);
    shown(null);
    setOpen(false);
  };
  const close = () => {
    // Closed with an answer still waiting: neither used nor discarded (REQ-AI-034 AC3).
    if (answer !== null) outcome.mutate({ callId: answer.call_id, outcome: 'ignored' });
    shown(null);
    setOpen(false);
  };
  // Streamed (AI-quality PR 2): the words appear as the model writes them, with Stop; the review
  // buttons come only with a complete answer (a stopped one offers nothing to insert).
  const ask = () => {
    shown(null);
    void help
      .start(
        mode === 'draft'
          ? { mode, kind, instruction, language }
          : {
              mode,
              kind,
              text: current,
              style,
              language: style === 'translate' ? language : undefined,
            },
      )
      .then(shown);
  };
  const failure =
    help.error === null || help.error === 'ai_stopped'
      ? null
      : typeof help.error === 'string'
        ? t(`errors.${help.error}`)
        : describeError(help.error, t).title;
  const ready =
    mode === 'draft'
      ? instruction.trim() !== ''
      : current !== '' && (style !== 'translate' || language !== undefined);
  return (
    <>
      <Button
        size="small"
        type="text"
        icon={<EditOutlined />}
        onMouseDown={(event) => {
          event.preventDefault(); // keep the editor's caret for Insert
        }}
        onClick={() => {
          setOpen(true);
        }}
        data-testid="writing-help-open"
      >
        {t('ai.writing.button')}
      </Button>
      <Drawer
        open={open}
        onClose={close}
        title={t('ai.writing.title')}
        width={480}
        destroyOnHidden
        data-testid="writing-help"
      >
        <Flex vertical gap={12}>
          {draftOn && improveOn && (
            <Segmented
              block
              value={mode}
              onChange={(value) => {
                setPicked(value);
                shown(null);
              }}
              options={(['draft', 'improve'] as const).map((value) => ({
                value,
                label: t(`ai_writing_mode.${value}`),
              }))}
              data-testid="writing-help-mode"
            />
          )}
          {mode === 'draft' ? (
            <Input.TextArea
              value={instruction}
              onChange={(event) => {
                setInstruction(event.target.value);
              }}
              autoSize={{ minRows: 3, maxRows: 8 }}
              count={lengthLimit(1000)}
              placeholder={t('ai.writing.instruction_placeholder')}
              aria-label={t('ai.writing.instruction')}
              dir="auto"
              data-testid="writing-help-instruction"
            />
          ) : (
            <>
              {current === '' && (
                <Alert type="info" showIcon message={t('ai.writing.type_first')} />
              )}
              <Select
                value={style}
                onChange={setStyle}
                options={STYLES.map((value) => ({ value, label: t(`ai_writing_style.${value}`) }))}
                aria-label={t('ai.writing.style')}
                data-testid="writing-help-style"
              />
            </>
          )}
          {(mode === 'draft' || style === 'translate') && (
            <Select
              allowClear={mode === 'draft'}
              value={language}
              onChange={setLanguage}
              placeholder={t('ai.writing.language')}
              options={LANGUAGES.map((value) => ({ value, label: t(`locale.${value}`) }))}
              aria-label={t('ai.writing.language')}
              data-testid="writing-help-language"
            />
          )}
          {help.running ? (
            <Button icon={<StopOutlined />} onClick={help.stop} data-testid="writing-help-stop">
              {t('ai.stop')}
            </Button>
          ) : (
            <Button type="primary" disabled={!ready} onClick={ask} data-testid="writing-help-ask">
              {t('ai.writing.ask')}
            </Button>
          )}
          {failure !== null && <Alert type="error" showIcon message={failure} />}
          {help.running && (
            <Flex vertical gap={8} data-testid="writing-help-streaming">
              <AiNotice />
              {help.waiting ? (
                <Flex align="center" gap={8}>
                  <Spin size="small" aria-label={t('ai.in_progress')} />
                  <Typography.Text type="secondary">{t('ai.in_progress')}</Typography.Text>
                </Flex>
              ) : (
                <Typography.Paragraph
                  dir="auto"
                  aria-live="polite"
                  style={{ whiteSpace: 'pre-line', marginBottom: 0 }}
                >
                  {help.text}
                </Typography.Paragraph>
              )}
            </Flex>
          )}
          {answer !== null && (
            <Flex vertical gap={8} data-testid="writing-help-answer">
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {/* REQ-AI-013: where the model that suggested it runs, when the answer says. */}
                {answer.external === null
                  ? t('ai.writing.review_unplaced', { model: answer.model })
                  : t('ai.writing.review', {
                      model: answer.model,
                      where: t(answer.external ? 'ai_settings.external' : 'ai_settings.local'),
                    })}
              </Typography.Text>
              {(answer.truncated || !answer.checked) && (
                <Flex gap={4} wrap>
                  {answer.truncated && (
                    <ToneTag tone="default" testId="writing-help-truncated">
                      {t('ai.guard.truncated')}
                    </ToneTag>
                  )}
                  {!answer.checked && (
                    <ToneTag tone="warning" testId="writing-help-not-checked">
                      {t('ai.guard.not_checked')}
                    </ToneTag>
                  )}
                </Flex>
              )}
              <AiNotice />
              {/* Edit before use (REQ-AI-044 AC2): Insert and Replace take this text. */}
              <Input.TextArea
                dir="auto"
                value={edited}
                onChange={(event) => {
                  setEdited(event.target.value);
                }}
                autoSize={{ minRows: 3, maxRows: 16 }}
                aria-label={t('ai.writing.edit')}
                data-testid="writing-help-text"
              />
              <Space wrap>
                <Button
                  type="primary"
                  onClick={() => {
                    use(insert);
                  }}
                  disabled={edited.trim() === ''}
                  data-testid="writing-help-insert"
                >
                  {t('ai.writing.insert')}
                </Button>
                <Button
                  onClick={() => {
                    use(replace);
                  }}
                  disabled={edited.trim() === ''}
                  data-testid="writing-help-replace"
                >
                  {t('ai.writing.replace')}
                </Button>
                <Button
                  onClick={() => {
                    outcome.mutate({ callId: answer.call_id, outcome: 'discarded' });
                    shown(null);
                  }}
                  data-testid="writing-help-discard"
                >
                  {t('ai.writing.discard')}
                </Button>
              </Space>
            </Flex>
          )}
        </Flex>
      </Drawer>
    </>
  );
}
