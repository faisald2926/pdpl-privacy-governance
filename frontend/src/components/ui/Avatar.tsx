import { cn } from './cn';

const LETTER = /\p{L}/u;
const ARABIC = /\p{Script=Arabic}/u;

/** The first letter of the first and last words, skipping punctuation such as "(". Arabic names
 * use one letter (initials are not an Arabic convention, and joined letters read badly), and a
 * name that mixes scripts never mixes them in its initials. */
export function initials(name: string): string {
  // Array.from keeps surrogate pairs intact.
  const letters = name
    .trim()
    .split(/\s+/)
    .map((word) => Array.from(word).find((ch) => LETTER.test(ch)) ?? '')
    .filter(Boolean);
  const first = letters[0];
  if (!first) return '?';
  if (ARABIC.test(first)) return first;
  const latin = letters.filter((ch) => !ARABIC.test(ch));
  return latin.length > 1 ? first + (latin[latin.length - 1] ?? '') : first;
}

export interface AvatarProps {
  name: string;
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

const sizes = { sm: 'size-7 text-xs', md: 'size-9 text-sm', lg: 'size-12 text-lg' };

export function Avatar({ name, size = 'md', className }: AvatarProps) {
  return (
    <span
      aria-hidden
      className={cn(
        'inline-grid shrink-0 place-items-center rounded-full border border-primary-line bg-primary-soft font-semibold text-primary-strong uppercase',
        sizes[size],
        className,
      )}
    >
      {initials(name)}
    </span>
  );
}
