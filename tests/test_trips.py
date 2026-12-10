"""UI-7: saved trips, sharing them with other riders, and following a shared trip."""
import pytest

from app import auth, trips
from app.api import create_app
from app.simulate import seed_history

from .conftest import NOW

STOP = "UNIV_KING"
TRIP = {
    "name": "Campus to Conestoga",
    "stop_id": STOP,
    "from_route": "7", "from_headsign": "Conestoga Station",
    "to_route": "201", "to_headsign": "Conestoga",
    "accessible_only": True,
    "note": "The ramp side of the shelter is closest to the 201.",
    "shared": True,
}


class Clock:
    """A clock tests can move forward."""

    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock(NOW)


@pytest.fixture
def app(conn, db_path, clock):
    auth.seed_demo_users(conn)
    auth.create_user(conn, "sam", "password123")
    auth.create_user(conn, "lee", "password123")
    return create_app(db_path=db_path, now_fn=clock)


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def other(app):
    """A second browser, so two riders can be logged in at once."""
    return app.test_client()


def login(client, username="rider_demo", password="demo-password"):
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200
    return res.get_json()["user"]


def save(client, **changes):
    return client.post("/api/trips", json={**TRIP, **changes})


def user_id(conn, username):
    return conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()[0]


# ---------- Saving a trip ----------

def test_logged_out_save_returns_401(client, conn):
    assert save(client).status_code == 401
    assert conn.execute("SELECT COUNT(*) FROM saved_trips").fetchone()[0] == 0


def test_save_trip_returns_the_trip(client):
    login(client)
    res = save(client)
    assert res.status_code == 201
    trip = res.get_json()
    assert trip["name"] == "Campus to Conestoga"
    assert trip["stop_id"] == STOP
    assert trip["stop_name"] == "University Ave. / King St."
    assert trip["from"] == {"route_id": "7", "route": "7", "headsign": "Conestoga Station",
                            "label": "7 to Conestoga Station"}
    assert trip["to"]["label"] == "201 to Conestoga"
    assert trip["accessible_only"] is True
    assert trip["shared"] is True
    assert trip["is_owner"] is True
    assert trip["followers"] == 0
    assert trip["shared_by"] == "rider_demo"


def test_name_is_trimmed_and_note_is_optional(client):
    login(client)
    trip = save(client, name="  To class  ", note=None).get_json()
    assert trip["name"] == "To class"
    assert trip["note"] is None


def test_trip_is_private_unless_shared(client):
    login(client)
    body = {k: v for k, v in TRIP.items() if k != "shared"}
    trip = client.post("/api/trips", json=body).get_json()
    assert trip["shared"] is False
    assert client.get("/api/trips/shared").get_json()["trips"] == []


@pytest.mark.parametrize("changes, message", [
    ({"name": ""}, "Give the trip a name."),
    ({"name": "   "}, "Give the trip a name."),
    ({"name": None}, "Give the trip a name."),
    ({"name": "x" * 61}, "Keep the name to 60 characters or fewer."),
    ({"note": "x" * 201}, "Keep the note to 200 characters or fewer."),
    ({"note": 5}, "The note must be text."),
    ({"shared": "yes"}, "shared must be true or false."),
    ({"accessible_only": 1}, "accessible_only must be true or false."),
    ({"from_route": "999"}, "Route 999 does not arrive at this stop."),
    ({"to_route": "9", "to_headsign": "Lakeshore"}, "Route 9 does not leave from this stop."),
    ({"to_route": "7", "to_headsign": "Conestoga Station"},
     "Pick two different routes, or two directions of the same route."),
    ({"from_route": None}, "Choose the bus you ride and the bus you catch."),
])
def test_bad_trip_returns_400(client, conn, changes, message):
    login(client)
    res = save(client, **changes)
    assert res.status_code == 400
    assert res.get_json()["error"] == message
    assert conn.execute("SELECT COUNT(*) FROM saved_trips").fetchone()[0] == 0


def test_unknown_stop_returns_404(client):
    login(client)
    assert save(client, stop_id="NOWHERE").status_code == 404


def test_at_most_ten_saved_trips(client):
    login(client)
    for i in range(trips.MAX_TRIPS_PER_USER):
        assert save(client, name=f"Trip {i}").status_code == 201
    res = save(client, name="One too many")
    assert res.status_code == 409
    assert res.get_json()["error"] == "You can save up to 10 trips. Delete one to add another."


# ---------- My trips ----------

def test_my_trips_needs_login(client):
    assert client.get("/api/trips").status_code == 401


def test_my_trips_lists_only_mine_newest_first(client, other, clock):
    login(client)
    save(client, name="First")
    clock.now = clock.now.replace(minute=5)
    save(client, name="Second")
    login(other, "sam", "password123")
    save(other, name="Sam's trip")
    body = client.get("/api/trips").get_json()
    assert [t["name"] for t in body["mine"]] == ["Second", "First"]
    assert body["following"] == []


