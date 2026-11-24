from pydantic import BaseModel
from typing import List

class UserCreate(BaseModel):
    username: str
    password: str
    role_names: List[str]

class UserUpdate(BaseModel):
    password: str = None
    role_names: List[str] = None
    is_active: bool = None