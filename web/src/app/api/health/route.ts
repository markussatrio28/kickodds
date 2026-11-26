import { NextResponse } from "next/server";
import { getAllMatches, getBacktestResults, getDataSource, getLatestPipelineSync } from "@/lib/db";

export async function GET() {
  const [matches, backtests, latestSync] = await Promise.all([
    getAllMatches(),
    getBacktestResults(),
    getLatestPipelineSync(),
  ]);

  return NextResponse.json({
    status: "ok",
    data_source: getDataSource(),
    matches_count: matches.length,
    backtest_rows: backtests.length,
    latest_sync_utc: latestSync,
  });
}
