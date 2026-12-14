# -*- coding: utf-8 -*-
"""Pure helpers for the gabion cut experiment.

The panel code is the dimension store (`Gab4.5-1800-900` is 4.5 mm gauge,
1800 mm long, 900 mm high). The module adds real fields, but the parser stays
the source of truth for a code that predates the fields.

The scoring weights are experiment defaults, not production setpoints. They are
recorded in `docs/gabion-cut-model-weights.md` (root workspace) and repeated
here so a staging run can be read without the doc.
"""

import re

# A Gabion panel code: gauge prefix and two dimensions in mm.
PANEL_CODE_RE = re.compile(r"^Gab([\d.]+)-(\d+)-(\d+)$", re.IGNORECASE)

KERF_MM = 75
MIN_USABLE_OFFCUT_MM = 150

# Global-demand bias. A confirmed pick line weighs 1.0; a quotation (draft or
# quotation sent) weighs QUOTE_WEIGHT of that, because it is a strong signal but
# not a commitment. Recorded so it can be tuned against a test case.
QUOTE_WEIGHT = 0.35
# Points charged per unit of open demand for the source panel itself. Consuming
# a panel other picks need is not free.
SOURCE_DEMAND_WEIGHT = 8.0
# Points added per unit of *another* open pick that the proposed cut also
# serves (the second output, or an offcut the next pick can consume).
OTHER_DEMAND_BONUS = 12.0
# Points charged per source panel fetched and cut. Two sources are more work
# than one, even when the kerf area is smaller.
SOURCE_PANEL_COST = 10.0
# Points charged per m2 of the source panel consumed, so a larger panel is not
# free material.
MATERIAL_PER_M2 = 10.0
# Points charged per m2 of lost material (kerf, plus a remainder below the
# usable threshold).
WASTE_AREA_WEIGHT = 10.0
# Points added when the remainder becomes a usable offcut that an open pick can
# cut from.
OFFCUT_DEMAND_BONUS = 20.0


def parse_panel_code(code):
    """Return `(gauge, length_mm, height_mm)` for a panel code, else None."""
    match = PANEL_CODE_RE.match((code or "").strip())
    if not match:
        return None
    gauge, length, height = match.groups()
    try:
        return float(gauge), int(length), int(height)
    except ValueError:
        return None


def panel_area_m2(length_mm, height_mm):
    return (length_mm * height_mm) / 1_000_000.0


def area_m2(dims):
    if not dims:
        return 0.0
    return panel_area_m2(dims[0], dims[1])


def pieces_along(source_mm, part_mm, kerf=KERF_MM):
    """How many `part_mm` pieces fit in `source_mm`, kerf included.

    Each cut removes `kerf`; `n` pieces need `n * (part_mm + kerf)`. The
    remainder is what is left after the last cut.
    """
    if part_mm <= 0 or source_mm <= 0:
        return 0, source_mm
    count = int(source_mm // (part_mm + kerf))
    remainder = source_mm - count * (part_mm + kerf)
    return count, remainder


def yield_options(source_dims, part_dims, kerf=KERF_MM, cover=None):
    """Every useful way a source panel can yield the part.

    `source_dims` and `part_dims` are `(length, height)` in mm. The part may be
    rotated. Options cut along one axis only (the yard's saw cuts a strip); the
    other axis is the full source dimension. When `cover` is set, only options
    that make at least that many pieces are returned.
    """
    source_l, source_h = source_dims
    part_l, part_h = part_dims
    options = []
    for rotated, (length, height) in enumerate(
        ((part_l, part_h), (part_h, part_l))
    ):
        axes = []
        if height <= source_h:
            axes.append(("length", source_l, length, source_h))
        if length <= source_l:
            axes.append(("height", source_h, height, source_l))
        for axis, source_axis, part_axis, other_axis in axes:
            max_pieces, _ = pieces_along(source_axis, part_axis, kerf)
            lowest = max(1, cover or 1)
            for pieces in range(lowest, max_pieces + 1):
                remainder = source_axis - pieces * (part_axis + kerf)
                offcut = None
                if remainder:
                    offcut = (
                        (remainder, other_axis)
                        if axis == "length"
                        else (other_axis, remainder)
                    )
                options.append({
                    "axis": axis,
                    "rotated": bool(rotated),
                    "pieces": pieces,
                    "part": (length, height),
                    "remainder": remainder,
                    "offcut": offcut,
                })
    return options


def usable_offcut(offcut_dims):
    """True when a raw remainder is big enough to rack as an offcut."""
    if not offcut_dims:
        return False
    return min(offcut_dims) >= MIN_USABLE_OFFCUT_MM


def offcut_code(offcut_dims, gauge):
    """The catalogue code for a raw offcut, or None when it is scrap.

    A stored offcut is left raw and priced at its own size (the 75 mm edge is
    lost when it is later edged), so the code is the raw remainder, e.g.
    `2100 -> 1 x 975` leaves `1050 x 750`.
    """
    if not usable_offcut(offcut_dims):
        return None
    length, height = offcut_dims
    return "Gab%s-%d-%d" % (_format_gauge(gauge), length, height)


def _format_gauge(gauge):
    value = float(gauge)
    if value.is_integer():
        return str(int(value))
    return "%g" % value


def sort_dims(dims):
    """Return a canonical `(long, short)` tuple."""
    return (max(dims), min(dims))


def score_option(option, source_qty, source_area_m2, other_demand, source_demand,
                 offcut_demand, waste_area):
    """Score one cut option. Higher is better.

    The terms are small integers so a planner can read the winner: a source
    panel costs a fetch; a source the other picks need costs
    `SOURCE_DEMAND_WEIGHT` per unit; serving another pick's demand earns
    `OTHER_DEMAND_BONUS`; a remainder that becomes an offcut another pick can
    use earns `OFFCUT_DEMAND_BONUS`.
    """
    score = 0.0
    score -= source_qty * SOURCE_PANEL_COST
    score -= source_qty * source_area_m2 * MATERIAL_PER_M2
    score -= waste_area * WASTE_AREA_WEIGHT
    score -= source_demand * SOURCE_DEMAND_WEIGHT
    if other_demand:
        score += min(option["pieces"], other_demand) * OTHER_DEMAND_BONUS
    if offcut_demand:
        score += OFFCUT_DEMAND_BONUS
    return score


def can_cut(offcut_dims, part_dims, kerf=KERF_MM):
    """True when a source/offcut can yield at least one of the part."""
    if not offcut_dims:
        return False
    return bool(yield_options(offcut_dims, part_dims, kerf))
