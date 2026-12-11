import { App } from 'antd';

import { useLabel } from '@supportx/ui';

/** Close straight away, or after "Discard your changes?" when there is unsaved input. */
export function useDiscardGuard(dirty: boolean, close: () => void): () => void {
  const t = useLabel();
  const { modal } = App.useApp();
  return () => {
    if (!dirty) {
      close();
      return;
    }
    modal.confirm({
      title: t('settings.discard_title'),
      content: t('settings.discard_body'),
      okText: t('settings.discard'),
      okButtonProps: { danger: true },
      cancelText: t('settings.keep_editing'),
      onOk: close,
    });
  };
}
