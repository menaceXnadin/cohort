"""Small SQL helpers shared by services.

``in_ids`` exists because an expanding ``column.in_([...])`` sends one bind parameter per id and
asyncpg refuses statements with more than 32,767 parameters. Large id lists (every student of the
school) must travel as ONE ``int[]`` parameter: ``column = ANY(:ids)``.
"""
from __future__ import annotations

from typing import Iterable

from sqlalchemy import Integer, any_, bindparam
from sqlalchemy.dialects.postgresql import ARRAY


def in_ids(column, ids: Iterable[int]):
    """``column = ANY(:ids)`` with the ids bound as a single ``integer[]`` parameter.

    Same rows as ``column.in_(ids)`` (an empty list matches nothing), for any number of ids."""
    return column == any_(bindparam(None, [int(i) for i in ids], type_=ARRAY(Integer), unique=True))


__all__ = ["in_ids"]
