import { NextResponse } from "next/server";
import { getReadiness } from "@/lib/db";

export async function GET() {
  try {
    const state = await getReadiness();
    return NextResponse.json(state, { status: state.status === "ok" ? 200 : 503 });
  } catch {
    return NextResponse.json({ status: "unavailable" }, { status: 503 });
  }
}
