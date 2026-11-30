"""Deterministic checks, so numbers are never left to the language model.

Rules are grouped by jurisdiction ("england": Approved Documents K and M; "iran": Iran National Building
Regulations, Topic 4, 1396 edition). The caller picks the jurisdiction, normally from the project location.

Every limit below is copied from the Approved Document named in `sources`; the tests check each
one against the text of the ingested chunk, so a wrong transcription fails the build.
"""
from __future__ import annotations
import math

# Approved Document K (2013), Table 1.1 Rise and going; note 1 (max pitch 42 deg, private stair);
# footnote * (2R + G between 550 and 700 mm).
STAIRS = {
    "private": {"rise": (150, 220), "going": (220, 300), "max_pitch": 42.0},
    "utility": {"rise": (150, 190), "going": (250, 400), "max_pitch": None},
    "general_access": {"rise": (150, 170), "going": (250, 400), "max_pitch": None},
}

# Approved Document K (2013), Diagram 3.1 Minimum guarding heights (mm).
GUARDING = {
    "dwelling_stair_landing": (900, "Single family dwellings: stairs, landings, ramps, edges of internal floors"),
    "dwelling_balcony_roof_edge": (1100, "Single family dwellings: external balconies, including Juliette balconies, and edges of roof"),
    "residential_flight": (900, "Residential, institutional, educational, office and public buildings: flights"),
    "residential_other": (1100, "Residential, institutional, educational, office and public buildings: other locations"),
    "retail_flight": (900, "Retail: flights"),
    "retail_other": (1100, "Retail: other locations"),
    "opening_window": (800, "Glazing in all buildings: at opening windows"),
}
GUARD_LOCATIONS = list(GUARDING)

# Approved Document M Vol 1, Table 1.1 (M4(1)) and Table 2.1 (M4(2)): doorway clear opening width
# against corridor clear passageway width. Rows for an approach that is not head-on:
NOT_HEAD_ON = [(800, 900), (775, 1050), (750, 1200)]   # (min door width, min corridor width)
HEAD_ON = (750, 900)
DOOR_TABLE = {"M4(1)": "M1:Table 1.1", "M4(2)": "M1:Table 2.1"}


JURISDICTIONS = ["england", "iran"]

# Iran National Building Regulations, Topic 4 (Mabhas 4), 1396 edition.
IR_STAIR = {"min_going": 280, "two_r_plus_g": (630, 640), "min_headroom": 2050}      # 4-5-1-7-1, 4-5-1-7-6
IR_GUARD = {"stair": 900, "floor_edge": 1100}                                        # 4-9-9-1-1
IR_GUARD_LOCATIONS = {"dwelling_stair_landing": "stair", "residential_flight": "stair", "retail_flight": "stair",
                      "dwelling_balcony_roof_edge": "floor_edge", "residential_other": "floor_edge",
                      "retail_other": "floor_edge", "opening_window": "floor_edge"}
IR_MAIN_DOOR = 900                                                                   # 4-5-1-5-1
IR_DWELLING_CORRIDOR = 900                                                           # 4-7-1-1-6


def _jur(j):
    j = (j or "england").lower()
    if j not in JURISDICTIONS:
        raise ValueError(f"jurisdiction must be one of {JURISDICTIONS}; no rules are loaded for {j!r}")
    return j


def _num(name: str, v) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {v!r}")
    if not 0 < x < 10000:
        raise ValueError(f"{name}={x} mm is outside a plausible range")
    return x


def check_stair(stair_type: str, rise_mm, going_mm, jurisdiction: str = "england") -> dict:
    if _jur(jurisdiction) == "iran":
        r, g = _num("rise_mm", rise_mm), _num("going_mm", going_mm)
        lo, hi = IR_STAIR["two_r_plus_g"]
        fails = []
        if g < IR_STAIR["min_going"]:
            fails.append(f"going {g:g} mm is below the {IR_STAIR['min_going']} mm minimum")
        if not lo <= 2 * r + g <= hi:
            fails.append(f"G + 2R = {2 * r + g:g} mm is outside {lo}-{hi} mm")
        return {"compliant": not fails, "failures": fails, "jurisdiction": "iran",
                "values": {"rise_mm": r, "going_mm": g, "two_r_plus_g_mm": 2 * r + g},
                "limits": {"min_going_mm": IR_STAIR["min_going"], "two_r_plus_g_mm": (lo, hi)},
                "notes": ["Mabhas 4 sets the rise only through G + 2R; there is no separate maximum rise."],
                "sources": ["IR4:4-5-1-7-1"]}
    if stair_type not in STAIRS:
        raise ValueError(f"stair_type must be one of {list(STAIRS)}")
    r, g = _num("rise_mm", rise_mm), _num("going_mm", going_mm)
    lim = STAIRS[stair_type]
    fails, notes = [], []
    lo, hi = lim["rise"]
    if not lo <= r <= hi:
        fails.append(f"rise {r:g} mm is outside {lo}-{hi} mm")
    lo, hi = lim["going"]
    if not lo <= g <= hi:
        fails.append(f"going {g:g} mm is outside {lo}-{hi} mm")
    two_r_g = 2 * r + g
    if not 550 <= two_r_g <= 700:
        fails.append(f"2R + G = {two_r_g:g} mm is outside 550-700 mm")
    pitch = math.degrees(math.atan2(r, g))
    if lim["max_pitch"] and pitch > lim["max_pitch"]:
        fails.append(f"pitch {pitch:.1f} deg exceeds {lim['max_pitch']:g} deg")
    if stair_type == "private":
        notes.append("External tapered steps in dwellings need a going of at least 280 mm (Table 1.1 note 2).")
    return {"compliant": not fails, "failures": fails, "notes": notes,
            "values": {"rise_mm": r, "going_mm": g, "two_r_plus_g_mm": two_r_g, "pitch_deg": round(pitch, 1)},
            "limits": {"rise_mm": lim["rise"], "going_mm": lim["going"], "two_r_plus_g_mm": (550, 700),
                       "max_pitch_deg": lim["max_pitch"]},
            "sources": ["K:Table 1.1"]}


