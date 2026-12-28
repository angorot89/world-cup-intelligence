from pydantic import EmailStr, Field

from app.schemas.common import APIModel
from app.schemas.users import UserRead


class LoginRequest(APIModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)


class LoginResponse(APIModel):
    user: UserRead


class BearerTokenResponse(APIModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class LogoutResponse(APIModel):
    status: str = "logged_out"