def test_trip_shows_how_reliable_it_is(client, conn):
    seed_history(conn, today=NOW.date())
    login(client)
    trip = save(client).get_json()
    reliability = trip["reliability"]
    assert reliability["connections"] > 0
    assert 0 <= reliability["made_pct"] <= 100
    assert reliability["verdict"] in ("Very likely", "Likely", "Risky", "Unlikely")
    # The accessible setting saved with the trip uses the longer accessible transfer time.
    assert reliability["buffer_min"] == 4


def test_trip_with_no_history_says_not_enough_data(client):
    login(client)
    reliability = save(client).get_json()["reliability"]
    assert reliability["made_pct"] is None
    assert reliability["verdict"] == "Not enough data"


# ---------- Updating and deleting ----------

def test_owner_can_update_a_trip(client, clock):
    login(client)
    trip = save(client).get_json()
    clock.now = clock.now.replace(minute=30)
    res = client.patch(f"/api/trips/{trip['id']}", json={
        "name": "Campus to UW", "to_headsign": "University of Waterloo", "note": ""})
    assert res.status_code == 200
    updated = res.get_json()
    assert updated["name"] == "Campus to UW"
    assert updated["to"]["label"] == "201 to University of Waterloo"
    assert updated["note"] is None
    assert updated["from"]["label"] == "7 to Conestoga Station"   # untouched fields stay
    assert updated["updated_at"] > trip["updated_at"]
    assert updated["created_at"] == trip["created_at"]


def test_update_is_validated(client):
    login(client)
    trip = save(client).get_json()
    res = client.patch(f"/api/trips/{trip['id']}", json={"to_route": "999"})
    assert res.status_code == 400
    assert client.get("/api/trips").get_json()["mine"][0]["to"]["route_id"] == "201"


def test_only_the_owner_can_update_or_delete(client, other):
    login(client)
    trip = save(client).get_json()
    login(other, "sam", "password123")
    assert other.patch(f"/api/trips/{trip['id']}", json={"name": "Mine now"}).status_code == 403
    assert other.delete(f"/api/trips/{trip['id']}").status_code == 403
    assert client.get("/api/trips").get_json()["mine"][0]["name"] == "Campus to Conestoga"


def test_update_and_delete_unknown_trip_return_404(client):
    login(client)
    assert client.patch("/api/trips/999", json={"name": "x"}).status_code == 404
    assert client.delete("/api/trips/999").status_code == 404


def test_someone_elses_private_trip_looks_missing(client, other):
    login(client)
    trip = save(client, shared=False).get_json()
    login(other, "sam", "password123")
    assert other.patch(f"/api/trips/{trip['id']}", json={"name": "x"}).status_code == 404
    assert other.delete(f"/api/trips/{trip['id']}").status_code == 404


def test_owner_can_delete_a_trip(client, conn):
    login(client)
    trip = save(client).get_json()
    assert client.delete(f"/api/trips/{trip['id']}").get_json() == {"ok": True}
    assert client.get("/api/trips").get_json()["mine"] == []
    assert conn.execute("SELECT COUNT(*) FROM saved_trips").fetchone()[0] == 0


# ---------- Shared trips ----------

def test_shared_trips_are_public(client, other):
    login(client)
    save(client)
    save(client, name="Private one", shared=False)
    body = other.get("/api/trips/shared").get_json()   # not logged in
    assert [t["name"] for t in body["trips"]] == ["Campus to Conestoga"]
    shared = body["trips"][0]
    assert shared["shared_by"] == "rider_demo"
    assert shared["is_owner"] is False
    assert shared["following"] is False


def test_shared_list_can_show_accessible_trips_only(client):
    login(client)
    save(client, name="Accessible", accessible_only=True)
    save(client, name="Any bus", accessible_only=False)
    names = lambda url: sorted(t["name"] for t in client.get(url).get_json()["trips"])
    assert names("/api/trips/shared") == ["Accessible", "Any bus"]
    assert names("/api/trips/shared?accessible=1") == ["Accessible"]


def test_shared_list_can_be_limited_to_one_stop(client):
    login(client)
    save(client)
    save(client, name="ION to the hospital", stop_id="PUBLIC_SQUARE",
         from_route="7", from_headsign="Fairway Station", to_route="301", to_headsign="Fairway")
    body = client.get("/api/trips/shared?stop_id=PUBLIC_SQUARE").get_json()
    assert [t["name"] for t in body["trips"]] == ["ION to the hospital"]


def test_unsharing_removes_it_from_the_shared_list(client):
    login(client)
    trip = save(client).get_json()
    client.patch(f"/api/trips/{trip['id']}", json={"shared": False})
    assert client.get("/api/trips/shared").get_json()["trips"] == []


