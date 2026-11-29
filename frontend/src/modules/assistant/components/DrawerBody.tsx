import { useAssistantMeta } from '../api';
import { usePageContext } from '../pageContext';
import { chat } from '../store';
import { ChatPanel } from './ChatPanel';

/** The drawer's content (lazy-loaded the first time the drawer opens). */
export default function DrawerBody() {
  const meta = useAssistantMeta();
  const page = usePageContext();
  const close = () => chat.setOpen(false);
  return (
    <div className="h-full">
      <ChatPanel variant="drawer" meta={meta.data} page={page} onClose={close} onNavigate={close} />
    </div>
  );
}
