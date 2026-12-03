"""Validation error handler: 422 entries carry the contract rule id."""

from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

_TITLE_MSG = "Enter a title of 1 to 200 characters"
_DATE_MSG = "Enter a date as YYYY-MM-DD"


def _entry(error: dict[str, Any]) -> dict[str, Any]:
    etype = str(error.get("type", ""))
    loc = tuple(error.get("loc", ()))
    msg = str(error.get("msg", ""))
    rule = etype
    if loc == ("body", "title"):
        if etype in ("missing", "string_type"):
            rule = "title-required"
            msg = _TITLE_MSG
        elif etype in ("title-min", "title-max"):
            msg = _TITLE_MSG
    elif loc == ("body", "due_date") and etype == "due-date-format":
        msg = _DATE_MSG
    elif loc == ("body",):
        rule = "title-required"
    return {"type": etype, "loc": list(loc), "msg": msg, "rule": rule}


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Answer 422 with `detail` entries of type, loc, msg and rule."""
    detail = [_entry(e) for e in exc.errors()]
    return JSONResponse(status_code=422, content=jsonable_encoder({"detail": detail}))
