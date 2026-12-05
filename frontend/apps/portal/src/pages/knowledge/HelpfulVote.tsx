import { DislikeOutlined, LikeOutlined } from '@ant-design/icons';
import { Button, Card, Flex, Input, Radio, Typography } from 'antd';
import { useState } from 'react';

import {
  useKbVote,
  type KbPortalArticle,
  type KbReaderVersion,
  type KbVoteReason,
} from '@supportx/api-client';
import { FormProblem, lengthLimit, useFormProblem, useLabel } from '@supportx/ui';
import { PreviewLocked } from '../../preview/PreviewLocked';

// "Did this help?" for requesters (REQ-KB-069, WP-060 S2): one answer per reader and published
// version, which they may change. A "no" may say why; the comment never names who wrote it.

const REASONS: readonly KbVoteReason[] = [
  'steps_did_not_work',
  'out_of_date',
  'hard_to_follow',
  'not_what_i_needed',
  'other',
];
const COMMENT_MAX = 1000;

export function HelpfulVote({
  article,
  version,
}: {
  article: KbPortalArticle;
  version: KbReaderVersion;
}) {
  const t = useLabel();
  const vote = useKbVote(article.id);
  const problem = useFormProblem();
  const mine = article.my_vote?.version_id === version.id ? article.my_vote : null;
  const [changing, setChanging] = useState(false);
  const [why, setWhy] = useState(false);
  const [reason, setReason] = useState<KbVoteReason>();
  const [comment, setComment] = useState('');

  const send = (helpful: boolean) => {
    problem.clear();
    vote.mutate(
      {
        version_id: version.id,
        helpful,
        reason: helpful ? null : (reason ?? null),
        comment: helpful ? null : comment.trim() || null,
      },
      {
        onSuccess: () => {
          setChanging(false);
          setWhy(false);
        },
        onError: (error) => {
          problem.show(error);
        },
      },
    );
  };

  if (mine != null && !changing) {
    return (
      <Flex align="center" gap={8} wrap data-testid="portal-kb-voted">
        <Typography.Text type="secondary">
          {t(mine.helpful ? 'knowledge.vote.thanks_yes' : 'knowledge.vote.thanks_no')}
        </Typography.Text>
        <Button
          type="link"
          size="small"
          onClick={() => {
            setChanging(true);
          }}
        >
          {t('knowledge.vote.change')}
        </Button>
      </Flex>
    );
  }
  return (
    <Card size="small" data-testid="portal-kb-vote">
      <Flex vertical gap={12}>
        <Flex align="center" gap={8} wrap>
          <Typography.Text strong id="portal-kb-vote-question">
            {t('knowledge.vote.question')}
          </Typography.Text>
          <PreviewLocked>
            <Button
              icon={<LikeOutlined />}
              loading={vote.isPending && !why}
              onClick={() => {
                send(true);
              }}
              data-testid="portal-kb-vote-yes"
            >
              {t('knowledge.vote.yes')}
            </Button>
          </PreviewLocked>
          <PreviewLocked>
            <Button
              icon={<DislikeOutlined />}
              aria-expanded={why}
              onClick={() => {
                setWhy(true);
              }}
              data-testid="portal-kb-vote-no"
            >
              {t('knowledge.vote.no')}
            </Button>
          </PreviewLocked>
        </Flex>
        {why && (
          <Flex vertical gap={8} data-testid="portal-kb-vote-why">
            <Typography.Text id="portal-kb-vote-reason">
              {t('knowledge.vote.reason')}
            </Typography.Text>
            <Radio.Group
              aria-labelledby="portal-kb-vote-reason"
              value={reason}
              onChange={(event) => {
                setReason(event.target.value as KbVoteReason);
              }}
            >
              <Flex vertical gap={4}>
                {REASONS.map((code) => (
                  <Radio key={code} value={code}>
                    {t(`kb_vote_reason.${code}`)}
                  </Radio>
                ))}
              </Flex>
            </Radio.Group>
            <Input.TextArea
              aria-label={t('knowledge.vote.comment')}
              placeholder={t('knowledge.vote.comment')}
              value={comment}
              count={lengthLimit(COMMENT_MAX)}
              autoSize={{ minRows: 2, maxRows: 6 }}
              onChange={(event) => {
                setComment(event.target.value);
              }}
              data-testid="portal-kb-vote-comment"
            />
            <div>
              <Button
                type="primary"
                loading={vote.isPending}
                onClick={() => {
                  send(false);
                }}
                data-testid="portal-kb-vote-send"
              >
                {t('knowledge.vote.send')}
              </Button>
            </div>
          </Flex>
        )}
        <FormProblem problem={problem} />
      </Flex>
    </Card>
  );
}
