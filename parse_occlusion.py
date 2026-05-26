"""
parse_occlusion.py
------------------
Reads an occlusion labels CSV (exported from the spreadsheet) and produces
a tidy, machine-ready CSV with one row per (clip, second).

Input CSV columns (header row must use these exact names after cleaning):
    name, duration, labeler_initials, tool_tissue_interaction_occlusion, other_notes

Output CSV columns:
    clip_name, second, occlusion_present

Usage:
    python parse_occlusion.py --input labels.csv --output occlusion_per_second.csv

If no --input is given the script uses the hard-coded sample data at the
bottom of this file so you can run it immediately to test.
"""

import csv
import re
import argparse
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# Duration parsing
# ---------------------------------------------------------------------------

def parse_duration_seconds(raw: str) -> int | None:
    """
    Convert a freeform duration string to total seconds.
    Examples handled:
        '30 sec', '30-sec', '120 sec', 'Clip', 'Full'
    Clips labelled 'Clip' with no numeric duration default to 120 s
    (the longest labelled clip; conservative over-estimate — adjust if needed).
    'Full' videos are skipped (no per-second label available).
    """
    raw = raw.strip().lower()
    if raw in ('full', 'n/a', ''):
        return None          # skip full videos

    # pull first integer
    m = re.search(r'(\d+)', raw)
    if m:
        n = int(m.group(1))
        if 'min' in raw:
            return n * 60
        return n             # assume seconds if no unit or 'sec'

    # plain 'clip' with no number → use 120 s default
    if 'clip' in raw:
        return 120

    return None


# ---------------------------------------------------------------------------
# Occlusion interval parsing
# ---------------------------------------------------------------------------

def parse_timestamp(ts: str) -> int | None:
    """
    Convert 'M:SS' or 'SS' string to integer seconds.
    Returns None if unparseable.
    """
    ts = ts.strip()
    if not ts:
        return None
    parts = ts.split(':')
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        return int(parts[0])
    except ValueError:
        return None


def parse_occlusion_intervals(raw: str) -> list[tuple[int, int]]:
    """
    Extract all [start, end] intervals (inclusive, in seconds) from the
    free-text occlusion field.

    Patterns handled:
        0:04 – 0:05   (range)
        0:04 - 0:05   (ascii hyphen range)
        0:04          (single timestamp)
        Lines beginning with 'no occlusion' or that contain no timestamp
        are ignored.
    """
    if not raw or raw.strip().lower() in ('no occlusion', 'n/a', ''):
        return []

    intervals: list[tuple[int, int]] = []

    # Normalise em-dash / en-dash / figure-dash to ASCII hyphen
    raw = raw.replace('\u2013', '-').replace('\u2014', '-').replace('\u2012', '-')

    # Process line by line; each line may start with a timestamp / range
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue

        # Look for 'X:XX – X:XX' or 'X:XX - X:XX'
        range_match = re.match(
            r'^(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})', line
        )
        if range_match:
            start = parse_timestamp(range_match.group(1))
            end   = parse_timestamp(range_match.group(2))
            if start is not None and end is not None:
                intervals.append((start, end))
            continue

        # Single timestamp at start of line
        single_match = re.match(r'^(\d{1,2}:\d{2})', line)
        if single_match:
            t = parse_timestamp(single_match.group(1))
            if t is not None:
                intervals.append((t, t))

    return intervals


# ---------------------------------------------------------------------------
# Per-second binary expansion
# ---------------------------------------------------------------------------

def expand_to_seconds(
    clip_name: str,
    duration_s: int,
    intervals: list[tuple[int, int]],
) -> list[dict]:
    """
    Return a list of {clip_name, second, occlusion_present} dicts,
    one per second 0 … duration_s-1.
    """
    occluded = set()
    for start, end in intervals:
        for s in range(start, min(end + 1, duration_s)):
            occluded.add(s)

    rows = []
    for s in range(duration_s):
        rows.append({
            'clip_name': clip_name,
            'second': s,
            'occlusion_present': 1 if s in occluded else 0,
        })
    return rows


# ---------------------------------------------------------------------------
# Name cleaning
# ---------------------------------------------------------------------------

