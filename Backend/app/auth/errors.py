"""Contract error format: {"detail": {"code": "...", "message": "..."}}."""
from __future__ import annotations

from fastapi import HTTPException


def api_error(status: int, code: str, message: str = "", **extra: object) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message or code.replace("_", " "), **extra})


def unauthorized(message: str = "sign in required") -> HTTPException:
    return HTTPException(401, {"code": "unauthenticated", "message": message}, headers={"WWW-Authenticate": "Bearer"})


def forbidden(code: str = "forbidden", message: str = "not allowed") -> HTTPException:
    return api_error(403, code, message)


def not_found(what: str = "resource") -> HTTPException:
    return api_error(404, "not_found", f"{what} not found")
