from sqlalchemy import Select, func
from sqlalchemy.ext.asyncio import AsyncSession

TOTAL_HEADER = "X-Total-Count"


async def count_rows(db: AsyncSession, query: Select) -> int:
    """How many rows the query matches on all pages. Pass it before adding
    loader options, which a count cannot carry."""
    return await db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True).order_by(None))
