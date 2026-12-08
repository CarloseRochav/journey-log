from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Response, status

from journey_api.auth.deps import DbConn, current_user
from journey_api.auth.schemas import NOT_AUTHENTICATED
from journey_api.export import formats, notes, service

router = APIRouter(
    prefix="/api/export",
    tags=["export"],
    dependencies=[Depends(current_user)],
    responses={status.HTTP_401_UNAUTHORIZED: NOT_AUTHENTICATED},
)


def download(media_type: str, schema: dict[str, Any], description: str) -> dict[int | str, Any]:
    return {
        status.HTTP_200_OK: {
            "description": description,
            "content": {media_type: {"schema": schema}},
        }
    }


def attachment(stem: str, today: date, extension: str) -> dict[str, str]:
    filename = f"{stem}-{today.isoformat()}.{extension}"
    return {
        "Content-Disposition": f'attachment; filename="{filename}"',
        # The whole journal: no cache may keep it
        "Cache-Control": "no-store",
    }


@router.get(
    "/json",
    response_class=Response,
    responses=download("application/json", {"type": "object"}, "Everything, as one document"),
)
async def export_json(conn: DbConn) -> Response:
    today, document = await service.document(conn)
    headers = attachment("journey-log", today, "json")
    return Response(document, media_type="application/json", headers=headers)


@router.get(
    "/csv",
    response_class=Response,
    responses=download(
        "application/zip",
        {"type": "string", "format": "binary"},
        "A zip with one CSV per table and daily.csv",
    ),
)
async def export_csv(conn: DbConn) -> Response:
    today, document = await service.document(conn)
    content = formats.csv_zip(document)
    headers = attachment("journey-log", today, "zip")
    return Response(content, media_type="application/zip", headers=headers)


@router.get(
    "/notes",
    response_class=Response,
    responses=download(
        "application/zip",
        {"type": "string", "format": "binary"},
        "A zip of the live study notes as Markdown, one folder per topic",
    ),
)
async def export_notes(conn: DbConn) -> Response:
    today, document = await service.document(conn)
    content = notes.notes_zip(formats.parse(document))
    headers = attachment("journey-log-notes", today, "zip")
    return Response(content, media_type="application/zip", headers=headers)
