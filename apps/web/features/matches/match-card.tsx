import { Badge } from "@world-cup/ui/components/badge";
import { Card, CardContent } from "@world-cup/ui/components/card";
import { ArrowRight, CalendarClock } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";

import type { CatalogMatch, ProductTeam } from "@/lib/api/client";
import { formatKickoff, humanize } from "@/lib/format";

function TeamLabel({
  team,
  sourceSlot,
}: {
  team: ProductTeam | null;
  sourceSlot: string | null;
}) {
  return (
    <span className={team ? "font-semibold" : "text-muted-foreground"}>
      {team?.name ?? sourceSlot ?? "Team not confirmed"}
      {team?.fifaCode ? (
        <span className="ml-2 text-xs font-normal text-muted-foreground">
          {team.fifaCode}
        </span>
      ) : null}
    </span>
  );
}

function statusVariant(
  status: string,
): "outline" | "destructive" | "success" | "warning" {
  if (status === "live") return "destructive";
  if (status === "completed") return "success";
  if (status === "postponed") return "warning";
  if (status === "cancelled") return "destructive";
  return "outline";
}

export function MatchCard({ match }: { match: CatalogMatch }) {
  return (
    <Card className="group transition-shadow hover:shadow-md">
      <CardContent className="p-5">
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-wrap gap-2">
            <Badge variant={statusVariant(match.status)}>
              {humanize(match.status)}
            </Badge>
            {match.roundLabel ? (
              <Badge variant="secondary">{match.roundLabel}</Badge>
            ) : null}
          </div>
          {match.score ? (
            <span
              className="font-bold tabular-nums"
              aria-label={`Final score ${match.score.scoreAFinal} to ${match.score.scoreBFinal}`}
            >
              {match.score.scoreAFinal}–{match.score.scoreBFinal}
              <span className="ml-1 text-[0.65rem] font-semibold tracking-wide text-muted-foreground uppercase">
                Final
              </span>
            </span>
          ) : null}
        </div>

        <div className="my-5 grid grid-cols-[1fr_auto_1fr] items-center gap-3 text-center">
          <TeamLabel team={match.teamA} sourceSlot={match.sourceSlotA} />
          <span className="text-xs font-semibold text-muted-foreground">
            vs
          </span>
          <TeamLabel team={match.teamB} sourceSlot={match.sourceSlotB} />
        </div>

        <div className="space-y-2 border-t pt-4 text-xs text-muted-foreground">
          <p className="flex items-center gap-2">
            <CalendarClock aria-hidden="true" className="size-3.5" />
            <time dateTime={match.kickoffAt}>
              {formatKickoff(match.kickoffAt)}
            </time>
          </p>
        </div>

        <div className="mt-4 flex items-center justify-between border-t pt-4">
          <span className="text-xs text-muted-foreground">
            {match.neutralVenue ? "Neutral venue" : "Designated home venue"}
          </span>
          <Link
            href={`/matches/${match.id}` as Route}
            className="inline-flex items-center gap-1 rounded-md text-sm font-semibold text-primary outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            View match
            <ArrowRight
              aria-hidden="true"
              className="size-4 transition-transform group-hover:translate-x-0.5"
            />
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}