def check_door(category: str, clear_width_mm, corridor_width_mm, approach: str = "not head-on",
               jurisdiction: str = "england", door_role: str = "internal") -> dict:
    if _jur(jurisdiction) == "iran":
        d, c = _num("clear_width_mm", clear_width_mm), _num("corridor_width_mm", corridor_width_mm)
        fails, notes, sources = [], [], ["IR4:4-7-1-1-6"]
        if c < IR_DWELLING_CORRIDOR:
            fails.append(f"corridor {c:g} mm is below the {IR_DWELLING_CORRIDOR} mm minimum inside a dwelling")
        if door_role == "main_entrance":
            sources.append("IR4:4-5-1-5-1")
            if d < IR_MAIN_DOOR:
                fails.append(f"main entrance door {d:g} mm clear is below the {IR_MAIN_DOOR} mm minimum")
        else:
            notes.append("Mabhas 4 sets no clear width for internal room doors; only the corridor was checked.")
        return {"compliant": not fails, "failures": fails, "notes": notes, "jurisdiction": "iran", "sources": sources}
    if category not in DOOR_TABLE:
        raise ValueError(f"category must be one of {list(DOOR_TABLE)}")
    if approach not in ("head-on", "not head-on"):
        raise ValueError("approach must be 'head-on' or 'not head-on'")
    d, c = _num("clear_width_mm", clear_width_mm), _num("corridor_width_mm", corridor_width_mm)
    if approach == "head-on":
        need_door, need_corr = HEAD_ON
        ok = d >= need_door and c >= need_corr
        why = [] if ok else [f"head-on approach needs a door of at least {need_door} mm and a corridor of at least {need_corr} mm"]
    else:
        rows = [(dw, cw) for dw, cw in NOT_HEAD_ON if d >= dw]
        if not rows:
            ok, need_corr = False, None
            why = [f"clear opening {d:g} mm is below the 750 mm minimum in the table"]
        else:
            need_corr = min(cw for _, cw in rows)     # the widest door row this door qualifies for
            ok = c >= need_corr
            why = [] if ok else [f"a {d:g} mm door approached not head-on needs a corridor of at least {need_corr} mm (has {c:g} mm)"]
    sources = [DOOR_TABLE[category]]
    if category == "M4(2)":
        sources.append("M1:2.22")
    return {"compliant": ok, "failures": why, "required_corridor_mm": need_corr,
            "notes": ["A standard 826 mm leaf up to 44 mm thick is deemed to give a 775 mm clear opening (table note)."],
            "sources": sources}


def check_guarding(location: str, height_mm, jurisdiction: str = "england") -> dict:
    if _jur(jurisdiction) == "iran":
        h = _num("height_mm", height_mm)
        kind = IR_GUARD_LOCATIONS.get(location)
        if kind is None:
            raise ValueError(f"location must be one of {GUARD_LOCATIONS}")
        need = IR_GUARD[kind]
        ok = h >= need
        return {"compliant": ok, "failures": [] if ok else [f"guarding {h:g} mm is below the {need} mm minimum"],
                "required_mm": need, "jurisdiction": "iran",
                "applies_to": "above a step nosing" if kind == "stair" else "above a floor, balcony or roof edge",
                "notes": ["Guarding is required where the drop exceeds 700 mm (4-5-1-11-1); gaps must not exceed 110 mm."],
                "sources": ["IR4:4-9-9-1-1", "IR4:4-5-1-11-1"]}
    if location not in GUARDING:
        raise ValueError(f"location must be one of {GUARD_LOCATIONS}")
    h = _num("height_mm", height_mm)
    need, desc = GUARDING[location]
    ok = h >= need
    return {"compliant": ok, "failures": [] if ok else [f"guarding {h:g} mm is below the {need} mm minimum"],
            "required_mm": need, "applies_to": desc, "sources": ["K:Diagram 3.1", "K:3.2"]}
