from httpx import AsyncClient


async def test_ping_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/api/ping")

    assert response.status_code == 200
    assert response.json() == {"status": "broken"}
