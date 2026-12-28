import type { ScorelineProbability } from "@world-cup/shared-types";

import { formatPercent } from "@/lib/format";

export function ScorelineMatrix({
  scorelines,
  teamA,
  teamB,
}: {
  scorelines: ScorelineProbability[];
  teamA: string;
  teamB: string;
}) {
  if (scorelines.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No scoreline distribution published.
      </p>
    );
  }
  const maxA = Math.max(...scorelines.map((item) => item.scoreA));
  const maxB = Math.max(...scorelines.map((item) => item.scoreB));
  const lookup = new Map(
    scorelines.map((item) => [
      `${item.scoreA}:${item.scoreB}`,
      item.probability,
    ]),
  );
  const peak = Math.max(...scorelines.map((item) => item.probability));

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[30rem] border-separate border-spacing-1 text-center text-xs">
        <caption className="sr-only">
          Scoreline probabilities. Rows are {teamA} goals and columns are{" "}
          {teamB} goals.
        </caption>
        <thead>
          <tr>
            <th className="p-2 text-left text-muted-foreground">
              {teamA} \ {teamB}
            </th>
            {Array.from({ length: maxB + 1 }, (_, scoreB) => (
              <th key={scoreB} className="p-2 font-semibold" scope="col">
                {scoreB}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: maxA + 1 }, (_, scoreA) => (
            <tr key={scoreA}>
              <th className="p-2 font-semibold" scope="row">
                {scoreA}
              </th>
              {Array.from({ length: maxB + 1 }, (_, scoreB) => {
                const probability = lookup.get(`${scoreA}:${scoreB}`);
                const intensity =
                  probability === undefined || peak === 0
                    ? 0
                    : probability / peak;
                return (
                  <td
                    key={scoreB}
                    className="rounded-md border p-2 tabular-nums"
                    style={{
                      backgroundColor: `color-mix(in oklab, var(--color-primary) ${Math.round(intensity * 72)}%, transparent)`,
                    }}
                  >
                    {probability === undefined
                      ? "—"
                      : formatPercent(probability, 1)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
