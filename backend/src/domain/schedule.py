"""Schedule overlapping wipe zones so the worst-case wiped target area is maximal.

A board only reports the total residual area across its overlapping wipe
zones. Micro-zone readings (specks, drag, coverage) classify into the
approved residue profiles with the approved centroids and the original
fitted scaling. Coverage bounds how much residue a micro-zone can still
hold, so readings stay consistent only while a board's measured total does
not exceed the summed coverage. The planner fills the remaining
workstations with wipe zones so the target area guaranteed to be wiped in
the worst case is maximal. Claimed zones keep their workstations and stop
counting as new gain, and overlaps between newly issued zones count once.
"""
from itertools import combinations
from math import comb, sqrt

from src.domain.numeric import number


EXACT_COMBINATION_LIMIT = 6000
TOLERANCE = 1e-6


def classify(reading, scaling, centroids):
    """Assign one reading to the nearest approved centroid in the original scale."""
    fields = scaling["fields"]
    vector = [float(reading[field]) for field in fields]
    distances = []
    for centroid in centroids:
        anchor = [float(centroid[field]) for field in fields]
        distances.append(sqrt(sum(
            ((value - center) / scale) ** 2
            for value, center, scale in zip(vector, anchor, scaling["std"])
        )))
    index = min(range(len(distances)), key=lambda i: (distances[i], i))
    ordered = sorted(distances)
    ratio = ordered[0] / ordered[1] if len(ordered) > 1 and ordered[1] > 0 else 0.0
    return {
        "residue_profile": centroids[index]["residue_profile"],
        "centroid_distance": number(distances[index]),
        "boundary_ratio": number(ratio),
    }


def build_zones(board, positions, zone_size, zone_step):
    """Overlapping wipe zones as sliding windows over a board's measured positions."""
    ordered = sorted({int(position) for position in positions})
    zones = []
    for first in range(0, len(ordered), zone_step):
        window = ordered[first:first + zone_size]
        zones.append({
            "zone_id": f"{board}#{window[0]:03d}-{window[-1]:03d}",
            "start": window[0],
            "end": window[-1],
            "positions": window,
        })
    return zones


def _best_subsets(covers, k_max):
    """best[j] holds the largest union coverage using exactly j of the zones."""
    count = len(covers)
    k_max = min(k_max, count)
    best = [(0.0, ())]
    if sum(comb(count, j) for j in range(1, k_max + 1)) <= EXACT_COMBINATION_LIMIT:
        for j in range(1, k_max + 1):
            top = (0.0, ())
            for combo in combinations(range(count), j):
                merged = {}
                for index in combo:
                    merged.update(covers[index])
                gain = sum(merged.values())
                if gain > top[0] + 1e-9:
                    top = (gain, combo)
            best.append(top)
        return best, "exact"
    merged = {}
    chosen = []
    available = list(range(count))
    for _ in range(k_max):
        pick = max(available, key=lambda i: (
            sum(cov for pos, cov in covers[i].items() if pos not in merged), -i))
        available.remove(pick)
        chosen.append(pick)
        merged.update(covers[pick])
        best.append((sum(merged.values()), tuple(sorted(chosen))))
    return best, "greedy"


def _rank(entry):
    gain, chosen = entry
    canonical = tuple(sorted(f"{board}:{index}" for board, combo in chosen for index in combo))
    return (-round(gain, 9), len(canonical), canonical)


def _combine(boards_best, k):
    """Pick a zone count per board so the total gain within k workstations is maximal."""
    dp = [(0.0, ())] + [None] * k
    for board, best in boards_best:
        updated = list(dp)
        for used, entry in enumerate(dp):
            if entry is None:
                continue
            for extra in range(1, min(k - used, len(best) - 1) + 1):
                gain, combo = best[extra]
                candidate = (entry[0] + gain, entry[1] + ((board, combo),))
                if updated[used + extra] is None or _rank(candidate) < _rank(updated[used + extra]):
                    updated[used + extra] = candidate
        dp = updated
    return min((entry for entry in dp if entry is not None), key=_rank)


