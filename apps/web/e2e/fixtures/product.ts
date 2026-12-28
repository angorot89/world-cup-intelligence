const observedAt = "2026-06-01T12:00:00Z";
const kickoffAt = "2026-06-15T18:00:00Z";
const hash = "a".repeat(64);

export const teamA = {
  id: "10000000-0000-4000-8000-000000000001",
  name: "Test Alpha",
  shortName: "Alpha",
  fifaCode: "TAL",
  confederation: "TEST",
};

export const teamB = {
  id: "10000000-0000-4000-8000-000000000002",
  name: "Test Bravo",
  shortName: "Bravo",
  fifaCode: "TBR",
  confederation: "TEST",
};

export const matchSummary = {
  id: "20000000-0000-4000-8000-000000000001",
  tournamentId: "30000000-0000-4000-8000-000000000001",
  stageId: "40000000-0000-4000-8000-000000000001",
  groupId: "50000000-0000-4000-8000-000000000001",
  kickoffAt,
  status: "completed",
  roundLabel: "Test group stage",
  neutralVenue: true,
  teamA,
  teamB,
  sourceSlotA: null,
  sourceSlotB: null,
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
};

export const matchDetail = {
  ...matchSummary,
  tournament: {
    id: matchSummary.tournamentId,
    name: "Test Cup",
    edition: "2026 test edition",
    status: "active",
    startAt: kickoffAt,
    endAt: "2026-07-15T18:00:00Z",
  },
  stageCode: "TEST_GROUP",
  stageName: "Test Group Stage",
  groupCode: "T",
  venueName: "Test Stadium",
  venueCity: "Test City",
};

export const prediction = {
  id: "60000000-0000-4000-8000-000000000001",
  matchId: matchSummary.id,
  dataSnapshotId: "60000000-0000-4000-8000-000000000002",
  featureSnapshotId: "60000000-0000-4000-8000-000000000003",
  modelVersionId: "60000000-0000-4000-8000-000000000004",
  leakageValidationId: "60000000-0000-4000-8000-000000000005",
  cutoffAt: observedAt,
  knowledgeMode: "strict_observed",
  seed: 2026,
  probabilities: { winA: 0.5, draw: 0.25, winB: 0.25 },
  qualifyA: null,
  qualifyB: null,
  expectedGoalsA: 1.6,
  expectedGoalsB: 1.1,
  bothTeamsScore: 0.52,
  over25: 0.48,
  cleanSheetA: 0.33,
  cleanSheetB: 0.2,
  scorelineDistribution: [
    { scoreA: 0, scoreB: 0, probability: 0.08 },
    { scoreA: 0, scoreB: 1, probability: 0.1 },
    { scoreA: 1, scoreB: 0, probability: 0.16 },
    { scoreA: 1, scoreB: 1, probability: 0.18 },
  ],
  componentOutputs: [
    {
      name: "Test Elo",
      version: "1",
      weight: 1,
      winA: 0.5,
      draw: 0.25,
      winB: 0.25,
    },
  ],
  confidence: "high",
  dataCompleteness: 0.9,
  modelDisagreement: 0.08,
  coverageGaps: [],
  explanation: "Test-only model explanation.",
  configurationSha256: hash,
  codeRevision: "test-revision",
  lockedAt: observedAt,
  createdAt: observedAt,
  publicationRevision: 1,
  publishedAt: observedAt,
};

export const matchSources = {
  matchId: matchSummary.id,
  total: 1,
  items: [
    {
      observationId: "70000000-0000-4000-8000-000000000001",
      providerKey: "test-provider",
      providerName: "Test provider fixture",
      sourceName: "Test source",
      factType: "fixture",
      publishedAt: observedAt,
      firstObservedAt: observedAt,
      fetchedAt: observedAt,
      confidence: 1,
      attribution: "TEST-ONLY",
      rawSha256: hash,
    },
  ],
};

export const lockedBacktest = {
  id: "80000000-0000-4000-8000-000000000001",
  matchId: matchSummary.id,
  prediction,
  leakageValidationId: prediction.leakageValidationId,
  cutoffAt: observedAt,
  knowledgeMode: "strict_observed",
  state: "locked",
  createdAt: observedAt,
  revealedAt: null,
};

export const backtestCandidate = {
  id: matchSummary.id,
  tournamentId: matchSummary.tournamentId,
  kickoffAt,
  roundLabel: matchSummary.roundLabel,
  teamA,
  teamB,
  predictionAvailable: true,
};

