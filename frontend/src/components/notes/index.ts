/*
 * Notes components: embed each with one line, given an object reference `<module>:<kind>:<id>`.
 *
 *   <NotesPanel objectRef={`discovery:table:${table.id}`} />     // the thread, add/edit/pin, AI review
 *   <NotesBadge objectRef={`discovery:table:${row.id}`} />        // count for lists (batched requests)
 *   <NotesButton objectRef={`risk:activity:${a.id}`} title={…} /> // count that opens the thread in a drawer
 *   <AiNoteButton objectRef={`discovery:domain:${d.id}`} />       // "Draft an AI note"
 *   const { data } = useNoteCount(ref)                            // counts for graph nodes
 */
export { AiNoteButton, type AiNoteButtonProps } from './AiNoteButton';
export { NoteBody, type NoteBodyProps } from './NoteBody';
export { DraftBadge, NoteCard, type NoteCardProps } from './NoteCard';
export { NotesBadge, NotesButton, type NotesBadgeProps, type NotesButtonProps } from './NotesBadge';
export { NotesPanel, type NotesPanelProps } from './NotesPanel';
export {
  noteRef,
  notesKeys,
  parseNoteRef,
  useNoteCount,
  useNoteThread,
  useNotesList,
  useNotesSummary,
  useNoteTargets,
  type Note,
  type NoteCounts,
  type NotesFilters,
  type NoteTarget,
  type NoteThread,
} from './api';
export { useNoteLabels } from './labels';
