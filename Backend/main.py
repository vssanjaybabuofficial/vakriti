"""Entry point for `uvicorn main:app --reload`, run from Backend/. Same app as `app.main:app`."""
from app.main import app

__all__ = ["app"]
