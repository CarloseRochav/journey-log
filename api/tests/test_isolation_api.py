"""Every route with an ID: an ID of another user is answered like one that does not exist."""

import re
from uuid import uuid4

from fastapi.routing import APIRoute, iter_route_contexts

from conftest import Session
from journey_api.main import app
from metrics import WATER

# Route name -> a valid body
BODIES: dict[str, object] = {
    "update_metric": {"name": "Taken over"},
    "archive_metric": {"archived": True},
    "get_entry": None,
    "update_entry": {"entry_date": "2026-04-01", "title": "Taken over", "tags": ["taken"]},
    "delete_entry": None,
}


async def test_ids_of_another_user_do_not_exist(a: Session, b: Session) -> None:
    metric = (await a.send("POST", "/api/metrics", WATER)).json()
    body = {"entry_date": "2026-03-01", "title": "Day", "metrics": {metric["id"]: 1}}
    entry = (await a.send("POST", "/api/entries", body)).json()
    ids = {"/api/metrics/": metric["id"], "/api/entries/": entry["id"]}
    walked: set[str] = set()

    for route in iter_route_contexts(app.routes):
        if not isinstance(route.original_route, APIRoute) or "{" not in (route.path or ""):
            continue
        assert route.name is not None
        assert route.path is not None
        assert route.name in BODIES, f"add a valid body for {route.name}"
        walked.add(route.name)
        own = next(i for prefix, i in ids.items() if route.path.startswith(prefix))
        for method in route.methods or set():
            answers = [
                await b.send(method, re.sub(r"\{[^}]+\}", i, route.path), BODIES[route.name])
                for i in (own, str(uuid4()))
            ]
            for answer in answers:
                assert (answer.status_code, answer.json()) == (404, {"detail": "not_found"}), (
                    f"{method} {route.path}"
                )

    assert walked == set(BODIES)
    assert metric in (await a.send("GET", "/api/metrics")).json()
    assert (await a.send("GET", f"/api/entries/{entry['id']}")).json() == entry


async def test_unknown_entry_comes_before_its_values(a: Session, b: Session) -> None:
    entry = (await a.send("POST", "/api/entries", {"entry_date": "2026-03-01"})).json()
    body = {"entry_date": "2026-03-01", "metrics": {str(uuid4()): 1}}

    for i in (entry["id"], str(uuid4())):
        response = await b.send("PUT", f"/api/entries/{i}", body)
        assert (response.status_code, response.json()) == (404, {"detail": "not_found"})


async def test_lists_have_only_own_rows(a: Session, b: Session) -> None:
    await a.send("POST", "/api/metrics", WATER)
    body = {"entry_date": "2026-03-01", "tags": ["secret"]}
    assert (await a.send("POST", "/api/entries", body)).status_code == 201

    metrics = (await b.send("GET", "/api/metrics?include_archived=true")).json()
    assert "water" not in {metric["key"] for metric in metrics}
    for query in ("", "?tag=secret", "?from=2026-03-01&to=2026-03-01"):
        page = (await b.send("GET", f"/api/entries{query}")).json()
        assert page == {"items": [], "next_cursor": None}
    assert (await b.send("GET", "/api/tags")).json() == []


async def test_log_does_not_find_the_entry_of_another_user(a: Session, b: Session) -> None:
    body = {"entry_date": "2026-03-01", "title": "Day"}
    entry = (await a.send("POST", "/api/entries", body)).json()

    logged = await b.send("POST", "/api/entries/log", {"entry_date": "2026-03-01", "metrics": {}})

    assert logged.status_code == 200
    assert (logged.json()["id"] != entry["id"], logged.json()["title"]) == (True, "")
    assert (await a.send("GET", f"/api/entries/{entry['id']}")).json() == entry
