"""UI-7: saved trips a rider can share, and shared trips other riders can follow.

A trip is one connection the rider makes often: the stop where they switch, the
bus they ride there and the bus they catch. It is the same thing the transfer
check (UI-4) works on, so every trip can show how often the connection is made.

A trip is private until its owner shares it. A shared trip is listed for every
rider, with the owner's username, and other riders can follow it. Followers
always see the owner's current version, so when the owner changes the trip
(a new note about a closed ramp, a different bus) everyone following gets it.

All the rules live here so app/api.py stays thin.
"""
from . import accessibility, transfers

MAX_NAME = 60
MAX_NOTE = 200
MAX_TRIPS_PER_USER = 10
SHARED_LIST_LIMIT = 50

# What a rider may send when saving or changing a trip.
FIELDS = ("name", "stop_id", "from_route", "from_headsign", "to_route", "to_headsign",
          "accessible_only", "note", "shared")

_TRIP_SELECT = """SELECT st.*, s.stop_name, s.wheelchair_boarding, u.username,
                         fr.short_name AS from_short, tr.short_name AS to_short,
                         (SELECT COUNT(*) FROM trip_follows f WHERE f.trip_id = st.id) AS followers
                  FROM saved_trips st
                  JOIN stops s ON s.stop_id = st.stop_id
                  JOIN users u ON u.id = st.user_id
                  JOIN routes fr ON fr.route_id = st.from_route
                  JOIN routes tr ON tr.route_id = st.to_route"""

# rider_demo's three shared trips for the class demo: (name, stop, from, to, note).
DEMO_TRIPS = (
    ("Campus to Conestoga", "UNIV_KING", ("7", "Conestoga Station"), ("201", "Conestoga"),
     "The ramp side of the shelter is closest to where the 201 stops."),
    ("Uptown to the hospital", "PUBLIC_SQUARE", ("7", "Fairway Station"), ("301", "Fairway"),
     "Level boarding on the ION platform. The crossing has a long walk signal."),
    ("Home from class", "UW_STATION", ("201", "University of Waterloo"), ("301", "Fairway"),
     "Elevator is at the north end of the platform."),
)


class TripError(ValueError):
    """Bad input for a trip (400)."""


class TripLimit(Exception):
    """The rider already has MAX_TRIPS_PER_USER trips (409)."""


class NotOwner(Exception):
    """Someone other than the owner tried to change a shared trip (403)."""


def _text(value, limit, empty_message, long_message, type_message):
    """A trimmed string of 1..limit characters, or raise TripError."""
    if not isinstance(value, str):
        raise TripError(type_message if value is not None else empty_message)
    value = value.strip()
    if not value:
        raise TripError(empty_message)
    if len(value) > limit:
        raise TripError(long_message)
    return value


def _flag(fields, key):
    value = fields.get(key, False)
    if value is None:
        return False
    if not isinstance(value, bool):
        raise TripError(f"{key} must be true or false.")
    return value


def validate(conn, fields):
    """Return the cleaned trip fields, or raise TripError (LookupError for an unknown stop).

    The two buses must be a real connection at the stop: the first has to arrive
    there and the second has to leave from there, the same rule the transfer check uses.
    """
    name = _text(fields.get("name"), MAX_NAME, "Give the trip a name.",
                 f"Keep the name to {MAX_NAME} characters or fewer.", "Give the trip a name.")
    note = fields.get("note")
    if note is not None and not isinstance(note, str):
        raise TripError("The note must be text.")
    note = (note or "").strip() or None
    if note and len(note) > MAX_NOTE:
        raise TripError(f"Keep the note to {MAX_NOTE} characters or fewer.")
    accessible_only = _flag(fields, "accessible_only")
    shared = _flag(fields, "shared")

    stop_id = fields.get("stop_id")
    if not isinstance(stop_id, str) or conn.execute(
            "SELECT 1 FROM stops WHERE stop_id = ?", (stop_id,)).fetchone() is None:
        raise LookupError("Stop not found")
    from_route, to_route = fields.get("from_route"), fields.get("to_route")
    from_headsign = fields.get("from_headsign") or None
    to_headsign = fields.get("to_headsign") or None
    if not all(isinstance(v, str) and v for v in (from_route, to_route)) or not all(
            v is None or isinstance(v, str) for v in (from_headsign, to_headsign)):
        raise TripError("Choose the bus you ride and the bus you catch.")
    if from_route == to_route and from_headsign == to_headsign:
        raise TripError("Pick two different routes, or two directions of the same route.")
    options = transfers.transfer_options(conn, stop_id)
    if not transfers._serves(options["arrive"], from_route, from_headsign):
        raise TripError(f"Route {from_route} does not arrive at this stop.")
    if not transfers._serves(options["leave"], to_route, to_headsign):
        raise TripError(f"Route {to_route} does not leave from this stop.")
    return {"name": name, "stop_id": stop_id, "from_route": from_route, "from_headsign": from_headsign,
            "to_route": to_route, "to_headsign": to_headsign, "accessible_only": accessible_only,
            "note": note, "shared": shared}


