import * as React from 'react';

import { cn } from './utils';

function Textarea({ className, ...props }: React.ComponentProps<'textarea'>) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        'resize-none border-border bg-card placeholder:text-muted-foreground focus-visible:border-foreground/30 focus-visible:ring-ring/40 aria-invalid:ring-destructive/30 aria-invalid:border-destructive flex field-sizing-content min-h-16 w-full rounded-lg border px-3 py-2 text-sm shadow-[0_1px_2px_0_rgba(0,0,0,0.02)] transition-[color,background-color,border-color,box-shadow] outline-none hover:border-border/80 focus-visible:ring-[2px] disabled:cursor-not-allowed disabled:opacity-50',
        className,
      )}
      {...props}
    />
  );
}

export { Textarea };
