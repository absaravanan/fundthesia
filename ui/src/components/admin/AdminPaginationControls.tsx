import { ChevronLeft, ChevronRight } from 'lucide-react';

export function AdminPaginationControls({
  page,
  totalPages,
  totalCount,
  pageSize,
  itemLabel = 'items',
  onPageChange,
}: {
  page: number;
  totalPages: number;
  totalCount: number;
  pageSize: number;
  itemLabel?: string;
  onPageChange: (page: number) => void;
}) {
  if (totalCount === 0 || totalPages <= 1) {
    return null;
  }

  const rangeStart = (page - 1) * pageSize + 1;
  const rangeEnd = Math.min(totalCount, page * pageSize);

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-3">
      <div className="text-[12px] text-[var(--alias-text---icons-tertiary)]">
        Showing {rangeStart}-{rangeEnd} of {totalCount} {itemLabel}
      </div>
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => onPageChange(Math.max(1, page - 1))}
          disabled={page <= 1}
          className="inline-flex items-center gap-1 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-1.5 text-[12px] font-medium transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronLeft className="size-4" />
          Prev
        </button>
        <span className="min-w-[92px] text-center text-[12px] text-[var(--alias-text---icons-tertiary)]">
          Page {page} of {totalPages}
        </span>
        <button
          type="button"
          onClick={() => onPageChange(Math.min(totalPages, page + 1))}
          disabled={page >= totalPages}
          className="inline-flex items-center gap-1 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-1.5 text-[12px] font-medium transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:cursor-not-allowed disabled:opacity-40"
        >
          Next
          <ChevronRight className="size-4" />
        </button>
      </div>
    </div>
  );
}
