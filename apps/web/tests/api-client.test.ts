import { afterEach, describe, expect, test, vi } from "vitest";

import { ApiClientError, footballApi } from "@/lib/api/client";

afterEach(() => vi.unstubAllGlobals());

describe("typed football API client", () => {
  test("accepts a contract-valid empty match page", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response(
            JSON.stringify({ items: [], total: 0, page: 1, pageSize: 24 }),
            { status: 200, headers: { "content-type": "application/json" } },
          ),
        ),
    );

    await expect(footballApi.matches({ pageSize: 24 })).resolves.toMatchObject({
      items: [],
      total: 0,
    });
  });

  test("keeps a provider final score distinct from an unavailable 90-minute score", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            items: [
              {
                id: "fixture-1",
                tournamentId: "tournament-1",
                stageId: "stage-1",
                groupId: null,
                kickoffAt: "2026-06-15T18:00:00Z",
                status: "completed",
                roundLabel: "Round of 16",
                neutralVenue: true,
                teamA: null,
                teamB: null,
                sourceSlotA: "Winner A",
                sourceSlotB: "Runner-up B",
                score: {
                  scoreAFinal: 2,
                  scoreBFinal: 1,
                  scoreA90: null,
                  scoreB90: null,
                  scoreAExtraTime: 2,
                  scoreBExtraTime: 1,
                  scoreAPenalties: null,
                  scoreBPenalties: null,
                  providerResultType: 3,
                  confirmedAt: "2026-06-15T20:30:00Z",
                },
              },
            ],
            total: 1,
            page: 1,
            pageSize: 24,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        ),
      ),
    );

    const response = await footballApi.matches({ pageSize: 24 });

    expect(response.items[0]?.score).toMatchObject({
      scoreAFinal: 2,
      scoreBFinal: 1,
      scoreA90: null,
      scoreB90: null,
      scoreAExtraTime: 2,
      scoreBExtraTime: 1,
    });
  });

  test("rejects malformed values rather than presenting them as football facts", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            items: [{ id: "fixture", winA: 4.2 }],
            total: 1,
            page: 1,
            pageSize: 24,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        ),
      ),
    );

    await expect(footballApi.matches()).rejects.toMatchObject({
      code: "api_contract_mismatch",
      status: 502,
    } satisfies Partial<ApiClientError>);
  });
});
