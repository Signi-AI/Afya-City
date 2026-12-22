import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class LoginRequest(BaseModel):
    identifier: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
    ]
    password: str = Field(min_length=1, max_length=255)


class TokenLoginResponse(BaseModel):
    mfa_required: Literal[False]
    access_token: str
    token_type: Literal["bearer"]
    expires_in: int


class MfaChallengeResponse(BaseModel):
    mfa_required: Literal[True]
    totp_enrolled: bool
    mfa_token: str
    token_type: Literal["mfa_challenge"]
    expires_in: int


LoginResponse = TokenLoginResponse | MfaChallengeResponse


class TotpSetupResponse(BaseModel):
    secret: str
    provisioning_uri: str


class TotpVerifyRequest(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]


class TotpVerifyResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"]
    expires_in: int


class CurrentUserResponse(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    full_name: str
    role_key: str
    role_name: str
    facility_id: uuid.UUID | None
    is_active: bool
    requires_totp: bool
    totp_enabled: bool
    last_login_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class LogoutResponse(BaseModel):
    status: Literal["logged_out"]
