from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.models import User
from app.core.security import verify_password, create_access_token

router = APIRouter()

@router.post("/login")
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == form_data.username).first()
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(status_code=400, detail="用户名或密码错误")
    
    roles = [role.role_name for role in user.roles]
    permissions = list(set(p.permission_code for r in user.roles for p in r.permissions))
    
    token = create_access_token({"sub": user.username})
    return {
        "access_token": token, "token_type": "bearer",
        "user_info": {"username": user.username, "roles": roles, "permissions": permissions}
    }