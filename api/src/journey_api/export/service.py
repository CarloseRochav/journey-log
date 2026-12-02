from datetime import date

from psycopg import AsyncConnection


async def document(conn: AsyncConnection) -> tuple[date, str]:
    """Today in the user's time zone, and the export as the database writes it.

    As text, so a numeric keeps its digits. current_date is in the time zone that act_as set,
    and of the same transaction start as exported_at.
    """
    cursor = await conn.execute("SELECT current_date, app.export_user_data()::text")
    row = await cursor.fetchone()
    if row is None:
        raise RuntimeError("app.export_user_data returned no row")
    today, text = row
    return today, text
