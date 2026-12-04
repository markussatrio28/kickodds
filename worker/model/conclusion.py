"""Pure conclusion rendering shared by production and offline replay."""

def build_consistent_conclusion_id(
    home_name: str,
    away_name: str,
    comp_name: str,
    p_home: int,
    p_draw: int,
    p_away: int,
    primary_score: str,
    confidence: str,
    home_form_pts: int | None,
    away_form_pts: int | None,
    home_rank: int | None,
    away_rank: int | None,
    key_qual_note: str | None = None,
) -> str:
    """Compose a natural Bahasa Indonesia conclusion strictly aligned with final 1X2 & score (PRD §9.4)."""
    from model.dixon_coles import dominant_1x2

    dom = dominant_1x2(p_home, p_draw, p_away)
    if dom == "H":
        lead = (
            f"{home_name} diunggulkan kuat meraih kemenangan kandang atas {away_name} ({p_home}%)"
            if p_home >= 55
            else f"{home_name} sedikit lebih diunggulkan di kandang melawan {away_name} ({p_home}% vs {p_away}%)"
        )
    elif dom == "A":
        lead = (
            f"Meski bermain tandang, {away_name} lebih diunggulkan mengatasi {home_name} ({p_away}%)"
            if p_away >= 52
            else f"{away_name} unggul tipis secara probabilitas tandang atas {home_name} ({p_away}% vs {p_home}%)"
        )
    else:
        lead = f"Pertandingan {home_name} kontra {away_name} berimbang ketat ({p_home}% vs {p_away}%) dengan peluang seri signifikan ({p_draw}%)"

    # Evidence sentence from form & standings
    ev_parts: list[str] = []
    if home_form_pts is not None and away_form_pts is not None:
        ev_parts.append(f"tren 5 laga terakhir ({home_name} {home_form_pts}/15 poin vs {away_name} {away_form_pts}/15 poin)")
    if home_rank is not None and away_rank is not None:
        ev_parts.append(f"posisi klasemen {comp_name} (#{home_rank} vs #{away_rank})")

    mid = ""
    if ev_parts:
        mid = " Hal ini didukung oleh " + " serta ".join(ev_parts) + "."

    qual_tail = ""
    if key_qual_note:
        clean_note = key_qual_note.strip().rstrip(".:\"' ")
        if clean_note:
            qual_tail = f" Catatan berita: {clean_note}."
    end = f" Skor paling mungkin adalah {primary_score} dengan tingkat keyakinan {confidence.lower()}."
    return (lead + "." + mid + qual_tail + end).replace("..", ".")