# ---------- Following ----------

def test_follow_needs_login(client, other):
    login(client)
    trip = save(client).get_json()
    assert other.post(f"/api/trips/{trip['id']}/follow").status_code == 401


def test_follow_a_shared_trip(client, other):
    login(client)
    trip = save(client).get_json()
    login(other, "sam", "password123")
    res = other.post(f"/api/trips/{trip['id']}/follow")
    assert res.status_code == 200
    assert res.get_json()["following"] is True
    assert res.get_json()["followers"] == 1
    mine = other.get("/api/trips").get_json()
    assert mine["mine"] == []
    assert [t["name"] for t in mine["following"]] == ["Campus to Conestoga"]
    assert mine["following"][0]["shared_by"] == "rider_demo"
    # The owner sees how many riders follow it.
    assert client.get("/api/trips").get_json()["mine"][0]["followers"] == 1


def test_following_twice_counts_once(client, other):
    login(client)
    trip = save(client).get_json()
    login(other, "sam", "password123")
    other.post(f"/api/trips/{trip['id']}/follow")
    assert other.post(f"/api/trips/{trip['id']}/follow").get_json()["followers"] == 1


def test_cannot_follow_your_own_trip(client):
    login(client)
    trip = save(client).get_json()
    res = client.post(f"/api/trips/{trip['id']}/follow")
    assert res.status_code == 400
    assert res.get_json()["error"] == "This is your own trip."


def test_cannot_follow_a_private_or_missing_trip(client, other):
    login(client)
    trip = save(client, shared=False).get_json()
    login(other, "sam", "password123")
    assert other.post(f"/api/trips/{trip['id']}/follow").status_code == 404
    assert other.post("/api/trips/999/follow").status_code == 404


def test_followers_see_the_owners_update(client, other):
    """The point of the feature: the owner changes the trip and followers get the change."""
    login(client)
    trip = save(client).get_json()
    login(other, "sam", "password123")
    other.post(f"/api/trips/{trip['id']}/follow")
    client.patch(f"/api/trips/{trip['id']}", json={
        "note": "Use the north ramp while the south one is closed."})
    followed = other.get("/api/trips").get_json()["following"][0]
    assert followed["note"] == "Use the north ramp while the south one is closed."


def test_unfollow(client, other):
    login(client)
    trip = save(client).get_json()
    login(other, "sam", "password123")
    other.post(f"/api/trips/{trip['id']}/follow")
    res = other.delete(f"/api/trips/{trip['id']}/follow")
    assert res.status_code == 200
    assert res.get_json() == {"ok": True, "followers": 0}
    assert other.get("/api/trips").get_json()["following"] == []
    # Unfollowing again is harmless.
    assert other.delete(f"/api/trips/{trip['id']}/follow").status_code == 200


def test_unshared_trip_drops_out_of_followers_lists(client, other):
    login(client)
    trip = save(client).get_json()
    login(other, "sam", "password123")
    other.post(f"/api/trips/{trip['id']}/follow")
    client.patch(f"/api/trips/{trip['id']}", json={"shared": False})
    assert other.get("/api/trips").get_json()["following"] == []


def test_deleting_a_trip_removes_its_follows(client, other, conn):
    login(client)
    trip = save(client).get_json()
    login(other, "sam", "password123")
    other.post(f"/api/trips/{trip['id']}/follow")
    client.delete(f"/api/trips/{trip['id']}")
    assert conn.execute("SELECT COUNT(*) FROM trip_follows").fetchone()[0] == 0
    assert other.get("/api/trips").get_json()["following"] == []


def test_most_followed_shared_trips_come_first(client, other, app):
    login(client)
    quiet = save(client, name="Quiet").get_json()
    popular = save(client, name="Popular").get_json()
    login(other, "sam", "password123")
    other.post(f"/api/trips/{popular['id']}/follow")
    third = app.test_client()
    login(third, "lee", "password123")
    third.post(f"/api/trips/{popular['id']}/follow")
    names = [t["name"] for t in client.get("/api/trips/shared").get_json()["trips"]]
    assert names == ["Popular", "Quiet"]
    assert quiet["followers"] == 0


# ---------- Demo data ----------

def test_seed_demo_trips_adds_three_shared_trips_once(conn):
    auth.seed_demo_users(conn)
    assert trips.seed_demo_trips(conn, NOW) == 3
    assert trips.seed_demo_trips(conn, NOW) == 0
    shared = trips.shared_trips(conn)
    assert len(shared) == 3
    assert {t["shared_by"] for t in shared} == {"rider_demo"}
    assert all(t["accessible_only"] for t in shared)


def test_seed_demo_trips_needs_the_demo_rider(conn):
    with pytest.raises(LookupError):
        trips.seed_demo_trips(conn, NOW)
