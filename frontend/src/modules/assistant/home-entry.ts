import type { HomeEntry } from '@/app/homeEntries';
import AssistantHomeEntry from './components/HomeEntryCard';

/** The assistant answers across Discovery and Risk, so the home page shows it in the entries band. */
const entry: HomeEntry = { key: 'assistant', order: 10, span: 2, component: AssistantHomeEntry };

export default entry;
