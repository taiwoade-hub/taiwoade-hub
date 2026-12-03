#!/usr/bin/env python3
"""Generate clean, matte-dark, zero-gradient GitHub telemetry SVGs.

Outputs:
  - <out_dir>/contribution-matrix.svg : 52-week obsidian contribution matrix with animated
                                        monochrome car dispatch pickup + weekly cadence chart
  - <out_dir>/github-telemetry.svg    : GitHub overview KPIs + repository language breakdown

Uses the GitHub GraphQL API via GITHUB_TOKEN (or `gh auth token` locally).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from html import escape
from pathlib import Path

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    name
    login
    followers { totalCount }
    publicRepos: repositories(ownerAffiliations: OWNER, privacy: PUBLIC) {
      totalCount
    }
    ownedRepos: repositories(
      first: 100
      ownerAffiliations: OWNER
      isFork: false
      privacy: PUBLIC
      orderBy: { field: UPDATED_AT, direction: DESC }
    ) {
      totalCount
      nodes {
        name
        stargazerCount
        languages(first: 10, orderBy: { field: SIZE, direction: DESC }) {
          edges {
            size
            node { name }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
          }
        }
      }
    }
  }
}
"""

MONTH_ABBR = [
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]

# Flat monochrome obsidian ramp — zero neon, zero gradients
LEVEL_STYLE = {
    "NONE": ("#161B22", "#21262D"),
    "FIRST_QUARTILE": ("#3F3F46", "#3F3F46"),
    "SECOND_QUARTILE": ("#71717A", "#71717A"),
    "THIRD_QUARTILE": ("#A1A1AA", "#A1A1AA"),
    "FOURTH_QUARTILE": ("#FAFAFA", "#FAFAFA"),
}

# Restrained flat neutral palette for language breakdown — zero neon
LANG_SHADES = [
    "#FAFAFA",
    "#B4B4BC",
    "#82828E",
    "#5A5A66",
    "#3F3F48",
    "#2A2A32",
]


def resolve_token() -> str:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    try:
        out = subprocess.check_output(["gh", "auth", "token"], text=True).strip()
        if out:
            return out
    except Exception:
        pass
    raise RuntimeError("Missing GITHUB_TOKEN environment variable (and `gh auth token` unavailable).")


