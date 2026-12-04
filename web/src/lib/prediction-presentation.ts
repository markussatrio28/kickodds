import type { PredictionSummary } from "./types";

export function getPredictionPresentation(prediction?: PredictionSummary | null) {
  return {
    // ponytail: no public verified-evidence contract exists; add validation here when one is published.
    highConfidence: false,
    confidenceLabel: "Belum terverifikasi",
    summary: prediction
      ? `Estimasi model 1X2: kandang ${prediction.p_home}%, seri ${prediction.p_draw}%, tandang ${prediction.p_away}%. Belum terverifikasi; bukan tingkat keberhasilan teramati atau jaminan hasil.`
      : "Estimasi model belum tersedia.",
  };
}
