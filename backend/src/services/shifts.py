from src.database import pool
from src.domain import schedule
from src.enums import RunState, ShiftState, Verdict
from src.errors import Problem
from src.models import audit, datasets, reviews, runs, users
from src.models import shifts as store


def _approved_report(conn, run_id):
    run = runs.retrieve(conn, run_id)
    if run is None:
        raise Problem(404, "run_missing", "Run was not found.")
    if run["state"] != RunState.SUCCEEDED:
        raise Problem(409, "run_not_complete", "Shift planning requires a successful run.")
    review = reviews.retrieve(conn, run_id)
    if review is None or review["verdict"] != Verdict.APPROVE:
        raise Problem(409, "release_not_approved", "Shift planning requires reviewer approval.")
    diagnostics = (run["report"] or {}).get("diagnostics", {})
    scaling, centroids = diagnostics.get("scaling"), diagnostics.get("centroids")
    if not scaling or not centroids:
        raise Problem(409, "run_incompatible", "Recompute the run; its report predates shift planning.")
    return run, scaling, centroids


def _boards(conn, shift_id, seq=None):
    return {
        row["board"]: {"total_residue_area": row["total_residue_area"], "readings": row["readings"]}
        for row in store.records_upto(conn, shift_id, seq)
    }


def _claimed_zones(conn, shift_id):
    claimed = {}
    for claim in store.claims_upto(conn, shift_id):
        claimed.setdefault(claim["board"], []).append(
            {"zone_id": claim["zone_id"], "positions": claim["positions"]})
    return claimed


def _claim_summaries(conn, shift_id):
    return [
        {"claim_id": str(claim["id"]), "zone_id": claim["zone_id"], "board": claim["board"],
         "workstation": claim["workstation"], "seq": claim["seq"], "claimed_by": claim["claimed_by"]}
        for claim in store.claims_upto(conn, shift_id)
    ]


def _replan(conn, shift, scaling, centroids):
    plan = schedule.plan_shift(
        _boards(conn, shift["id"]), _claimed_zones(conn, shift["id"]),
        shift["capacity"], shift["selected_profiles"], scaling, centroids,
        shift["zone_size"], shift["zone_step"],
    )
    plan["claimed"] = _claim_summaries(conn, shift["id"])
    return plan, ShiftState.OPEN if plan["feasible"] else ShiftState.HALTED


def open_shift(data, actor, key):
    with pool.connection() as conn:
        run, scaling, centroids = _approved_report(conn, data.run_id)
        available = {centroid["residue_profile"] for centroid in centroids}
        unknown = sorted(set(data.selected_profiles) - available)
        if unknown:
            raise Problem(422, "invalid_profiles", f"Unknown residue profiles: {', '.join(unknown)}.")
        shift, created = store.insert_shift(conn, data, actor, key)
        if not created:
            if (shift["run_id"] != data.run_id or shift["capacity"] != data.capacity
                    or list(shift["selected_profiles"]) != data.selected_profiles
                    or shift["zone_size"] != data.zone_size or shift["zone_step"] != data.zone_step):
                raise Problem(409, "request_key_conflict", "Use a different idempotency key for this shift.")
            shift_id = shift["id"]
        else:
            dataset = datasets.retrieve(conn, run["dataset_id"])
            grouped = {}
            for row in dataset["rows"]:
                grouped.setdefault(row["board"], []).append(row)
            boards = {}
            for board, rows in grouped.items():
                boards[board] = {
                    "total_residue_area": round(sum(row["residue_area_pct"] for row in rows), 6),
                    "readings": [
                        {"position": row["position"], "speck_count": row["speck_count"],
                         "cloth_drag_n": row["cloth_drag_n"], "coverage_pct": row["residue_area_pct"]}
                        for row in sorted(rows, key=lambda row: row["position"])
                    ],
                }
            plan = schedule.plan_shift(
                boards, {}, data.capacity, data.selected_profiles, scaling, centroids,
                data.zone_size, data.zone_step,
            )
            state = ShiftState.OPEN if plan["feasible"] else ShiftState.HALTED
            step = store.advance(conn, shift["id"], state)
            for board, record in boards.items():
                store.insert_record(conn, shift["id"], step["seq"], {"board": board, **record}, actor, None)
            store.insert_event(conn, shift["id"], step["seq"], "open", actor, {
                "run_id": str(data.run_id), "capacity": data.capacity,
                "selected_profiles": data.selected_profiles,
                "zone_size": data.zone_size, "zone_step": data.zone_step,
            }, plan, state)
            audit.record(conn, actor, "shift.opened", shift["id"], {
                "run_id": str(data.run_id), "capacity": data.capacity, "boards": len(boards),
            })
            shift_id = shift["id"]
    return detail(shift_id)