def fetch_github_data(username: str, token: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "taiwoade-hub-metrics-generator",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL error HTTP {exc.code}: {body}") from exc

    if "errors" in data:
        raise RuntimeError(f"GitHub GraphQL returned errors: {data['errors']}")
    return data["data"]["user"]


def compute_streaks(days: list[dict]) -> tuple[int, int, int]:
    """Return (current_streak, longest_streak, active_days)."""
    active_days = sum(1 for d in days if d["contributionCount"] > 0)
    longest = 0
    run = 0
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0

    current = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1

    return current, longest, active_days


def format_number(n: int) -> str:
    return f"{n:,}"


def _heading_deg(p0: tuple[int, int], p1: tuple[int, int]) -> int:
    dc = p1[0] - p0[0]
    dr = p1[1] - p0[1]
    if dc > 0:
        return 0
    if dc < 0:
        return 180
    if dr > 0:
        return 90
    return -90


def compute_car_route(weeks: list[dict]) -> list[tuple[int, int]]:
    """Build an orthogonal city-grid route visiting every active contribution cell left-to-right."""
    num_weeks = len(weeks)
    raw_points: list[tuple[int, int]] = [(-1, 3)]
    cur_c, cur_r = -1, 3

    for col, week in enumerate(weeks):
        active_rows = [
            row
            for row, day in enumerate(week["contributionDays"])
            if day["contributionCount"] > 0
        ]
        if not active_rows:
            continue

        # Drive horizontally into this active column
        if cur_c != col:
            raw_points.append((col, cur_r))
            cur_c = col

        min_r = active_rows[0]
        max_r = active_rows[-1]

        if cur_r <= min_r:
            target_order = [max_r]
        elif cur_r >= max_r:
            target_order = [min_r]
        else:
            # Entering between top and bottom active cells in this column: visit closer end first
            if (cur_r - min_r) <= (max_r - cur_r):
                target_order = [min_r, max_r]
            else:
                target_order = [max_r, min_r]

        for target_r in target_order:
            if target_r != cur_r:
                raw_points.append((col, target_r))
                cur_r = target_r

    # Exit cleanly off the right edge of the grid
    raw_points.append((num_weeks, cur_r))

    # Deduplicate consecutive identical points and merge collinear same-direction legs
    dedup: list[tuple[int, int]] = []
    for pt in raw_points:
        if not dedup or dedup[-1] != pt:
            dedup.append(pt)

    simplified: list[tuple[int, int]] = [dedup[0]]
    for pt in dedup[1:]:
        if len(simplified) >= 2:
            a, b = simplified[-2], simplified[-1]
            same_x_dir = (a[0] == b[0] == pt[0]) and ((b[1] - a[1]) * (pt[1] - b[1]) > 0)
            same_y_dir = (a[1] == b[1] == pt[1]) and ((b[0] - a[0]) * (pt[0] - b[0]) > 0)
            if same_x_dir or same_y_dir:
                simplified[-1] = pt
                continue
        simplified.append(pt)

    return simplified


def build_car_animation(
    weeks: list[dict],
    grid_x: int,
    grid_y: int,
    cell: int,
    stride: int,
) -> tuple[str, str, str, dict[tuple[int, int], float], float]:
    """Generate synchronized CSS keyframes for the top-down car, route track, and cell pickups.

    Returns:
      (car_css, route_path_d, route_css, cell_hit_times, duration_s)
    """
    route = compute_car_route(weeks)

    def to_px(col: int, row: int) -> tuple[float, float]:
        return (grid_x + col * stride + cell / 2.0, grid_y + row * stride + cell / 2.0)

    segments: list[tuple[tuple[int, int], tuple[int, int], int, int]] = []
    for i in range(len(route) - 1):
        p0, p1 = route[i], route[i + 1]
        dist_cells = abs(p1[0] - p0[0]) + abs(p1[1] - p0[1])
        if dist_cells == 0:
            continue
        ang = _heading_deg(p0, p1)
        segments.append((p0, p1, dist_cells, ang))

    total_cells = sum(s[2] for s in segments) or 1
    total_px = total_cells * stride
    duration_s = round(max(14.0, min(28.0, total_cells * 0.17)), 1)

    # Timeline layout: 0%..91% driving, 91%..95.5% pause, 95.5%..99% reset, 99%..100% ready
    drive_end_pct = 91.0
    num_turns = max(len(segments) - 1, 0)
    turn_pct = min(0.28, (drive_end_pct * 0.12) / max(num_turns, 1)) if num_turns else 0.0
    move_span_pct = drive_end_pct - turn_pct * num_turns

    car_frames: list[str] = []
    route_frames: list[str] = []
    cell_hit_times: dict[tuple[int, int], float] = {}

    cur_pct = 0.0
    cum_px = 0.0

    # Initial frame (just entering left clip edge, faded out before driving in)
    x0, y0 = to_px(*segments[0][0])
    ang0 = segments[0][3]
    car_frames.append(f"0.00% {{ transform: translate({x0:.1f}px, {y0:.1f}px) rotate({ang0}deg); opacity: 0; }}")
    route_frames.append(f"0.00% {{ stroke-dashoffset: {total_px:.1f}; opacity: 0.72; }}")

    entered = False
    for idx, (p0, p1, dist_cells, ang) in enumerate(segments):
        seg_pct = (dist_cells / total_cells) * move_span_pct
        seg_px = dist_cells * stride
        t_start = cur_pct
        t_end = cur_pct + seg_pct

        # Fade car cleanly in right after entering the visible grid margin
        if not entered:
            fade_in_t = min(t_end, t_start + min(1.2, seg_pct * 0.6))
            frac_in = (fade_in_t - t_start) / seg_pct if seg_pct > 0 else 0.0
            sx0, sy0 = to_px(*p0)
            sx1, sy1 = to_px(*p1)
            fx = sx0 + (sx1 - sx0) * frac_in
            fy = sy0 + (sy1 - sy0) * frac_in
            car_frames.append(
                f"{fade_in_t:.2f}% {{ transform: translate({fx:.1f}px, {fy:.1f}px) rotate({ang}deg); opacity: 1; }}"
            )
            entered = True

        # Record exact pickup timestamp for every cell traversed along this straight segment
        dc = 0 if p1[0] == p0[0] else (1 if p1[0] > p0[0] else -1)
        dr = 0 if p1[1] == p0[1] else (1 if p1[1] > p0[1] else -1)
        for step in range(dist_cells + 1):
            cell_coord = (p0[0] + dc * step, p0[1] + dr * step)
            if 0 <= cell_coord[0] < len(weeks) and 0 <= cell_coord[1] < 7:
                if cell_coord not in cell_hit_times:
                    cell_hit_times[cell_coord] = t_start + (step / dist_cells) * seg_pct

        cum_px += seg_px
        rem_px = max(0.0, total_px - cum_px)
        x1, y1 = to_px(*p1)

        is_last = idx == len(segments) - 1
        if is_last:
            # Fade smoothly out on exit leg
            fade_out_t = max(t_start, t_end - min(1.2, seg_pct * 0.5))
            if fade_out_t > t_start + 0.05:
                frac_out = (fade_out_t - t_start) / seg_pct if seg_pct > 0 else 1.0
                sx0, sy0 = to_px(*p0)
                fx = sx0 + (x1 - sx0) * frac_out
                fy = sy0 + (y1 - sy0) * frac_out
                car_frames.append(
                    f"{fade_out_t:.2f}% {{ transform: translate({fx:.1f}px, {fy:.1f}px) rotate({ang}deg); opacity: 1; }}"
                )
            car_frames.append(
                f"{t_end:.2f}% {{ transform: translate({x1:.1f}px, {y1:.1f}px) rotate({ang}deg); opacity: 0; }}"
            )
            route_frames.append(f"{t_end:.2f}% {{ stroke-dashoffset: 0.0; opacity: 0.72; }}")
        else:
            next_ang = segments[idx + 1][3]
            car_frames.append(
                f"{t_end:.2f}% {{ transform: translate({x1:.1f}px, {y1:.1f}px) rotate({ang}deg); opacity: 1; }}"
            )
            route_frames.append(f"{t_end:.2f}% {{ stroke-dashoffset: {rem_px:.1f}; opacity: 0.72; }}")

            t_turn_done = t_end + turn_pct
            car_frames.append(
                f"{t_turn_done:.2f}% {{ transform: translate({x1:.1f}px, {y1:.1f}px) rotate({next_ang}deg); opacity: 1; }}"
            )
            route_frames.append(f"{t_turn_done:.2f}% {{ stroke-dashoffset: {rem_px:.1f}; opacity: 0.72; }}")
            cur_pct = t_turn_done
            continue

        cur_pct = t_end

    # Hold offscreen while cells reset, then snap cleanly back to start
    car_frames.append(f"99.50% {{ transform: translate({x1:.1f}px, {y1:.1f}px) rotate({segments[-1][3]}deg); opacity: 0; }}")
    car_frames.append(f"100.00% {{ transform: translate({x0:.1f}px, {y0:.1f}px) rotate({ang0}deg); opacity: 0; }}")

    route_frames.append("95.00% { stroke-dashoffset: 0.0; opacity: 0.72; }")
    route_frames.append("97.80% { stroke-dashoffset: 0.0; opacity: 0; }")
    route_frames.append(f"98.50% {{ stroke-dashoffset: {total_px:.1f}; opacity: 0; }}")
    route_frames.append(f"100.00% {{ stroke-dashoffset: {total_px:.1f}; opacity: 0; }}")

    # SVG path string for the dashed dispatch trail
    path_parts = [f"M {x0:.1f} {y0:.1f}"]
    for _, p1, _, _ in segments:
        px, py = to_px(*p1)
        path_parts.append(f"L {px:.1f} {py:.1f}")
    route_path_d = " ".join(path_parts)

    car_css = "@keyframes carDrive {\n      " + "\n      ".join(car_frames) + "\n    }"
    route_css = (
        f".route-track {{ stroke-dasharray: {total_px:.1f}; stroke-dashoffset: {total_px:.1f}; "
        f"animation: routeReveal {duration_s}s linear infinite; }}\n    "
        "@keyframes routeReveal {\n      " + "\n      ".join(route_frames) + "\n    }"
    )

    return car_css, route_path_d, route_css, cell_hit_times, duration_s


def build_contribution_matrix_svg(user: dict) -> str:
    cal = user["contributionsCollection"]["contributionCalendar"]
    weeks = cal["weeks"][-53:]
    total_contributions = cal["totalContributions"]

    flat_days = [d for w in weeks for d in w["contributionDays"]]
    current_streak, longest_streak, active_days = compute_streaks(flat_days)

    width = 880
    height = 314
    grid_x = 58
    grid_y = 76
    cell = 11
    gap = 4
    stride = cell + gap  # 15px
    num_weeks = len(weeks)
    grid_w = num_weeks * stride - gap
    grid_h = 7 * stride - gap

    # Month labels across top of grid using week midpoint to avoid 1-day partial month artifacts
    month_labels: list[str] = []
    last_month = None
    last_label_col = -99
    for col, week in enumerate(weeks):
        days = week["contributionDays"]
        if not days:
            continue
        mid_date = days[len(days) // 2]["date"]
        month_num = int(mid_date.split("-")[1])
        if month_num != last_month:
            if col - last_label_col >= 3:
                x = grid_x + col * stride
                month_labels.append(
                    f'<text x="{x}" y="66" class="mono" font-size="9.5" fill="#71717A">{MONTH_ABBR[month_num]}</text>'
                )
                last_label_col = col
            last_month = month_num

    # Compute animated car dispatch route & pickup timestamps
    car_css, route_path_d, route_css, cell_hit_times, duration_s = build_car_animation(
        weeks, grid_x, grid_y, cell, stride
    )

    # Contribution squares + per-cell pickup keyframes synced to the car passing over each cell
    cells_svg: list[str] = []
    pickup_css_rules: list[str] = []
    week_totals: list[int] = []
    cell_idx = 0

    for col, week in enumerate(weeks):
        w_sum = 0
        for row, day in enumerate(week["contributionDays"]):
            cnt = day["contributionCount"]
            w_sum += cnt
            level = day["contributionLevel"]
            fill, stroke = LEVEL_STYLE.get(level, ("#161B22", "#21262D"))
            x = grid_x + col * stride
            y = grid_y + row * stride
            if cnt > 0 and (col, row) in cell_hit_times:
                t_hit = cell_hit_times[(col, row)]
                t_pre = max(0.0, t_hit - 0.55)
                t_flash = min(94.5, t_hit + 0.15)
                t_clear = min(95.0, t_hit + 0.95)
                pre_sel = "0%" if t_pre <= 0.01 else f"0%,{t_pre:.2f}%"
                cls = f"c{cell_idx}"
                cell_idx += 1
                pickup_css_rules.append(
                    f"@keyframes p{cls} {{"
                    f"{pre_sel}{{fill:{fill};stroke:{stroke};}}"
                    f"{t_flash:.2f}%{{fill:#FAFAFA;stroke:#FAFAFA;}}"
                    f"{t_clear:.2f}%,96.2%{{fill:#161B22;stroke:#21262D;}}"
                    f"98.8%,100%{{fill:{fill};stroke:{stroke};}}}}"
                    f".{cls}{{animation:p{cls} {duration_s}s linear infinite;}}"
                )
                cells_svg.append(
                    f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" '
                    f'fill="{fill}" stroke="{stroke}" stroke-width="0.75" class="{cls}">'
                    f"<title>{escape(day['date'])}: {cnt} contributions</title></rect>"
                )
            else:
                cells_svg.append(
                    f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" '
                    f'fill="{fill}" stroke="{stroke}" stroke-width="0.75">'
                    f"<title>{escape(day['date'])}: {cnt} contributions</title></rect>"
                )
        week_totals.append(w_sum)

    # Weekly cadence flat bar chart directly aligned under matrix columns
    max_week = max(week_totals) if week_totals else 1
    max_week_safe = max(max_week, 1)
    bar_baseline = 276
    bar_max_h = 44
    bars_svg: list[str] = []
    for col, total in enumerate(week_totals):
        x = grid_x + col * stride
        if total == 0:
            bars_svg.append(
                f'<rect x="{x}" y="{bar_baseline - 2}" width="{cell}" height="2" rx="1" fill="#1F242D" />'
            )
        else:
            ratio = total / max_week_safe
            h = max(4, round(ratio * bar_max_h))
            y = bar_baseline - h
            if ratio >= 0.75:
                bar_fill = "#FAFAFA"
            elif ratio >= 0.45:
                bar_fill = "#A1A1AA"
            else:
                bar_fill = "#52525B"
            bars_svg.append(
                f'<rect x="{x}" y="{y}" width="{cell}" height="{h}" rx="1.5" fill="{bar_fill}">'
                f"<title>Week {col + 1}: {total} contributions</title></rect>"
            )

    updated_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="GitHub Contribution Matrix with Monochrome Car Dispatch for {escape(user['login'])}">
  <style>
    .mono {{ font-family: ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace; }}
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    @keyframes pulseDot {{
      0%, 100% {{ opacity: 1; }}
      50% {{ opacity: 0.28; }}
    }}
    .live-dot {{ animation: pulseDot 3s ease-in-out infinite; }}
    .car-unit {{ transform-origin: 0px 0px; animation: carDrive {duration_s}s linear infinite; }}
    {car_css}
    {route_css}
    {"".join(pickup_css_rules)}
  </style>

  <defs>
    <clipPath id="grid-clip">
      <rect x="{grid_x - 8}" y="{grid_y - 10}" width="{grid_w + 18}" height="{grid_h + 20}" rx="4" />
    </clipPath>
  </defs>

  <!-- Flat matte obsidian panel (zero gradients, zero neon) -->
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" fill="#0D1117" stroke="#27272A" stroke-width="1" />

  <!-- Header row -->
  <circle cx="32" cy="27" r="3" fill="#FAFAFA" class="live-dot" />
  <text x="43" y="30.5" class="mono" font-size="10.5" font-weight="600" letter-spacing="1.2" fill="#FAFAFA">CONTRIBUTION MATRIX</text>
  <text x="206" y="30.5" class="mono" font-size="10" fill="#52525B">// LIVE DISPATCH</text>

  <text x="848" y="30.5" text-anchor="end" class="mono" font-size="10.5" fill="#A1A1AA">
    <tspan fill="#FAFAFA" font-weight="600">{format_number(total_contributions)}</tspan> contributions  ·  <tspan fill="#FAFAFA" font-weight="600">{active_days}</tspan> active days  ·  <tspan fill="#FAFAFA" font-weight="600">{current_streak}d</tspan> streak  ·  <tspan fill="#FAFAFA" font-weight="600">{longest_streak}d</tspan> best
  </text>

  <line x1="28" y1="45" x2="852" y2="45" stroke="#1F242D" stroke-width="1" />

  <!-- Month labels -->
  {"".join(month_labels)}

  <!-- Weekday labels -->
  <text x="28" y="{grid_y + 1 * stride + 9}" class="mono" font-size="9.5" fill="#52525B">Mon</text>
  <text x="28" y="{grid_y + 3 * stride + 9}" class="mono" font-size="9.5" fill="#52525B">Wed</text>
  <text x="28" y="{grid_y + 5 * stride + 9}" class="mono" font-size="9.5" fill="#52525B">Fri</text>

  <!-- 52-week contribution cells -->
  <g>
    {"".join(cells_svg)}
  </g>

  <!-- Clipped route track & monochrome top-down car collecting contributions -->
  <g clip-path="url(#grid-clip)">
    <!-- Crisp dispatch route revealed cleanly behind the car -->
    <path d="{route_path_d}" fill="none" stroke="#52525B" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" class="route-track" />

    <!-- Sleek flat monochrome top-down sedan centered at (0, 0), facing +X -->
    <g class="car-unit">
      <!-- Twin flat forward headlight cones (zero gradient, zero neon) -->
      <polygon points="10.0,-3.4 25.0,-6.4 25.0,-0.8 10.0,-1.5" fill="#FAFAFA" fill-opacity="0.14" />
      <polygon points="10.0,1.5 25.0,0.8 25.0,6.4 10.0,3.4" fill="#FAFAFA" fill-opacity="0.14" />
      <!-- Subtle top-down wheel edges -->
      <rect x="4.0" y="-5.8" width="3.4" height="1.2" rx="0.5" fill="#52525B" />
      <rect x="4.0" y="4.6" width="3.4" height="1.2" rx="0.5" fill="#52525B" />
      <rect x="-7.4" y="-5.8" width="3.4" height="1.2" rx="0.5" fill="#52525B" />
      <rect x="-7.4" y="4.6" width="3.4" height="1.2" rx="0.5" fill="#52525B" />
      <!-- Side mirrors -->
      <rect x="2.0" y="-6.0" width="1.8" height="1.3" rx="0.4" fill="#E4E4E7" />
      <rect x="2.0" y="4.7" width="1.8" height="1.3" rx="0.4" fill="#E4E4E7" />
      <!-- Aerodynamic sedan body with dark separation outline -->
      <rect x="-10.5" y="-4.8" width="21.0" height="9.6" rx="3.8" fill="#FAFAFA" stroke="#0D1117" stroke-width="1.1" />
      <!-- Swept front windshield -->
      <polygon points="2.2,-3.4 6.2,-2.7 6.2,2.7 2.2,3.4" fill="#0D1117" />
      <!-- Matte silver cabin roof -->
      <rect x="-4.0" y="-3.0" width="5.9" height="6.0" rx="1.4" fill="#D4D4D8" />
      <!-- Swept rear glass -->
      <polygon points="-7.2,-2.8 -4.4,-3.3 -4.4,3.3 -7.2,2.8" fill="#0D1117" />
      <!-- Monochrome headlights & tail lights -->
      <rect x="8.8" y="-3.5" width="1.4" height="1.6" rx="0.4" fill="#FFFFFF" />
      <rect x="8.8" y="1.9" width="1.4" height="1.6" rx="0.4" fill="#FFFFFF" />
      <rect x="-10.1" y="-3.4" width="1.1" height="1.5" rx="0.3" fill="#71717A" />
      <rect x="-10.1" y="1.9" width="1.1" height="1.5" rx="0.3" fill="#71717A" />
    </g>
  </g>

  <!-- Section divider -->
  <line x1="28" y1="196" x2="852" y2="196" stroke="#1F242D" stroke-width="1" />

  <!-- Weekly commit cadence -->
  <text x="28" y="215" class="mono" font-size="9.5" font-weight="600" letter-spacing="1" fill="#71717A">WEEKLY CADENCE</text>
  <text x="848" y="215" text-anchor="end" class="mono" font-size="9.5" fill="#71717A">PEAK {max_week} / WK</text>

  <line x1="{grid_x}" y1="{bar_baseline + 1}" x2="{grid_x + grid_w}" y2="{bar_baseline + 1}" stroke="#1F242D" stroke-width="1" />
  <g>
    {"".join(bars_svg)}
  </g>

  <!-- Footer legend -->
  <text x="28" y="299" class="mono" font-size="9.5" fill="#52525B">SYNCED {updated_date} UTC · XLDRIV ROUTE · GITHUB GRAPHQL</text>

  <text x="746" y="299" text-anchor="end" class="mono" font-size="9.5" fill="#71717A">Less</text>
  <rect x="754" y="290.5" width="9" height="9" rx="1.5" fill="#161B22" stroke="#21262D" stroke-width="0.75" />
  <rect x="767" y="290.5" width="9" height="9" rx="1.5" fill="#3F3F46" />
  <rect x="780" y="290.5" width="9" height="9" rx="1.5" fill="#71717A" />
  <rect x="793" y="290.5" width="9" height="9" rx="1.5" fill="#A1A1AA" />
  <rect x="806" y="290.5" width="9" height="9" rx="1.5" fill="#FAFAFA" />
  <text x="822" y="299" class="mono" font-size="9.5" fill="#71717A">More</text>
</svg>
"""


def build_telemetry_svg(user: dict) -> str:
    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]
    flat_days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    _, longest_streak, _ = compute_streaks(flat_days)

    total_contributions = cal["totalContributions"]
    total_commits = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]
    public_repos = user["publicRepos"]["totalCount"]
    followers = user["followers"]["totalCount"]
    total_stars = sum(r["stargazerCount"] for r in user["ownedRepos"]["nodes"])

    lang_bytes: dict[str, int] = {}
    for repo in user["ownedRepos"]["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]

    total_bytes = sum(lang_bytes.values()) or 1
    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: -kv[1])

    top_langs = sorted_langs[:5]
    other_bytes = sum(size for _, size in sorted_langs[5:])
    if other_bytes > 0:
        top_langs.append(("Other", other_bytes))

    bar_x = 468
    bar_y = 60
    bar_w = 384.0
    bar_h = 10
    gap = 2.0
    usable_w = bar_w - gap * max(len(top_langs) - 1, 0)

    raw_widths = [max(3.0, usable_w * (size / total_bytes)) for _, size in top_langs]
    scale = usable_w / sum(raw_widths) if raw_widths else 1.0
    norm_widths = [w * scale for w in raw_widths]

    segments_svg: list[str] = []
    cursor_x = float(bar_x)
    for idx, ((lang_name, size), seg_w) in enumerate(zip(top_langs, norm_widths)):
        pct = size / total_bytes
        if idx == len(top_langs) - 1:
            seg_w = max(1.0, (bar_x + bar_w) - cursor_x)
        color = LANG_SHADES[idx % len(LANG_SHADES)]
        segments_svg.append(
            f'<rect x="{cursor_x:.1f}" y="{bar_y}" width="{seg_w:.1f}" height="{bar_h}" rx="1.5" fill="{color}">'
            f"<title>{escape(lang_name)}: {pct * 100:.1f}%</title></rect>"
        )
        cursor_x += seg_w + gap

    legend_svg: list[str] = []
    for idx, (lang_name, size) in enumerate(top_langs[:6]):
        pct = (size / total_bytes) * 100
        col = idx % 2
        row = idx // 2
        lx = 468 + col * 200
        ly = 98 + row * 31
        color = LANG_SHADES[idx % len(LANG_SHADES)]
        legend_svg.append(
            f'<rect x="{lx}" y="{ly - 8}" width="8" height="8" rx="1.5" fill="{color}" />'
            f'<text x="{lx + 15}" y="{ly}" class="sans" font-size="12" font-weight="500" fill="#E4E4E7">{escape(lang_name)}</text>'
            f'<text x="{lx + 184}" y="{ly}" text-anchor="end" class="mono" font-size="11" fill="#71717A">{pct:.1f}%</text>'
        )

    width = 880
    height = 196

    kpis = [
        (format_number(total_contributions), "CONTRIBUTIONS (1Y)", 28, 82),
        (format_number(total_commits), "COMMITS (1Y)", 164, 82),
        (format_number(public_repos), "PUBLIC REPOS", 300, 82),
        (format_number(followers), "FOLLOWERS", 28, 152),
        (format_number(total_stars), "REPO STARS", 164, 152),
        (f"{longest_streak}d", "LONGEST STREAK", 300, 152),
    ]

    kpi_svg = "".join(
        f'<text x="{x}" y="{y}" class="sans" font-size="22" font-weight="700" fill="#FAFAFA">{val}</text>'
        f'<text x="{x}" y="{y + 18}" class="mono" font-size="9" letter-spacing="0.8" fill="#71717A">{label}</text>'
        for val, label, x, y in kpis
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="GitHub Overview and Language Distribution for {escape(user['login'])}">
  <style>
    .mono {{ font-family: ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace; }}
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
  </style>

  <!-- Flat matte obsidian container -->
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" fill="#0D1117" stroke="#27272A" stroke-width="1" />

  <!-- Vertical split divider -->
  <line x1="440" y1="20" x2="440" y2="{height - 20}" stroke="#1F242D" stroke-width="1" />

  <!-- Left panel: GitHub Overview -->
  <text x="28" y="30" class="mono" font-size="10.5" font-weight="600" letter-spacing="1.2" fill="#FAFAFA">GITHUB OVERVIEW</text>
  <text x="412" y="30" text-anchor="end" class="mono" font-size="9.5" fill="#52525B">@{escape(user['login']).upper()}</text>
  <line x1="28" y1="43" x2="412" y2="43" stroke="#1F242D" stroke-width="1" />

  {kpi_svg}

  <line x1="28" y1="117" x2="412" y2="117" stroke="#1F242D" stroke-width="1" />

  <!-- Right panel: Language Distribution -->
  <text x="468" y="30" class="mono" font-size="10.5" font-weight="600" letter-spacing="1.2" fill="#FAFAFA">LANGUAGE DISTRIBUTION</text>
  <text x="852" y="30" text-anchor="end" class="mono" font-size="9.5" fill="#52525B">OWNED REPOS</text>
  <line x1="468" y1="43" x2="852" y2="43" stroke="#1F242D" stroke-width="1" />

  <!-- Segmented flat bar -->
  <g>
    {"".join(segments_svg)}
  </g>

  <!-- Language breakdown legend -->
  <g>
    {"".join(legend_svg)}
  </g>
</svg>
"""


def main() -> int:
    username = os.environ.get("GITHUB_USERNAME", "taiwoade-hub")
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "dist")
    out_dir.mkdir(parents=True, exist_ok=True)

    token = resolve_token()
    user = fetch_github_data(username, token)

    matrix_svg = build_contribution_matrix_svg(user)
    telemetry_svg = build_telemetry_svg(user)

    (out_dir / "contribution-matrix.svg").write_text(matrix_svg, encoding="utf-8")
    (out_dir / "contribution-dispatch.svg").write_text(matrix_svg, encoding="utf-8")
    (out_dir / "github-telemetry.svg").write_text(telemetry_svg, encoding="utf-8")

    print(f"Generated SVGs in {out_dir.resolve()} for @{username}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
