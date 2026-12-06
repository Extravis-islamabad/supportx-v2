import { Flex, Tag } from 'antd';

import type { AccessResource } from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { useLabel } from '@supportx/ui';

import { criterionText, type Choices } from './resourceAccessChoices';

/**
 * A rule's criteria as tags, "States: In use, In store" (ids named in this language). A key whose
 * names the viewer can't read shows alone.
 */
export function RuleSummary({
  resource,
  criteria,
  choices,
}: {
  resource: AccessResource;
  criteria: Record<string, unknown>;
  choices: Choices;
}) {
  const t = useLabel();
  const list = useListFormat();
  return (
    <Flex gap={4} wrap>
      {Object.entries(criteria).map(([key, value]) => {
        const text = criterionText(t, list, choices[resource][key], value);
        return (
          <Tag key={key} data-testid={`rule-criterion-${key}`}>
            {t(`resource_access_criterion.${key}`)}
            {text !== undefined && (
              <>
                : <bdi>{text}</bdi>
              </>
            )}
          </Tag>
        );
      })}
    </Flex>
  );
}
