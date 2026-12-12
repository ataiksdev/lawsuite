import { Skeleton } from '@/components/ui/skeleton';

/** Placeholder rows shown while a list loads, in place of a spinner. */
export function ListSkeleton({ rows = 3, label }: { rows?: number; label: string }) {
  return (
    <div className="space-y-2" role="status" aria-busy="true" aria-label={label}>
      {Array.from({ length: rows }).map((_, index) => (
        <Skeleton key={index} className="h-14 w-full" />
      ))}
    </div>
  );
}



/** Placeholder for a whole page (heading, then cards) while it loads. */
export function PageSkeleton({ label, cards = 2 }: { label: string; cards?: number }) {
  return (
    <div className="space-y-6" role="status" aria-busy="true" aria-label={label}>
      <div className="space-y-2">
        <Skeleton className="h-7 w-2/3 max-w-sm" />
        <Skeleton className="h-4 w-1/2 max-w-xs" />
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Skeleton className="h-48 w-full lg:col-span-2" />
        {cards > 1 && <Skeleton className="h-48 w-full" />}
      </div>
      <Skeleton className="h-32 w-full" />
    </div>
  );
}

/** Placeholder for a row of summary cards and a table, e.g. Finance. */
export function CardsSkeleton({ label, cards = 3 }: { label: string; cards?: number }) {
  return (
    <div className="space-y-4" role="status" aria-busy="true" aria-label={label}>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        {Array.from({ length: cards }).map((_, index) => (
          <Skeleton key={index} className="h-24 w-full" />
        ))}
      </div>
      <ListSkeleton rows={4} label={label} />
    </div>
  );
}
export default ListSkeleton;