def _label(short_name, headsign):
    return f"{short_name} to {headsign}" if headsign else short_name


def reliability(conn, row):
    """How often this connection is made, from the transfer check (UI-4)."""
    try:
        risk = transfers.transfer_risk(
            conn, row["stop_id"], row["from_route"], row["to_route"],
            from_headsign=row["from_headsign"], to_headsign=row["to_headsign"],
            accessible_only=bool(row["accessible_only"]))
    except ValueError:
        # The schedule changed and this connection no longer exists at the stop.
        return {"made_pct": None, "verdict": "No longer runs", "connections": 0,
                "limited_data": True, "buffer_min": None}
    return {key: risk[key] for key in ("made_pct", "verdict", "connections", "limited_data", "buffer_min")}


def to_public(conn, row, viewer_id=None):
    """The trip as riders see it. `viewer_id` fills in is_owner and following."""
    following = False
    if viewer_id is not None and viewer_id != row["user_id"]:
        following = conn.execute("SELECT 1 FROM trip_follows WHERE trip_id = ? AND user_id = ?",
                                 (row["id"], viewer_id)).fetchone() is not None
    return {
        "id": row["id"],
        "name": row["name"],
        "note": row["note"],
        "stop_id": row["stop_id"],
        "stop_name": row["stop_name"],
        "stop_accessible": accessibility.is_accessible(row["wheelchair_boarding"]),
        "from": {"route_id": row["from_route"], "route": row["from_short"], "headsign": row["from_headsign"],
                 "label": _label(row["from_short"], row["from_headsign"])},
        "to": {"route_id": row["to_route"], "route": row["to_short"], "headsign": row["to_headsign"],
               "label": _label(row["to_short"], row["to_headsign"])},
        "accessible_only": bool(row["accessible_only"]),
        "shared": bool(row["shared"]),
        "shared_by": row["username"],
        "followers": row["followers"],
        "is_owner": viewer_id is not None and viewer_id == row["user_id"],
        "following": following,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "reliability": reliability(conn, row),
    }


def _row(conn, trip_id):
    return conn.execute(f"{_TRIP_SELECT} WHERE st.id = ?", (trip_id,)).fetchone()


def _visible_row(conn, trip_id, user_id):
    """The trip if this user may know it exists (their own, or shared), else LookupError."""
    row = _row(conn, trip_id)
    if row is None or (row["user_id"] != user_id and not row["shared"]):
        raise LookupError("Trip not found")
    return row


def _owned_row(conn, trip_id, user_id):
    row = _visible_row(conn, trip_id, user_id)
    if row["user_id"] != user_id:
        raise NotOwner("Only the rider who saved this trip can change it.")
    return row


