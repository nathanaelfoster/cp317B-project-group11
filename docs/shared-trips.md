# UI-7: Shared trips

> Added after the final presentation, from the instructor's feedback: let a rider save their usual route, share it, and let other riders follow it, so riders help each other plan accessible trips.

## The story

**As a rider who uses a mobility device, I want to save the connections I make often and share them, so that other riders can follow a trip that already works for someone like them.**

A trip is one connection: the stop where the rider switches, the bus they ride there and the bus they catch. That is the same thing the transfer check (UI-4) works on, so every trip shows how often the connection is made ("about 9 in 10 times").

How it builds on the earlier sprints:

| Uses | From |
|---|---|
| Transfer success rate and verdict | UI-4 `transfers.transfer_risk` |
| Accessible buses only, longer transfer time | UI-5 accessible filter |
| Accounts and logins | UI-6a `auth.login_required` |
| One shared accessible setting on every screen | UI-5b `profile.js` |

## Acceptance criteria

1. A logged-in rider can save the connection on the transfer screen as a trip with a name and an optional note.
2. A trip is private until its owner shares it. The owner can stop sharing at any time.
3. Anyone, logged in or not, can see the shared trips, with the rider who shared it, how many riders follow it and how reliable the connection is.
4. The shared list can be limited to trips saved for accessible buses only, using the same accessible setting as the rest of the app.
5. A logged-in rider can follow and unfollow a shared trip. Followed trips are listed under "Trips I follow".
6. Only the owner can change or delete a trip. When the owner changes it, every follower sees the change.
7. "Check it now" opens the transfer check with the trip's stop and buses filled in.
8. A trip must be a real connection at the stop: the first bus arrives there and the second leaves from there.
9. Limits: name 1 to 60 characters, note up to 200, at most 10 trips per rider.

## Data model

Two new tables in `app/schema.sql`:

- `saved_trips`: `id`, `user_id`, `name`, `stop_id`, `from_route`, `from_headsign`, `to_route`, `to_headsign`, `accessible_only`, `note`, `shared`, `created_at`, `updated_at`.
- `trip_follows`: `trip_id`, `user_id`, `created_at`, with the pair as the primary key so a rider follows a trip once.

A follow points at the owner's trip. Nothing is copied, which is why followers always see the current version.

## API

| Method and path | Who | Result |
|---|---|---|
| `GET /api/trips` | logged in | `{"mine": [trip], "following": [trip]}`, newest first |
| `POST /api/trips` | logged in | `201` trip. `400` bad input, `404` unknown stop, `409` over 10 trips |
| `PATCH /api/trips/<id>` | owner | trip. Fields left out keep their value. `403` not the owner, `404` unknown or private |
| `DELETE /api/trips/<id>` | owner | `{"ok": true}`. Also removes every follow |
| `GET /api/trips/shared?accessible=1&stop_id=` | anyone | `{"trips": [trip]}`, most followed first |
| `POST /api/trips/<id>/follow` | logged in | trip. `400` own trip, `404` unknown or private |
| `DELETE /api/trips/<id>/follow` | logged in | `{"ok": true, "followers": n}` |

A trip looks like this:

```json
{
  "id": 1,
  "name": "Campus to Conestoga",
  "note": "The ramp side of the shelter is closest to where the 201 stops.",
  "stop_id": "UNIV_KING",
  "stop_name": "University Ave. / King St.",
  "stop_accessible": true,
  "from": {"route_id": "7", "route": "7", "headsign": "Conestoga Station", "label": "7 to Conestoga Station"},
  "to": {"route_id": "201", "route": "201", "headsign": "Conestoga", "label": "201 to Conestoga"},
  "accessible_only": true,
  "shared": true,
  "shared_by": "rider_demo",
  "followers": 2,
  "is_owner": false,
  "following": true,
  "created_at": "2026-12-10T09:00:00-05:00",
  "updated_at": "2026-12-10T09:00:00-05:00",
  "reliability": {"made_pct": 72, "verdict": "Risky", "connections": 380, "limited_data": false, "buffer_min": 4}
}
```

## Privacy

- A trip is private by default. Someone else's private trip answers `404`, the same as a trip that does not exist.
- Sharing is the rider's choice, and the form says the username is shown. Barrier reports still never show who reported them.
- A trip stores a stop and two routes. It never stores where the rider lives or where they are.

## Where the code is

| File | What |
|---|---|
| `app/trips.py` | All the rules: validation, limits, owner checks, follow, lists, demo trips |
| `app/api.py` | Thin endpoints that call `trips.py` |
| `static/trips.js` | Trips screen, and the "Save this trip" panel under a transfer result |
| `static/index.html`, `static/styles.css` | Trips tab, screen and card styles |
| `tests/test_trips.py` | 44 tests, written before the code |
| `run.py` | `--reset` seeds three shared trips for `rider_demo` |

## Tests

`tests/test_trips.py` covers each acceptance criterion:

| Area | Examples |
|---|---|
| Saving | logged out gets 401; name trimmed; 12 kinds of bad input get 400 with a clear message; unknown stop 404; 11th trip 409 |
| My trips | only mine, newest first; reliability shown; "Not enough data" with no history |
| Changing | owner can update; update is validated; another rider gets 403; a private trip looks missing (404) |
| Sharing | shared list is public; accessible-only filter; one-stop filter; unsharing removes it |
| Following | follow, follow twice counts once, cannot follow own or private trip, unfollow, followers see the owner's update, delete removes follows, most followed first |
| Demo data | three shared trips, seeded once |

## Appearance

The same feedback asked for lighter colours. The app now opens in a light theme. The Profile screen has an Appearance choice: Light, Dark, or Match my device. Both themes keep at least 4.5:1 text contrast, and status is still shown in words, never colour alone.
