"""Auth request/response schemas. Unknown fields are rejected (422), so a
registration payload cannot smuggle in role, department or activation state."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, SecretStr, field_validator

from app.modules.users.schemas import EmailField, Language, StrictModel, UserRead


class RegisterRequest(EmailField):
    password: SecretStr = Field(min_length=1, max_length=1024)
    display_name: str = Field(min_length=1, max_length=100)
    preferred_language: Language = "en"
    accept_terms: Literal[True]


class LoginRequest(StrictModel):
    email: str = Field(min_length=1, max_length=320)
    password: SecretStr = Field(min_length=1, max_length=1024)
    # Which login portal was used. Defaults to the least-privileged portal.
    portal: Literal["citizen", "department", "admin"] = "citizen"

    @field_validator("email")
    @classmethod
    def normalize(cls, value: str) -> str:
        return value.strip().lower()


class SandboxLoginRequest(StrictModel):
    role: Literal["citizen", "roads", "water", "supervisor", "admin"]


class ActivateRequest(StrictModel):
    token: SecretStr = Field(min_length=1, max_length=200)
    password: SecretStr = Field(min_length=1, max_length=1024)


class ActivateResponse(BaseModel):
    """Tells the activation page which login portal serves the activated account."""

    portal: Literal["citizen", "department", "admin"]


class ChangePasswordRequest(StrictModel):
    current_password: SecretStr = Field(min_length=1, max_length=1024)
    new_password: SecretStr = Field(min_length=1, max_length=1024)


class AuthResponse(BaseModel):
    """The refresh token is never in a JSON body; it is only set as an HttpOnly cookie."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    sandbox: bool = False
    user: UserRead
