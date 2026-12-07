"""
Minimal PostgREST client for the community Supabase project.

Covers the calls the sharing, metrics and submission modules make (select
with eq/in filters, insert, rpc, storage upload) over plain HTTP, with the publishable key and no
authentication. Raises SupabaseError on any non-2xx response; the message
carries the response body, so callers can match PostgREST error text such
as "duplicate key".
"""

from __future__ import annotations

from typing import Any

import requests

SUPABASE_URL = "https://rnsrvcfjzsgrgiwvsbub.supabase.co"
# Publishable key: safe to ship, gives the anon role only
SUPABASE_PUBLISHABLE_KEY = "sb_publishable__3TBdgRBADaZQW9O8Re1yg_f0ePpW_u"

TIMEOUT = 15

# PostgREST list syntax treats these as separators inside in.(...)
_RESERVED = ",:()"


class SupabaseError(Exception):
    pass


def _headers() -> dict[str, str]:
    return {"apikey": SUPABASE_PUBLISHABLE_KEY}


def _quote(value: Any) -> str:
    text = str(value)
    if any(char in text for char in _RESERVED):
        return f'"{text}"'
    return text


def _request(method: str, path: str, **kwargs) -> Any:
    response = requests.request(
        method,
        f"{SUPABASE_URL}/rest/v1/{path}",
        headers={**_headers(), **kwargs.pop("headers", {})},
        timeout=TIMEOUT,
        **kwargs,
    )
    if not response.ok:
        raise SupabaseError(f"HTTP {response.status_code}: {response.text}")
    if not response.content:
        return None
    return response.json()


def select(
    table: str,
    columns: str = "*",
    eq: dict[str, Any] | None = None,
    in_: tuple[str, list[Any]] | None = None,
) -> list[dict[str, Any]]:
    """Rows of `table`, filtered by column equality and/or one column IN list."""
    params = {"select": columns.replace(" ", "")}
    for column, value in (eq or {}).items():
        params[column] = f"eq.{value}"
    if in_ is not None:
        column, values = in_
        params[column] = f"in.({','.join(_quote(v) for v in values)})"
    return _request("GET", table, params=params) or []


def insert(table: str, row: dict[str, Any]) -> list[dict[str, Any]]:
    """Insert one row, return the inserted rows as PostgREST echoes them."""
    return (
        _request("POST", table, json=row, headers={"Prefer": "return=representation"})
        or []
    )


def rpc(function: str, params: dict[str, Any]) -> Any:
    """Call a Postgres function exposed by PostgREST."""
    return _request("POST", f"rpc/{function}", json=params)


def upload(bucket: str, path: str, data: bytes, content_type: str) -> None:
    """Store one object; an existing object of that name is refused, not replaced."""
    response = requests.post(
        f"{SUPABASE_URL}/storage/v1/object/{bucket}/{path}",
        headers={
            **_headers(),
            "Authorization": f"Bearer {SUPABASE_PUBLISHABLE_KEY}",
            "Content-Type": content_type,
        },
        data=data,
        timeout=60,
    )
    if not response.ok:
        raise SupabaseError(f"HTTP {response.status_code}: {response.text}")
