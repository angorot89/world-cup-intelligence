import { buttonVariants } from "@world-cup/ui/components/button";
import { cn } from "@world-cup/ui/lib/utils";
import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-xl py-16 text-center">
      <p className="text-sm font-semibold text-primary">404</p>
      <h1 className="mt-2 text-3xl font-bold tracking-tight">Page not found</h1>
      <p className="mt-3 text-muted-foreground">
        The requested page does not exist or has not been introduced yet.
      </p>
      <Link href="/" className={cn(buttonVariants(), "mt-6")}>
        Return to dashboard
      </Link>
    </div>
  );
}
