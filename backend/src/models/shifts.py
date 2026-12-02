from uuid import uuid4

from psycopg.types.json import Jsonb


SUMMARY = "id, run_id, capacity, selected_profiles, zone_size, zone_step, state, seq, created_at"
CLAIM = "c.id, c.seq, c.zone_id, c.board, c.positions, c.workstation, c.created_at, u.username AS claimed_by"


def insert_shift(conn, data, actor, key):
    created = conn.execute(
        f"""INSERT INTO shifts(id, run_id, created_by, capacity, selected_profiles, zone_size, zone_step, request_key)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(created_by,request_key) DO NOTHING RETURNING {SUMMARY}""",
        (uuid4(), data.run_id, actor, data.capacity, Jsonb(data.selected_profiles),
         data.zone_size, data.zone_step, key),
    ).fetchone()
    if created:
        return created, True
    return conn.execute(
        f"SELECT {SUMMARY} FROM shifts WHERE created_by=%s AND request_key=%s", (actor, key),
    ).fetchone(), False


def retrieve_shift(conn, shift_id, lock=False):
    statement = f"SELECT {SUMMARY} FROM shifts WHERE id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (shift_id,)).fetchone()


def latest_shifts(conn, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM shifts ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def advance(conn, shift_id, state):
    return conn.execute(
        "UPDATE shifts SET seq=seq+1, state=%s WHERE id=%s RETURNING seq, state",
        (state, shift_id),
    ).fetchone()


def insert_record(conn, shift_id, seq, record, actor, key):
    return conn.execute(
        """INSERT INTO shift_records(id, shift_id, seq, board, total_residue_area, readings, created_by, request_key)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, seq, board, created_at""",
        (uuid4(), shift_id, seq, record["board"], record["total_residue_area"],
         Jsonb(record["readings"]), actor, key),
    ).fetchone()


def record_by_key(conn, shift_id, actor, key):
    return conn.execute(
        "SELECT id, seq, board, created_at FROM shift_records WHERE shift_id=%s AND created_by=%s AND request_key=%s",
        (shift_id, actor, key),
    ).fetchone()


def records_upto(conn, shift_id, seq=None):
    statement = """SELECT DISTINCT ON (board) board, seq, total_residue_area, readings, created_at
        FROM shift_records WHERE shift_id=%s"""
    if seq is None:
        return conn.execute(statement + " ORDER BY board, seq DESC", (shift_id,)).fetchall()
    return conn.execute(statement + " AND seq<=%s ORDER BY board, seq DESC", (shift_id, seq)).fetchall()


def insert_claim(conn, shift_id, seq, item, workstation, actor, key):
    return conn.execute(
        """INSERT INTO shift_claims(id, shift_id, seq, zone_id, board, positions, workstation, claimed_by, request_key)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, seq, created_at""",
        (uuid4(), shift_id, seq, item["zone_id"], item["board"], Jsonb(item["positions"]),
         workstation, actor, key),
    ).fetchone()


def claim_by_key(conn, shift_id, actor, key):
    return conn.execute(
        "SELECT id, seq FROM shift_claims WHERE shift_id=%s AND claimed_by=%s AND request_key=%s",
        (shift_id, actor, key),
    ).fetchone()


def claim_by_id(conn, shift_id, claim_id):
    return conn.execute(
        f"""SELECT {CLAIM} FROM shift_claims c JOIN users u ON u.id=c.claimed_by
        WHERE c.shift_id=%s AND c.id=%s""",
        (shift_id, claim_id),
    ).fetchone()


def claims_upto(conn, shift_id, seq=None):
    statement = f"""SELECT {CLAIM} FROM shift_claims c JOIN users u ON u.id=c.claimed_by
        WHERE c.shift_id=%s"""
    if seq is None:
        return conn.execute(statement + " ORDER BY c.seq", (shift_id,)).fetchall()
    return conn.execute(statement + " AND c.seq<=%s ORDER BY c.seq", (shift_id, seq)).fetchall()


def insert_event(conn, shift_id, seq, kind, actor, payload, plan, state):
    conn.execute(
        """INSERT INTO shift_events(shift_id, seq, kind, actor_id, payload, plan, state)
        VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (shift_id, seq, kind, actor, Jsonb(payload), Jsonb(plan), state),
    )


def event_at(conn, shift_id, seq=None):
    statement = """SELECT seq, kind, payload, plan, state, created_at
        FROM shift_events WHERE shift_id=%s"""
    if seq is None:
        return conn.execute(statement + " ORDER BY seq DESC LIMIT 1", (shift_id,)).fetchone()
    return conn.execute(statement + " AND seq<=%s ORDER BY seq DESC LIMIT 1", (shift_id, seq)).fetchone()
