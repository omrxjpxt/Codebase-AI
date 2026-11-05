from pydantic import BaseModel, EmailStr, ConfigDict, Field
import uuid
from datetime import datetime

class UserBase(BaseModel):
    email: EmailStr

class UserCreate(UserBase):
    password: str = Field(..., min_length=8, max_length=128)

class UserResponse(UserBase):
    id: uuid.UUID
    is_superuser: bool = False
    is_verified: bool = False
    auth_provider: str = "local"
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
