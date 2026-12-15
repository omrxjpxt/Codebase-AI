from pydantic import BaseModel, EmailStr, ConfigDict, Field, field_validator
import uuid
from datetime import datetime
from typing import Optional, Any


def _normalize_email(v: Any) -> Any:
    if isinstance(v, str):
        return v.strip().lower()
    return v


def _normalize_optional_name(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, str):
        cleaned = v.strip()
        return cleaned if cleaned else None
    return v


def _validate_password_72_bytes(v: str) -> str:
    if len(v.encode("utf-8")) > 72:
        raise ValueError("Password must not exceed 72 UTF-8 bytes.")
    return v


class UserBase(BaseModel):
    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: Any) -> Any:
        return _normalize_email(v)


class UserCreate(UserBase):
    name: Optional[str] = Field(None, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, v: Any) -> Any:
        return _normalize_optional_name(v)

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, v: str) -> str:
        return _validate_password_72_bytes(v)


class UserUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=120)

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, v: Any) -> Any:
        return _normalize_optional_name(v)


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    name: Optional[str] = None
    is_superuser: bool = False
    is_verified: bool = False
    auth_provider: str = "local"
    has_github_token: bool = False
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UserRegisterResponse(UserResponse):
    verification_required: bool
    message: str


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=512)

    @field_validator("token", mode="before")
    @classmethod
    def strip_token(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v


class EmailActionRequest(BaseModel):
    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: Any) -> Any:
        return _normalize_email(v)


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=512)
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("token", mode="before")
    @classmethod
    def strip_token(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @field_validator("new_password")
    @classmethod
    def validate_password_bytes(cls, v: str) -> str:
        return _validate_password_72_bytes(v)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password_bytes(cls, v: str) -> str:
        return _validate_password_72_bytes(v)