def clean_name(name: str) -> str:
    """
    Lower-case, replace spaces/special chars with underscores,
    strip leading [TAGS], collapse multiple underscores.
    """
    # Remove leading tag like [TISSUES] or [TOOLS]
    name = re.sub(r'^\[.*?\]\s*', '', name.strip())
    name = name.lower()
    # Replace any non-alphanumeric (except hyphens) with underscore
    name = re.sub(r'[^a-z0-9\-]', '_', name)
    name = re.sub(r'_+', '_', name).strip('_')
    return name


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def process(rows: list[dict]) -> list[dict]:
    """
    rows: list of dicts with keys matching the CSV columns (already lower-cased).
    Returns expanded per-second rows.
    """
    output = []
    skipped = []

    for row in rows:
        raw_name     = row.get('name', '')
        raw_duration = row.get('duration', '')
        raw_occ      = row.get('tool_tissue_interaction_occlusion', '')

        duration_s = parse_duration_seconds(raw_duration)
        if duration_s is None:
            skipped.append(raw_name)
            continue

        clip_name = clean_name(raw_name)
        intervals = parse_occlusion_intervals(raw_occ)
        output.extend(expand_to_seconds(clip_name, duration_s, intervals))

    if skipped:
        print(f"[INFO] Skipped {len(skipped)} full/unclipped videos: "
              f"{skipped[:5]}{'...' if len(skipped) > 5 else ''}",
              file=sys.stderr)

    return output


def load_csv(path: str) -> list[dict]:
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        # Normalise headers: lowercase, spaces→underscores
        rows = []
        for row in reader:
            clean = {
                re.sub(r'[\s\-]+', '_', k.strip().lower()): v
                for k, v in row.items()
            }
            rows.append(clean)
    return rows


def write_csv(path: str, rows: list[dict]) -> None:
    if not rows:
        print("[WARN] No output rows generated.", file=sys.stderr)
        return
    with open(path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=['clip_name', 'second', 'occlusion_present'])
        writer.writeheader()
        writer.writerows(rows)
    print(f"[OK] Wrote {len(rows)} rows to {path}")


# ---------------------------------------------------------------------------
# Hard-coded sample data (mirrors the spreadsheet — runs without a file)
# ---------------------------------------------------------------------------