def plan_shift(boards, claimed, capacity, selected_profiles, scaling, centroids, zone_size, zone_step):
    """Fill the remaining workstations with wipe zones for the worst-case target area.

    ``boards`` maps each board to its latest pre-wipe record: the measured
    total residual area and the micro-zone readings. ``claimed`` maps each
    board to the zones already claimed, which keep their workstations and
    stop counting as new gain. Returns the plan snapshot.
    """
    selected = set(selected_profiles)
    violations = []
    per_board = {}
    for board in sorted(boards):
        record = boards[board]
        coverage = {}
        targets = set()
        for reading in record["readings"]:
            position = int(reading["position"])
            coverage[position] = float(reading["coverage_pct"])
            profile = classify({
                "residue_area_pct": reading["coverage_pct"],
                "speck_count": reading["speck_count"],
                "cloth_drag_n": reading["cloth_drag_n"],
            }, scaling, centroids)["residue_profile"]
            if profile in selected:
                targets.add(position)
        ceiling = sum(coverage.values())
        total = float(record["total_residue_area"])
        if total > ceiling + TOLERANCE * max(1.0, ceiling):
            violations.append({
                "board": board,
                "total_residue_area": number(total),
                "coverage_ceiling": number(ceiling),
            })
        claimed_positions = set()
        for zone in claimed.get(board, []):
            claimed_positions.update(p for p in zone["positions"] if p in coverage)
        fresh = targets - claimed_positions
        zones = []
        for zone in build_zones(board, coverage, zone_size, zone_step):
            cover = {p: coverage[p] for p in zone["positions"] if p in fresh}
            zones.append({**zone, "cover": cover})
        per_board[board] = {
            "zones": zones,
            "slack": max(0.0, ceiling - total),
            "claimed_target": sum(coverage[p] for p in targets & claimed_positions),
        }
    claimed_count = sum(len(zones) for zones in claimed.values())
    remaining = max(0, capacity - claimed_count)
    if claimed_count > capacity:
        violations.append({"board": None, "claimed_workstations": claimed_count, "capacity": capacity})
    solver = "exact"
    boards_best = []
    for board in sorted(per_board):
        covers = [zone["cover"] for zone in per_board[board]["zones"]]
        best, mode = _best_subsets(covers, remaining)
        if mode != "exact":
            solver = mode
        boards_best.append((board, best))
    chosen = _combine(boards_best, remaining)[1] if boards_best else ()
    board_gain = {board: 0.0 for board in per_board}
    items = []
    for board, combo in chosen:
        zones = per_board[board]["zones"]
        merged = {}
        for index in combo:
            merged.update(zones[index]["cover"])
        board_gain[board] = sum(merged.values())
        for index in combo:
            zone = zones[index]
            items.append({
                "zone_id": zone["zone_id"],
                "board": board,
                "start": zone["start"],
                "end": zone["end"],
                "positions": list(zone["positions"]),
                "target_positions": sorted(zone["cover"]),
                "cover": [[p, number(zone["cover"][p])] for p in sorted(zone["cover"])],
                "new_target_coverage": number(sum(zone["cover"].values())),
            })
    items.sort(key=lambda item: item["zone_id"])
    totals_boards = {}
    worst_total = 0.0
    for board in sorted(per_board):
        slack = per_board[board]["slack"]
        worst = max(0.0, board_gain[board] - slack)
        worst_total += worst
        totals_boards[board] = {
            "slack_coverage": number(slack),
            "new_target_coverage": number(board_gain[board]),
            "worst_case_new_target_area": number(worst),
        }
    return {
        "feasible": not violations,
        "violations": violations,
        "solver": solver,
        "capacity": capacity,
        "claimed_workstations": claimed_count,
        "remaining_workstations": remaining,
        "selected_profiles": sorted(selected),
        "items": items,
        "claimed": [],
        "totals": {
            "new_target_coverage": number(sum(board_gain.values())),
            "worst_case_new_target_area": number(worst_total),
            "claimed_target_coverage": number(sum(per_board[b]["claimed_target"] for b in per_board)),
            "boards_served": len({item["board"] for item in items}),
            "boards": totals_boards,
        },
        "claimed_cover": {board: [] for board in per_board},
        "pre_plan_claimed_target": {board: number(per_board[board]["claimed_target"]) for board in per_board},
    }


def apply_claim(snapshot, zone_id):
    """Mark an issued zone as claimed. Claims never re-plan the remaining zones."""
    item = next((entry for entry in snapshot["items"] if entry["zone_id"] == zone_id), None)
    if item is None:
        return None
    plan = dict(snapshot)
    plan["items"] = [entry for entry in snapshot["items"] if entry["zone_id"] != zone_id]
    claimed_cover = {board: dict(pairs) for board, pairs in snapshot["claimed_cover"].items()}
    claimed_cover.setdefault(item["board"], {}).update(dict(item["cover"]))
    boards = {board: dict(totals) for board, totals in snapshot["totals"]["boards"].items()}
    pre_plan = snapshot["pre_plan_claimed_target"]
    new_total = 0.0
    worst_total = 0.0
    claimed_total = 0.0
    for board, totals in boards.items():
        covered = {}
        for entry in plan["items"]:
            if entry["board"] == board:
                covered.update(dict(entry["cover"]))
        for position in claimed_cover.get(board, {}):
            covered.pop(position, None)
        gain = sum(covered.values())
        worst = max(0.0, gain - totals["slack_coverage"])
        totals["new_target_coverage"] = number(gain)
        totals["worst_case_new_target_area"] = number(worst)
        new_total += gain
        worst_total += worst
        claimed_total += pre_plan.get(board, 0.0) + sum(claimed_cover.get(board, {}).values())
    plan["claimed_cover"] = {
        board: [[position, cov] for position, cov in sorted(pairs.items())]
        for board, pairs in claimed_cover.items()
    }
    plan["claimed_workstations"] = snapshot["claimed_workstations"] + 1
    plan["remaining_workstations"] = max(0, snapshot["remaining_workstations"] - 1)
    plan["totals"] = {
        **snapshot["totals"],
        "new_target_coverage": number(new_total),
        "worst_case_new_target_area": number(worst_total),
        "claimed_target_coverage": number(claimed_total),
        "boards_served": len({entry["board"] for entry in plan["items"]}),
        "boards": boards,
    }
    return plan