export const evaluation = {
  backtestId: lockedBacktest.id,
  officialResultId: "90000000-0000-4000-8000-000000000001",
  metrics: {
    brier: 0.375,
    logLoss: 0.693,
    rankedProbability: 0.156,
    outcome: "win_a",
    scoreA90: 2,
    scoreB90: 1,
  },
  evaluatedAt: kickoffAt,
};

export const tournamentSimulation = {
  tournamentId: matchSummary.tournamentId,
  simulationId: "a0000000-0000-4000-8000-000000000001",
  iterations: 10_000,
  seed: 2026,
  stateSnapshotSha256: hash,
  createdAt: observedAt,
  teams: [
    {
      team: teamA,
      roundOf32: 0.9,
      roundOf16: 0.7,
      quarterfinal: 0.5,
      semifinal: 0.3,
      final: 0.2,
      thirdPlace: 0.1,
      champion: 0.12,
      groupPositionProbabilities: { "1": 0.5 },
    },
    {
      team: teamB,
      roundOf32: 0.8,
      roundOf16: 0.55,
      quarterfinal: 0.35,
      semifinal: 0.2,
      final: 0.1,
      thirdPlace: 0.08,
      champion: 0.05,
      groupPositionProbabilities: { "1": 0.3 },
    },
  ],
};

export const tournamentBracket = {
  tournamentId: matchSummary.tournamentId,
  rounds: {
    "Round of 32": [
      {
        match: matchSummary,
        slots: [
          {
            side: "A",
            sourceSlot: "Test Group T winner",
            resolvedTeam: teamA,
            resolvedAt: observedAt,
          },
          {
            side: "B",
            sourceSlot: "Test runner-up",
            resolvedTeam: teamB,
            resolvedAt: observedAt,
          },
        ],
      },
    ],
  },
};

export const simulation = {
  id: "b0000000-0000-4000-8000-000000000001",
  matchId: matchSummary.id,
  tournamentId: matchSummary.tournamentId,
  predictionId: prediction.id,
  runType: "detailed",
  mode: "representative",
  seed: 2026,
  iterations: 1,
  engineVersion: "test-event-engine-1",
  status: "completed",
  scoreA: 1,
  scoreB: 0,
  events: [
    {
      id: "c0000000-0000-4000-8000-000000000001",
      sequence: 0,
      eventKey: "test-event-1",
      matchSecond: 0,
      eventType: "kickoff",
      actingTeamKey: teamA.id,
      actingPlayerKey: null,
      secondaryPlayerKey: null,
      start: { x: 50, y: 50 },
      end: { x: 55, y: 50 },
      ballStart: { x: 50, y: 50 },
      ballEnd: { x: 55, y: 50 },
      durationMs: 2_000,
      outcome: "Kickoff completed",
      xg: null,
      scoreA: 0,
      scoreB: 0,
      commentaryToken: "test.kickoff",
      importance: "routine",
      playerStates: [],
    },
    {
      id: "c0000000-0000-4000-8000-000000000002",
      sequence: 1,
      eventKey: "test-event-2",
      matchSecond: 60,
      eventType: "goal",
      actingTeamKey: teamA.id,
      actingPlayerKey: null,
      secondaryPlayerKey: null,
      start: { x: 82, y: 45 },
      end: { x: 99, y: 50 },
      ballStart: { x: 82, y: 45 },
      ballEnd: { x: 99, y: 50 },
      durationMs: 1_000,
      outcome: "Goal scored",
      xg: 0.24,
      scoreA: 1,
      scoreB: 0,
      commentaryToken: "test.goal",
      importance: "major",
      playerStates: [],
    },
  ],
  statistics: [
    {
      teamKey: teamA.id,
      statistics: { goals: 1, shots: 1, shotsOnTarget: 1, expectedGoals: 0.24 },
    },
    {
      teamKey: teamB.id,
      statistics: { goals: 0, shots: 0, shotsOnTarget: 0, expectedGoals: 0 },
    },
  ],
  aggregatePrediction: {
    predictionId: prediction.id,
    probabilities: prediction.probabilities,
    expectedGoalsA: prediction.expectedGoalsA,
    expectedGoalsB: prediction.expectedGoalsB,
    confidence: prediction.confidence,
  },
  result: { scoreA: 1, scoreB: 0 },
  errorDetail: null,
  createdAt: observedAt,
  startedAt: observedAt,
  completedAt: observedAt,
};
