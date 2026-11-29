import type { HTMLAttributes, ReactNode } from 'react';
import { cn } from './cn';

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  /** "muted" renders a greyed, dashed card for unavailable content (e.g. a module that is not ready). */
  tone?: 'default' | 'muted' | 'inset';
  as?: 'div' | 'section' | 'article';
}

export function Card({ tone = 'default', as: Tag = 'div', className, ...rest }: CardProps) {
  return (
    <Tag
      className={cn(
        'rounded-xl border',
        tone === 'default' && 'border-line bg-surface shadow-xs',
        tone === 'muted' && 'border-dashed border-line-strong bg-surface-2',
        tone === 'inset' && 'border-line bg-surface-2',
        className,
      )}
      {...rest}
    />
  );
}

export interface CardHeaderProps extends Omit<HTMLAttributes<HTMLDivElement>, 'title'> {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  icon?: ReactNode;
  /** Heading level for the title (default h3). */
  level?: 2 | 3 | 4;
}

export function CardHeader({ title, description, actions, icon, level = 3, className, children, ...rest }: CardHeaderProps) {
  const H = `h${level}` as 'h2' | 'h3' | 'h4';
  return (
    <div className={cn('flex items-start gap-3 px-5 pt-4 pb-3', className)} {...rest}>
      {icon && <div className="mt-0.5 shrink-0 text-fg-muted [&_svg]:size-[18px]">{icon}</div>}
      <div className="min-w-0 flex-1">
        {title && <H className="text-md font-semibold text-fg">{title}</H>}
        {description && <p className="mt-0.5 text-sm text-fg-muted">{description}</p>}
        {children}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

export function CardBody({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('px-5 pb-5', className)} {...rest} />;
}

export function CardFooter({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('flex items-center gap-2 border-t border-line px-5 py-3', className)} {...rest} />;
}
