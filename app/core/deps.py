from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.models import User
from app.core.security import decode_access_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    payload = decode_access_token(token)
    if not payload: raise HTTPException(status_code=401, detail="Invalid Token")
    user = db.query(User).filter(User.username == payload.get("sub")).first()
    if not user or not user.is_active: raise HTTPException(status_code=401, detail="User inactive")
    return user

def require_permission(permission_code: str):
    def checker(current_user: User = Depends(get_current_user)):
        for role in current_user.roles:
            for perm in role.permissions:
                if perm.permission_code == permission_code: return current_user
        raise HTTPException(status_code=403, detail=f"Need {permission_code} permission")
    return checker