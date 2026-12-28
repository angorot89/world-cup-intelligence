import {
  Alert,
  AlertDescription,
  AlertTitle,
} from "@world-cup/ui/components/alert";
import { buttonVariants } from "@world-cup/ui/components/button";
import { cn } from "@world-cup/ui/lib/utils";
import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Access denied",
};

export default function ForbiddenPage() {
  return (
    <div className="mx-auto max-w-xl py-12">
      <Alert variant="destructive">
        <AlertTitle>Administrator access required</AlertTitle>
        <AlertDescription>
          Your authenticated account does not have permission to open this area.
        </AlertDescription>
      </Alert>
      <Link
        href="/"
        className={cn(buttonVariants({ variant: "outline" }), "mt-6")}
      >
        Return to dashboard
      </Link>
    </div>
  );
}
