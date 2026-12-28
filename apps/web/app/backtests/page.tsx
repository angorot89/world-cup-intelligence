import type { Metadata } from "next";

import { PageHeader } from "@/components/product/page-header";
import { BacktestLab } from "@/features/backtests/backtest-lab";

export const metadata: Metadata = { title: "Blind backtests" };

export default function BacktestsPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="No-peeking evaluation"
        title="Blind historical backtests"
        description="Inspect each pre-kickoff prediction before deliberately revealing the observed result. Leakage validation and proper scoring rules stay attached to every run."
      />
      <BacktestLab />
    </div>
  );
}
