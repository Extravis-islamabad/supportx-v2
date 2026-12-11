import { ThunderboltOutlined, UnorderedListOutlined } from '@ant-design/icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Flex, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  releaseKeys,
  stagedPanelQuery,
  useReleaseSettings,
  useReleases,
  type ReleaseListItem,
  type StageMove,
} from '@supportx/api-client';
import { refreshQueries, useListChannel, useRecordChannel } from '@supportx/realtime';
import {
  ListPage,
  PageHeader,
  StageBoard,
  ToneTag,
  reportError,
  usePageCrumbs,
  useLabel,
  type BoardCard,
} from '@supportx/ui';

import { StatusTag } from '../incidents/tags';
import { EMERGENCY_PATH, RELEASE_STAGES, stageName } from './labels';
import { MoveDialog } from './MoveDialog';

interface ReleaseCard extends BoardCard {
  release: ReleaseListItem;
}

/**
 * Releases by stage (REQ-REL-056): the open releases in their stage's column, live. Dropping a
 * card on a stage runs the move the release offers into that stage, through its own move dialog
 * (with what the move asks for); a stage it may not reach from where it is, or not by you, is
 * refused in words and the card stays (AC1). Other viewers see a card move when the move is made
 * (the type's list channel, AC2).
 */
export function ReleaseBoardPage() {
  const t = useLabel();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const settings = useReleaseSettings();
  const list = useReleases({ view: 'open' });
  // Only which release and which move: BoardMove reads the move from the live panel.
  const [moving, setMoving] = useState<{ id: string; move: StageMove }>();
  usePageCrumbs([
    { label: t('nav.releases'), path: '/releases' },
    { label: t('releases.board.title') },
  ]);
  useListChannel(
    'releases',
    (m) => {
      if (m.covered !== true) {
        void queryClient.invalidateQueries({ queryKey: [...releaseKeys.all, 'list'] });
      }
    },
    { covers: [[...releaseKeys.all, 'list']] },
  );
  useEffect(() => {
    if (list.error) reportError(list.error);
  }, [list.error]);
  const cards: ReleaseCard[] = (list.data?.items ?? []).map((release) => ({
    id: release.id,
    column: release.stage ?? RELEASE_STAGES[0] ?? 'submission',
    name: release.display_id,
    release,
  }));
  const onMove = async (card: ReleaseCard, stage: string): Promise<string | null> => {
    // The moves this release offers now, fetched fresh: never a stale button.
    const panel = await queryClient.query({
      ...stagedPanelQuery('releases', card.id),
      staleTime: 0,
    });
    const into = panel.moves.filter((m) => m.to_stage === stage);
    const allowed = into.find((m) => m.allowed);
    if (allowed === undefined) {
      const reason = into[0]?.reason;
      return reason
        ? t(`action_reason.${reason}`)
        : // Says what comes first (QA P5-09: "from where it is" did not say Testing must pass).
          t('releases.board.no_move', {
            stage: stageName(t, stage),
            current: stageName(t, card.column),
          });
    }
    setMoving({ id: card.id, move: allowed });
    return null;
  };
  return (
    <ListPage
      testId="releases-board"
      header={
        <PageHeader
          title={t('releases.board.title')}
          testId="releases-board-header"
          extra={
            <Button
              icon={<UnorderedListOutlined />}
              onClick={() => void navigate('/releases')}
              data-testid="releases-board-list"
            >
              {t('releases.board.list')}
            </Button>
          }
        />
      }
    >
      <StageBoard<ReleaseCard>
        label={t('releases.board.title')}
        testId="release-board"
        columns={RELEASE_STAGES.map((stage) => ({ key: stage, title: stageName(t, stage) }))}
        cards={cards}
        onMove={onMove}
        renderCard={(card) => (
          <Flex vertical gap={4}>
            <Flex gap={6} align="center" wrap>
              <Link to={`/releases/${card.id}`} data-testid={`release-board-link-${card.name}`}>
                <strong dir="ltr">{card.name}</strong>
              </Link>
              {card.release.stage_path === EMERGENCY_PATH && (
                <ToneTag tone="error" icon={<ThunderboltOutlined />}>
                  {t('releases.emergency')}
                </ToneTag>
              )}
            </Flex>
            <Typography.Text ellipsis={{ tooltip: card.release.subject }}>
              <bdi dir="auto">{card.release.subject}</bdi>
            </Typography.Text>
            <StatusTag status={card.release.status} catalogue={settings.data} />
          </Flex>
        )}
      />
      {moving && (
        <BoardMove
          id={moving.id}
          dropped={moving.move}
          onClose={() => {
            setMoving(undefined);
          }}
        />
      )}
    </ListPage>
  );
}

/**
 * The dropped card's move dialog, kept live: the move and the version come from the release's
 * panel (just fetched by the drop, then refreshed on its record channel), never a snapshot, so
 * a plan written or a field filled elsewhere reaches the open dialog. A move that is no longer
 * offered closes it.
 */
function BoardMove({
  id,
  dropped,
  onClose,
}: {
  id: string;
  dropped: StageMove;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const panel = useQuery(stagedPanelQuery('releases', id));
  const liveKeys = [releaseKeys.detail(id)];
  useRecordChannel(
    'wi',
    id,
    (m) => {
      if (m.covered === true) return;
      for (const key of liveKeys) refreshQueries(queryClient, key);
    },
    { covers: liveKeys },
  );
  const move = panel.data?.moves.find((m) => m.to_status === dropped.to_status && m.allowed);
  // A move no longer offered, or a panel that failed to load: close rather than stay blank.
  const gone = panel.isError || (panel.data !== undefined && move === undefined);
  useEffect(() => {
    if (gone) onClose();
  }, [gone, onClose]);
  if (panel.data === undefined || move === undefined) return null;
  return <MoveDialog releaseId={id} version={panel.data.version} move={move} onClose={onClose} />;
}
