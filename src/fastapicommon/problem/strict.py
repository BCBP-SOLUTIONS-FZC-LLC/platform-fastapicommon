"""A request-body base model that refuses unknown fields, so a misspelt field is not silently
dropped (gincommon ``StrictShouldBindJSON``). Data after the JSON value is already refused:
FastAPI rejects it as invalid JSON (``The request body is not valid JSON.``)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """Unknown fields (at any depth, when nested models are ``StrictModel`` too) are a 400
    ``validation-failed`` with one ``validationErrors`` entry each (``is not a known field``,
    sorted, at most 20)."""

    model_config = ConfigDict(extra="forbid")