def enter_record(shift_id, data, actor, key):
    with pool.connection() as conn:
        shift = store.retrieve_shift(conn, shift_id, lock=True)
        if shift is None:
            raise Problem(404, "shift_missing", "Shift was not found.")
        if key is not None:
            existing = store.record_by_key(conn, shift_id, actor, key)
            if existing is not None:
                event = store.event_at(conn, shift_id, existing["seq"])
                return {"record_id": existing["id"], "shift_id": shift_id, "seq": existing["seq"],
                        "state": event["state"], "plan": event["plan"]}
        _run, scaling, centroids = _approved_report(conn, shift["run_id"])
        boards = _boards(conn, shift_id)
        boards[data.board] = {
            "total_residue_area": data.total_residue_area,
            "readings": [reading.model_dump() for reading in data.readings],
        }
        plan = schedule.plan_shift(
            boards, _claimed_zones(conn, shift_id), shift["capacity"],
            shift["selected_profiles"], scaling, centroids, shift["zone_size"], shift["zone_step"],
        )
        plan["claimed"] = _claim_summaries(conn, shift_id)
        state = ShiftState.OPEN if plan["feasible"] else ShiftState.HALTED
        step = store.advance(conn, shift_id, state)
        record = store.insert_record(conn, shift_id, step["seq"], {
            "board": data.board, "total_residue_area": data.total_residue_area,
            "readings": [reading.model_dump() for reading in data.readings],
        }, actor, key)
        store.insert_event(conn, shift_id, step["seq"], "record", actor, {
            "record_id": str(record["id"]), "board": data.board,
            "total_residue_area": data.total_residue_area, "readings": len(data.readings),
        }, plan, state)
        if state != shift["state"]:
            audit.record(conn, actor,
                         "shift.halted" if state == ShiftState.HALTED else "shift.reopened",
                         shift_id, {"seq": step["seq"]})
        audit.record(conn, actor, "shift.record_entered", shift_id,
                     {"board": data.board, "seq": step["seq"], "feasible": plan["feasible"]})
        return {"record_id": record["id"], "shift_id": shift_id, "seq": step["seq"],
                "state": state, "plan": plan}


def claim(shift_id, data, actor, key):
    with pool.connection() as conn:
        shift = store.retrieve_shift(conn, shift_id, lock=True)
        if shift is None:
            raise Problem(404, "shift_missing", "Shift was not found.")
        claim_id = None
        if key is not None:
            existing = store.claim_by_key(conn, shift_id, actor, key)
            if existing is not None:
                claim_id = existing["id"]
        if claim_id is None:
            if shift["state"] != ShiftState.OPEN:
                raise Problem(409, "shift_halted", "Planning is infeasible; issuing is stopped.")
            event = store.event_at(conn, shift_id)
            plan = event["plan"]
            item = next((entry for entry in plan["items"] if entry["zone_id"] == data.zone_id), None)
            if item is None:
                raise Problem(409, "zone_not_issued", "The zone is not issued in the current plan.")
            workstation = plan["claimed_workstations"] + 1
            step = store.advance(conn, shift_id, ShiftState.OPEN)
            inserted = store.insert_claim(conn, shift_id, step["seq"], item, workstation, actor, key)
            plan = schedule.apply_claim(plan, data.zone_id)
            plan["claimed"] = plan["claimed"] + [{
                "claim_id": str(inserted["id"]), "zone_id": item["zone_id"], "board": item["board"],
                "workstation": workstation, "seq": step["seq"],
                "claimed_by": users.by_id(conn, actor)["username"],
            }]
            store.insert_event(conn, shift_id, step["seq"], "claim", actor, {
                "claim_id": str(inserted["id"]), "zone_id": item["zone_id"],
                "board": item["board"], "workstation": workstation,
            }, plan, ShiftState.OPEN)
            audit.record(conn, actor, "shift.claimed", shift_id,
                         {"zone_id": item["zone_id"], "seq": step["seq"]})
            claim_id = inserted["id"]
    return claim_detail(shift_id, claim_id)


def detail(shift_id, as_of_seq=None):
    with pool.connection() as conn:
        shift = store.retrieve_shift(conn, shift_id)
        if shift is None:
            raise Problem(404, "shift_missing", "Shift was not found.")
        if as_of_seq is not None and as_of_seq > shift["seq"]:
            raise Problem(404, "snapshot_missing", "No plan exists at that sequence.")
        event = store.event_at(conn, shift_id, as_of_seq)
        if event is None:
            raise Problem(404, "snapshot_missing", "No plan exists at that sequence.")
        readings = store.records_upto(conn, shift_id, as_of_seq)
        claims = store.claims_upto(conn, shift_id, as_of_seq)
        return {**shift, "plan": event["plan"], "readings": readings, "claims": claims}


def claim_detail(shift_id, claim_id):
    with pool.connection() as conn:
        if store.retrieve_shift(conn, shift_id) is None:
            raise Problem(404, "shift_missing", "Shift was not found.")
        claim = store.claim_by_id(conn, shift_id, claim_id)
        if claim is None:
            raise Problem(404, "claim_missing", "Claim was not found.")
        event = store.event_at(conn, shift_id, claim["seq"])
        readings = store.records_upto(conn, shift_id, claim["seq"])
        return {"claim": claim, "as_of": {"seq": claim["seq"], "readings": readings, "plan": event["plan"]}}


def list_shifts(limit, offset):
    with pool.connection() as conn:
        return store.latest_shifts(conn, limit, offset)


def list_claims(shift_id):
    with pool.connection() as conn:
        if store.retrieve_shift(conn, shift_id) is None:
            raise Problem(404, "shift_missing", "Shift was not found.")
        return store.claims_upto(conn, shift_id)