def create_trip(conn, user_id, fields, now):
    """Validate and save a new trip for the user. Returns the trip."""
    clean = validate(conn, fields)
    count = conn.execute("SELECT COUNT(*) FROM saved_trips WHERE user_id = ?", (user_id,)).fetchone()[0]
    if count >= MAX_TRIPS_PER_USER:
        raise TripLimit(f"You can save up to {MAX_TRIPS_PER_USER} trips. Delete one to add another.")
    stamp = now.isoformat()
    cur = conn.execute(
        """INSERT INTO saved_trips (user_id, name, stop_id, from_route, from_headsign, to_route, to_headsign,
                                    accessible_only, note, shared, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (user_id, clean["name"], clean["stop_id"], clean["from_route"], clean["from_headsign"],
         clean["to_route"], clean["to_headsign"], int(clean["accessible_only"]), clean["note"],
         int(clean["shared"]), stamp, stamp))
    conn.commit()
    return to_public(conn, _row(conn, cur.lastrowid), user_id)


def update_trip(conn, trip_id, user_id, changes, now):
    """Change some fields of the owner's trip. Fields left out keep their value."""
    row = _owned_row(conn, trip_id, user_id)
    current = {key: row[key] for key in FIELDS}
    current["accessible_only"], current["shared"] = bool(row["accessible_only"]), bool(row["shared"])
    clean = validate(conn, {**current, **{k: v for k, v in changes.items() if k in FIELDS}})
    conn.execute(
        """UPDATE saved_trips SET name = ?, stop_id = ?, from_route = ?, from_headsign = ?, to_route = ?,
                  to_headsign = ?, accessible_only = ?, note = ?, shared = ?, updated_at = ?
           WHERE id = ?""",
        (clean["name"], clean["stop_id"], clean["from_route"], clean["from_headsign"], clean["to_route"],
         clean["to_headsign"], int(clean["accessible_only"]), clean["note"], int(clean["shared"]),
         now.isoformat(), trip_id))
    conn.commit()
    return to_public(conn, _row(conn, trip_id), user_id)


def delete_trip(conn, trip_id, user_id):
    """Delete the owner's trip and everyone's follow of it."""
    _owned_row(conn, trip_id, user_id)
    conn.execute("DELETE FROM trip_follows WHERE trip_id = ?", (trip_id,))
    conn.execute("DELETE FROM saved_trips WHERE id = ?", (trip_id,))
    conn.commit()


def follow(conn, trip_id, user_id, now):
    """Follow someone else's shared trip. Following twice is the same as once."""
    row = _visible_row(conn, trip_id, user_id)
    if row["user_id"] == user_id:
        raise TripError("This is your own trip.")
    conn.execute("INSERT OR IGNORE INTO trip_follows (trip_id, user_id, created_at) VALUES (?, ?, ?)",
                 (trip_id, user_id, now.isoformat()))
    conn.commit()
    return to_public(conn, _row(conn, trip_id), user_id)


def unfollow(conn, trip_id, user_id):
    """Stop following a trip. Returns how many riders still follow it."""
    conn.execute("DELETE FROM trip_follows WHERE trip_id = ? AND user_id = ?", (trip_id, user_id))
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM trip_follows WHERE trip_id = ?", (trip_id,)).fetchone()[0]


def my_trips(conn, user_id):
    """The user's own trips and the shared trips they follow, newest first."""
    mine = conn.execute(
        f"{_TRIP_SELECT} WHERE st.user_id = ? ORDER BY st.created_at DESC, st.id DESC", (user_id,)).fetchall()
    following = conn.execute(
        f"""{_TRIP_SELECT} JOIN trip_follows mf ON mf.trip_id = st.id AND mf.user_id = ?
            WHERE st.shared = 1 ORDER BY mf.created_at DESC, st.id DESC""", (user_id,)).fetchall()
    return {"mine": [to_public(conn, r, user_id) for r in mine],
            "following": [to_public(conn, r, user_id) for r in following]}


def shared_trips(conn, viewer_id=None, accessible_only=False, stop_id=None, limit=SHARED_LIST_LIMIT):
    """Shared trips for every rider to browse: most followed first, then most recently updated.

    accessible_only keeps the trips their owner saved with accessible buses only.
    """
    where, params = ["st.shared = 1"], []
    if accessible_only:
        where.append("st.accessible_only = 1")
    if stop_id:
        where.append("st.stop_id = ?")
        params.append(stop_id)
    rows = conn.execute(
        f"""{_TRIP_SELECT} WHERE {' AND '.join(where)}
            ORDER BY followers DESC, st.updated_at DESC, st.id DESC LIMIT ?""", (*params, limit)).fetchall()
    return [to_public(conn, r, viewer_id) for r in rows]


def seed_demo_trips(conn, now, rider="rider_demo"):
    """Add DEMO_TRIPS as shared trips owned by the demo rider. Returns how many were added.

    Needs the demo users (auth.seed_demo_users). Does nothing if any trips already
    exist, and skips connections that aren't in the loaded GTFS.
    """
    if conn.execute("SELECT 1 FROM saved_trips LIMIT 1").fetchone():
        return 0
    user = conn.execute("SELECT id FROM users WHERE username = ?", (rider,)).fetchone()
    if user is None:
        raise LookupError("Create the demo users first (auth.seed_demo_users).")
    added = 0
    for name, stop_id, (from_route, from_headsign), (to_route, to_headsign), note in DEMO_TRIPS:
        try:
            create_trip(conn, user["id"], {
                "name": name, "stop_id": stop_id, "from_route": from_route, "from_headsign": from_headsign,
                "to_route": to_route, "to_headsign": to_headsign, "accessible_only": True,
                "note": note, "shared": True}, now)
        except (TripError, LookupError):
            continue
        added += 1
    return added