SAMPLE_DATA = [
    {
        'name': 'Grid_Iron_Closure_Clip_30s_3',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \nFinger occludes needle driver complex. \n\n'
            '0:13 \u2013 0:15\nShadow of hand occludes clamp.\n\n'
            '0:14 \u2013 0:17\nNeedle driver complex occludes retractor.\n\n'
            '0:29 \u2013 0:30\nShadow occludes retractor.'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-A1037_Clip_22m58s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:02\nHand and bright light occludes forceps\n\n'
            '0:10\nStaple gun occludes forceps, forceps\n\n'
            '0:11 \u2013 0:17\nStaple gun and arm occludes forceps.\n\n'
            '0:18 \u2013 0:20\nStaple gun occludes forceps.'
        ),
        'other_notes': '',
    },
    {
        'name': 'capt1_20250612-193210_CLIP_02m30s',
        'duration': '30-sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:02\nBright light + head occludes the entire field\n\n'
            '0:04 \u2013 0:15\nBright light + head occludes retractor, needle driver, forceps\n\n'
            '0:18\nHead occludes the entire field\n\n'
            '0:22 \u2013 0:23\nBright light occludes the entire field'
        ),
        'other_notes': '',
    },
    {
        'name': '[TISSUES] capt1_20250612-193210_CLIP_08m50s',
        'duration': '30-sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:01\nFingers occludes the retractor.\n\n'
            '0:03\nFinger occludes the retractor.\n\n'
            '0:05 \u2013 0:09\nFinger occludes the tip of scissors.'
        ),
        'other_notes': '',
    },
    {
        'name': 'capt1_20250612-193210_CLIP_20m30s',
        'duration': '30-sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:12 \u2013 0:26\nHead occludes forceps, forceps.\n\n'
            '0:27\nBright light occludes staple gun, forceps\n\n'
            '0:28 \u2013 0:30\nHead occludes staple gun, forceps, forceps'
        ),
        'other_notes': '',
    },
    {
        'name': 'Grid_Iron_Closure_Clip_30s_2',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:01 \u2013 0:04\nHand occludes retractor.\n\n'
            '0:08 \u2013 0:09\nHand occludes retractor.\n\n'
            '0:11\nHand occludes retractor.\n\n'
            '0:13\nHand occludes retractor.\n\n'
            '0:15\nHand occludes retractor.'
        ),
        'other_notes': '',
    },
    {
        'name': 'capt1_20250612-193210_CLIP_03m47s',
        'duration': '30-sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:04 \u2013 0:05\nHand occludes the flat retractor.\n\n'
            '0:06\nHand occludes flat retractor.\n\n'
            '0:28\nHand occludes flat retractor.'
        ),
        'other_notes': '',
    },
    {
        'name': 'Laparotomy_8min30sec_Synced',
        'duration': '30-sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:11 \u2013 0:12\nHand occludes needle driver complex, clamp\n\n'
            '0:12 \u2013 0:13\nBody occludes needle driver complex, forceps\n\n'
            '0:18\nBody occludes needle driver complex, forceps\n\n'
            '0:20 \u2013 0:21\nBody occludes needle driver complex'
        ),
        'other_notes': '',
    },
    {
        'name': 'Grid_Iron_Closure_Clip_30s',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:13 \u2013 0:17\nHand and needle driver complex together occlude forceps.\n\n'
            '0:24 \u2013 0:26\nHand and needle driver complex occlude clamp'
        ),
        'other_notes': '',
    },
    {
        'name': 'capt1_20250612-193210_CLIP_13m40s',
        'duration': '30-sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': '0:20\nHand occludes retractor',
        'other_notes': '',
    },
    {
        'name': '[TOOLS] Laparotomy_3min49sec_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:26 \u2013 0:29\nComputer generated banner occludes retractor.'
        ),
        'other_notes': '',
    },
    {
        'name': 'Learn_How_To_Suture_random2min_resynced',
        'duration': '120 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': '0:04\nForceps occludes needle driver complex.',
        'other_notes': '',
    },
    {
        'name': 'Male_Breast_Reduction_random2min_resynced_clip3',
        'duration': '120 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:29 \u2013 0:32\nHand and forceps occlude needle driver complex'
        ),
        'other_notes': '',
    },
    {
        'name': '[TISSUES] capt1_20250407-125030_trimmed_synced_9m59s_clip',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:04\nThumb occludes flat retractor\n\n'
            '0:06 \u2013 0:09\nThumb occludes flat retractor\n\n'
            '0:10\nHand occludes retractor, retractor, forceps\n\n'
            '0:11 \u2013 0:15\nHand occludes needle driver complex, retractor, retractor, forceps, flat retractor\n\n'
            '0:16 \u2013 0:17\nA thumb occludes retractor, forceps\n\n'
            '0:18 \u2013 0:19\nThumb occludes retractor\n\n'
            '0:20 \u2013 0:22\nHand occludes flat retractor, needle driver complex, forceps\n\n'
            '0:23\nHand occludes forceps, needle driver complex\n\n'
            '0:24 \u2013 0:25\nHand occludes flat retractor, needle driver, needle, forceps.\n\n'
            '0:26\nFinger occludes retractor\n\n'
            '0:26 \u2013 0:27\nHand occludes flat retractor, needle driver, needle, forceps.\n\n'
            '0:27\nHand occludes flat retractor\n\n'
            '0:28\nHand occludes retractor\n\n'
            '0:28 \u2013 0:30\nTop of a forceps occludes retractor.'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1042_Clip_14m20s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00\nHand occludes clamp\n\n'
            '0:15\nHand occludes clamp\n\n'
            '0:17 \u2013 0:20\nHand occludes clamp\n\n'
            '0:26\nHand occludes flat retractor, clamp, clamp, clamp'
        ),
        'other_notes': '',
    },
    {
        'name': '[TISSUES] RU-1040_Clip_1m03s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:01\nHand occludes forceps, needle driver, tip of a clamp, flat retractor, second clamp\n\n'
            '0:02\nThumb occludes two clamps, flat retractor\n\n'
            '0:06 \u2013 0:09\nThumb occludes forceps, tip of a clamp\n\n'
            '0:10 \u2013 0:12\nNeedle driver occludes clamp\n\n'
            '0:13 \u2013 0:17\nForceps occludes tip of a clamp\n\n'
            '0:18\nFinger occludes tip of a clamp\n\n'
            '0:26 \u2013 0:30\nHand occludes small retractor, flat retractor, forceps, needle driver'
        ),
        'other_notes': '',
    },
    {
        'name': '[TISSUES] RU-1040_Clip_18m47s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': '0:05\nHand occludes needle driver, needle',
        'other_notes': '',
    },
    {
        'name': '[TISSUES] RU-1042_Clip_48m14s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:01\nClamp, needle driver, and needle occlude each other\n\n'
            '0:05 \u2013 0:06\nHand occludes tip of a clamp\n\n'
            '0:12\nClamp occludes retractor\n\n'
            '0:13 \u2013 0:16\nThumb occludes clamp and needle driver\n\n'
            '0:19\nClamp or hand occludes tip of needle driver\n\n'
            '0:21 \u2013 0:24\nFingers occlude retractor\n\n'
            '0:29 \u2013 0:30\nClamp occludes needle driver'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1042_Clip_08m15s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00\nFinger occludes clamp\n\n'
            '0:01 \u2013 0:02\nFingers occlude two clamps\n\n'
            '0:03 \u2013 0:05\nFingers occlude two clamps, forceps, needle driver complex\n\n'
            '0:06\nNeedle driver complex occludes one clamp; finger occludes the other clamp\n\n'
            '0:08 \u2013 0:14\nHand occludes two clamps, flat retractor\n\n'
            '0:17\nFingers occlude two clamps'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1029_Anesthesia_Pole_clip_2m45s',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:01 \u2013 0:05\nTissue occludes needle driver complex, forceps\n\n'
            '0:05 \u2013 0:06\nHand occludes needle driver complex\n\n'
            '0:07\nHand occludes flat retractor\n\n'
            '0:09 \u2013 0:14\nHand and bright light occlude retractor\n\n'
            '0:19 \u2013 0:22\nTissue and hand occlude needle driver complex\n\n'
            '0:23 \u2013 0:24\nHand occludes both retractors\n\n'
            '0:27 \u2013 0:28\nNeedle driver complex occludes retractor'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1026_Anesthesia_Pole_clip_11m40s',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:01\nHand occludes sponge.\n\n'
            '0:06\nHand occludes sponge, tissue.\n\n'
            '0:07\nHand occludes surgeon\'s hand (tool)'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1024_Tripod_Clip2',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': '0:05 \u2013 0:30\nBack occludes the entire field of view',
        'other_notes': '',
    },
    {
        'name': 'capt1_20250407-125030_clip_28m45s',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:11 \u2013 0:13\nHand occludes forceps, needle driver complex\n\n'
            '0:17 \u2013 0:22\nThumb occludes tip of forceps'
        ),
        'other_notes': '',
    },
    {
        'name': 'capt1_20250407-125030_clip_17m30s_synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:19\nForceps occludes retractor.\n\n'
            '0:25 \u2013 0:26\nForceps occludes retractor.'
        ),
        'other_notes': '',
    },
    {
        'name': 'capt1_20250407-125030_clip_33m45s_FIXED',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:11 \u2013 0:12\nFingers occlude forceps.\n\n'
            '0:15\nFinger occludes forceps and needle driver complex.'
        ),
        'other_notes': '',
    },
    {
        'name': '[TISSUES] RU-1024_Tripod_30sec_Clip',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:07\nArm occludes the needle driver, needle.\n\n'
            '0:19 \u2013 0:20\nShoulder occludes needle driver, needle, forceps.\n\n'
            '0:28\nThumb briefly occludes needle driver, needle and forceps.'
        ),
        'other_notes': '',
    },
    {
        'name': '[TISSUES] RU-1040_Clip_10m46s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:08\nHand occludes flat retractor, tip of retractor, tip of forceps.\n\n'
            '0:09\nShoulder occludes forceps; hand occludes both retractors.\n\n'
            '0:11 \u2013 0:16\nArm occludes forceps, both retractors.\n\n'
            '0:19\nNeedle driver occludes forceps.\n\n'
            '0:20 \u2013 0:24\nNeedle driver occludes flat retractor.\n\n'
            '0:28\nSponge occludes retractor.'
        ),
        'other_notes': '',
    },
    {
        'name': '[TISSUES] RU-1042_Clip_30m38s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:03 \u2013 0:06\nHand occludes retractor, retractor\n\n'
            '0:08\nFingers occlude suction\n\n'
            '0:15 \u2013 0:20\nHand occludes retractor, retractor, forceps\n\n'
            '0:20 \u2013 0:29\nHand occludes retractor, retractor, forceps, needle driver, needle'
        ),
        'other_notes': '',
    },
    {
        'name': '[TISSUES] RU-1050_Clip_35m25s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:15 \u2013 0:16\nSponge and hand occlude retractor\n\n'
            '0:20 \u2013 0:22\nHand and shadow occlude wound\n\n'
            '0:23\nShoulder occludes retractor\n\n'
            '0:23 \u2013 0:30\nHand occludes retractor'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1050_Clip_42m59s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:02 \u2013 0:04\nHand occludes retractor, forceps\n\n'
            '0:05 \u2013 0:15\nTissue occludes needle driver complex\n\n'
            '0:09 \u2013 0:14\nHand occludes forceps, retractor, needle driver complex\n\n'
            '0:15\nRetractor occluded\n\n'
            '0:18\nRetractor occluded\n\n'
            '0:25 \u2013 0:26\nTissue occludes needle driver complex\n\n'
            '0:27\nTissue occludes forceps, needle driver complex\n\n'
            '0:28 \u2013 0:30\nHand occludes retractor; tissue occludes forceps, needle driver complex'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-A1037_Clip_15m10s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:04\nShoulder occludes field of view\n\n'
            '0:05 \u2013 0:07\nHand occludes tool\u2013tissue interactions\n\n'
            '0:08 \u2013 0:23\nArm occludes field of view\n\n'
            '0:26 \u2013 0:30\nHand and arm occlude retractor'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-A1048_Clip_18m59s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:01\nBright light occludes needle\u2013syringe complex\n\n'
            '0:04 \u2013 0:06\nArm occludes needle\u2013syringe complex\n\n'
            '0:10 \u2013 0:12\nArm occludes needle\u2013syringe complex'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-A1048_Clip_9m01s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:02\nHand occludes retractor, forceps, needle driver complex\n\n'
            '0:09 \u2013 0:14\nHand and arm occlude forceps, retractor\n\n'
            '0:19 \u2013 0:20\nForceps occludes retractor\n\n'
            '0:22\nForceps occludes retractor\n\n'
            '0:24\nNeedle driver complex occludes retractor\n\n'
            '0:28 \u2013 0:30\nWrist occludes forceps, retractor'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-A1037_Clip_23m02s_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:07\nStaple gun occludes forceps, forceps\n\n'
            '0:15 \u2013 0:16\nStaple gun occludes forceps, forceps\n\n'
            '0:17 \u2013 0:20\nBright light occludes forceps, forceps\n\n'
            '0:24\nHand occludes forceps, forceps'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1052_Tripod_Video_Clip_09m10s_ENCORD_READY',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:01 \u2013 0:02\nHands occlude other hands\n\n'
            '0:05 \u2013 0:06\nLeft hand occludes right hand; right hand occludes left hand\n\n'
            '0:11\nHands occlude sponge\n\n'
            '0:18 \u2013 0:20\nHands occluded by irrigator bucket, sponge\n\n'
            '0:21 \u2013 0:30\nRight hand occludes left hand'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1058_Anesthesia_Pole_Video_Clip_02m40s_ENCORD_READY',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:02\nFinger occludes tip of forceps\n\n'
            '0:01\nForceps occludes tip of retractor\n\n'
            '0:16\nHand occludes tip of flat retractor\n\n'
            '0:27\nForceps occludes tip of flat retractor'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1058_Anesthesia_Pole_Video_Clip_09m01s_ENCORD_READY',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': '0:17 \u2013 0:22\nNeedle driver complex occludes flat retractor.',
        'other_notes': '',
    },
    {
        'name': 'RU-1058_Anesthesia_Pole_Video_Clip_20m41s_ENCORD_READY',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:01\nFlat retractor occludes retractor, needle driver, forceps\n\n'
            '0:02\nFlat retractor occludes retractor\n\n'
            '0:03\nFlat retractor occludes retractor, suction\n\n'
            '0:05 \u2013 0:07\nFlat retractor occludes forceps, retractor\n\n'
            '0:08 \u2013 0:20\nFlat retractor occludes retractor, needle driver, needle driver complex\n\n'
            '0:21 \u2013 0:28\nHead occludes flat retractor, retractor, needle driver complex\n\n'
            '0:29 \u2013 0:30\nFlat retractor occludes retractor, needle driver complex'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1052_Anesthesia_Pole_Clip_00m9s_ENCORD_READY',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:09 \u2013 0:19\nHand occlude forceps, electrocautery.\n\n'
            '0:21\nFingers occlude forceps.'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1052_Anesthesia_Pole_Clip_31m39s_ENCORD_READY',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:07\nArm and hand occlude flat retractor\n\n'
            '0:11\nHand occludes flat retractor, retractor\n\n'
            '0:12 \u2013 0:14\nArm occludes flat retractor, retractor, needle driver complex\n\n'
            '0:18 \u2013 0:19\nArm occludes flat retractor, retractor\n\n'
            '0:20 \u2013 0:23\nArm occludes flat retractor, retractor, needle driver complex, forceps\n\n'
            '0:30\nRetractor occluded'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1052_Tripod_Video_Clip_00m01s_ENCORD_READY',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:07 \u2013 0:11\nMaroon object occludes field of view\n\n'
            '0:12 \u2013 0:13\nBright light occludes wound/tissue'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1052_Anesthesia_Pole_Clip_09m10s_ENCORD_READY',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:03\nHands occlude sponge\n\n'
            '0:05\nHands occlude sponge\n\n'
            '0:14\nHands occlude sponge\n\n'
            '0:17\nHands occlude sponge\n\n'
            '0:21\nHands occlude sponge\n\n'
            '0:22 \u2013 0:23\nBright light occludes finger'
        ),
        'other_notes': '',
    },
    {
        'name': 'Appendicitis_11min30sec_Synced',
        'duration': '30 sec',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': 'No occlusion',
        'other_notes': '',
    },
    {
        'name': 'Tummy_Tuck_random2min_resynced',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:19 \u2013 0:24\nArtificial banner occludes clamp\n\n'
            '0:27\nNeedle driver complex occludes clamp\n\n'
            '0:29 \u2013 0:30\nHands occlude clamp\n\n'
            '0:37\nShadow occludes clamp\n\n'
            '0:38\nNeedle driver complex occludes clamp\n\n'
            '0:39 \u2013 0:42\nShadow occludes clamp\n\n'
            '0:47\nNeedle driver complex occludes clamp\n\n'
            '1:14 \u2013 1:16\nNeedle driver complex occludes clamp\n\n'
            '1:19 \u2013 1:23\nNeedle driver complex occludes clamp\n\n'
            '1:36 \u2013 1:38\nClamp occluded due to absence of illumination\n\n'
            '1:40 \u2013 1:41\nHand occludes clamp'
        ),
        'other_notes': '',
    },
    {
        'name': 'Male_Breast_Reduction_random2min_resynced_clip1',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '1:01\nForceps occludes needle driver complex.\n\n'
            '1:43 \u2013 1:51\nHand occludes forceps.'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1067_Anesthesia_Pole_clip_12m34s',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': '0:00\nHand occludes flat retractor.',
        'other_notes': '',
    },
    {
        'name': 'Cedars_2_Synced_Last50min_Clip30s',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:04 \u2013 0:11\nDeep tissue occludes needle driver complex.\n\n'
            '0:15 \u2013 0:22\nDeep tissue occludes needle driver complex, forceps\n\n'
            '0:27\nHand and sponge occlude retractor, retractor, retractor'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-A1037_Clip_20m04s_Synced',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': 'no occlusion',
        'other_notes': '',
    },
    {
        'name': 'RU-A1020_Clip_1m39s_Synced',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:10 \u2013 0:13\nHand occludes flat retractor\n\n'
            '0:18\nCurtain occludes retractor\n\n'
            '0:19\nArm occludes retractor\n\n'
            '0:20 \u2013 0:25\nHand occludes suction\n\n'
            '0:25\nHand holding flat retractor occludes retractor\n\n'
            '0:27 \u2013 0:28\nHand and flat retractor occlude retractor'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1058_Anesthesia_Pole_Video_Clip_39m43s_ENCORD_READY',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:25 \u2013 0:28\nHand occludes forceps.\n\n'
            '0:29 \u2013 0:30\nBody occludes entire field of view.'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1058_Tripod_Video_Clip_09m01s_ENCORD_READY',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00\nTissue occludes forceps, needle driver complex; thumb occludes flat retractor\n\n'
            '0:01 \u2013 0:30\nThumb occludes flat retractor\u2013wound interaction\n\n'
            '0:07 \u2013 0:08\nNeedle driver complex occludes forceps\n\n'
            '0:27 \u2013 0:28\nHand occludes flat retractor\n\n'
            '0:28 \u2013 0:30\nSponge occludes flat retractor'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-1058_Tripod_Video_Clip_02m40s_ENCORD_READY',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00 \u2013 0:03\nFlat retractor occludes needle driver complex, possible forceps\n\n'
            '0:12 \u2013 0:19\nHand occludes forceps, needle driver complex\n\n'
            '0:19 \u2013 0:20\nFlat retractor occludes forceps, needle driver complex\n\n'
            '0:21\nFlat retractor occludes forceps'
        ),
        'other_notes': '',
    },
    {
        'name': 'RU-A1037_Clip_17m52s_Synced',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': (
            '0:00\nBright light occludes sponge\n\n'
            '0:01 \u2013 0:02\nSponge and hand occlude syringe, suction\n\n'
            '0:03\nSponge occludes syringe, suction\n\n'
            '0:04\nSponge occludes syringe\n\n'
            '0:06 \u2013 0:18\nBright light occludes sponge, hand\n\n'
            '0:28\nHand occludes syringe'
        ),
        'other_notes': '',
    },
    {
        'name': 'Tummy_Tuck_random2min_resynced_clip2',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': '1:50\nHand occludes needle driver complex.',
        'other_notes': '',
    },
    {
        'name': 'Mastectomy_Reconstruction_2min_clip',
        'duration': 'Clip',
        'labeler_initials': 'AB',
        'tool_tissue_interaction_occlusion': 'no occlusion',
        'other_notes': '',
    },
    # Unlabelled clips (no duration info usable)
    {'name': '[TISSUES] RU-1118_Anesthesia_Pole_Clip_13m56s_FIXED', 'duration': 'Clip', 'labeler_initials': '', 'tool_tissue_interaction_occlusion': '', 'other_notes': ''},
    {'name': '[TISSUES] RU-1121_Anesthesia_Pole_Clip_6m09s_FIXED',  'duration': 'Clip', 'labeler_initials': '', 'tool_tissue_interaction_occlusion': '', 'other_notes': ''},
    {'name': '[TISSUES] RU-1118_Anesthesia_Pole_Clip_8m17s_FIXED',  'duration': 'Clip', 'labeler_initials': '', 'tool_tissue_interaction_occlusion': '', 'other_notes': ''},
    {'name': '[TISSUES] RU-1125_Anesthesia_Pole_clip_0m0s',         'duration': 'Clip', 'labeler_initials': '', 'tool_tissue_interaction_occlusion': '', 'other_notes': ''},
    {'name': '[TISSUES] RU-1125_Anesthesia_Pole_clip_23m22s',        'duration': 'Clip', 'labeler_initials': '', 'tool_tissue_interaction_occlusion': '', 'other_notes': ''},
]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Convert occlusion labels to per-second binary CSV.')
    parser.add_argument('--input',  default=None,
                        help='Path to input CSV (exported from spreadsheet). '
                             'If omitted, built-in sample data is used.')
    parser.add_argument('--output', default='occlusion_per_second.csv',
                        help='Output CSV path (default: occlusion_per_second.csv)')
    args = parser.parse_args()

    if args.input:
        rows = load_csv(args.input)
    else:
        print('[INFO] No --input given; using built-in sample data.', file=sys.stderr)
        rows = SAMPLE_DATA

    output_rows = process(rows)
    write_csv(args.output, output_rows)

    # Quick summary
    if output_rows:
        total = len(output_rows)
        occ   = sum(r['occlusion_present'] for r in output_rows)
        print(f'[SUMMARY] {total} second-rows across '
              f'{len(set(r["clip_name"] for r in output_rows))} clips. '
              f'Occluded: {occ}/{total} ({100*occ/total:.1f}%)')