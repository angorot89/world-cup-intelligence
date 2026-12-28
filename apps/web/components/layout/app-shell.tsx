import Link from "next/link";
import type { Route } from "next";
import type { ReactNode } from "react";

const availableNavigation = [
  { href: "/" as const, label: "Dashboard" },
  { href: "/matches" as const, label: "Matches" },
  { href: "/tournament" as const, label: "Tournament" },
  { href: "/historical" as const, label: "Historical" },
  { href: "/backtests" as const, label: "Backtests" },
  { href: "/admin" as const, label: "Administration" },
];

function DesktopNavigation() {
  return (
    <nav
      aria-label="Primary navigation"
      className="hidden items-center gap-1 lg:flex"
    >
      {availableNavigation.map((item) => (
        <Link
          key={item.href}
          href={item.href as Route}
          className="rounded-md px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}

function MobileNavigation() {
  return (
    <details className="relative lg:hidden">
      <summary className="cursor-pointer list-none rounded-md border border-border px-3 py-2 text-sm font-semibold marker:content-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        Menu
      </summary>
      <nav
        aria-label="Mobile navigation"
        className="absolute right-0 z-20 mt-2 w-64 rounded-lg border border-border bg-card p-2 shadow-lg"
      >
        {availableNavigation.map((item) => (
          <Link
            key={item.href}
            href={item.href as Route}
            className="block rounded-md px-3 py-2 text-sm font-medium hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {item.label}
          </Link>
        ))}
      </nav>
    </details>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main-content"
        className="sr-only z-50 rounded-md bg-background px-4 py-2 focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to main content
      </a>
      <header className="sticky top-0 z-10 border-b border-border/80 bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80">
        <div className="mx-auto flex h-16 w-full max-w-7xl items-center justify-between gap-6 px-4 sm:px-6 lg:px-8">
          <Link
            href="/"
            aria-label="World Cup 2026 Intelligence home"
            className="flex min-w-0 items-center gap-3 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span
              aria-hidden="true"
              className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary text-xs font-black tracking-tight text-primary-foreground"
            >
              26
            </span>
            <span className="min-w-0">
              <span className="block truncate text-sm font-bold sm:text-base">
                World Cup Intelligence
              </span>
              <span className="hidden text-xs text-muted-foreground sm:block">
                Prediction and simulation platform
              </span>
            </span>
          </Link>
          <DesktopNavigation />
          <MobileNavigation />
        </div>
      </header>
      <main
        id="main-content"
        className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6 sm:py-10 lg:px-8"
      >
        {children}
      </main>
      <footer className="border-t border-border">
        <div className="mx-auto flex w-full max-w-7xl flex-col gap-2 px-4 py-6 text-xs text-muted-foreground sm:px-6 md:flex-row md:items-center md:justify-between lg:px-8">
          <p>Model estimates are never guarantees.</p>
          <p>Verified facts and model outputs are labeled separately.</p>
        </div>
      </footer>
    </div>
  );
}
