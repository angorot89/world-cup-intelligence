import { Skeleton } from "@world-cup/ui/components/skeleton";

export default function Loading() {
  return (
    <div aria-label="Loading page" className="space-y-8">
      <div className="space-y-3">
        <Skeleton className="h-7 w-28" />
        <Skeleton className="h-10 w-full max-w-xl" />
        <Skeleton className="h-5 w-full max-w-2xl" />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Skeleton className="h-48 w-full" />
        <Skeleton className="h-48 w-full" />
      </div>
    </div>
  );
}
