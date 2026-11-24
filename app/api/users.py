from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.models import User, Role
from app.core.security import get_password_hash
from app.core.deps import require_permission
from app.schemas.user import UserCreate, UserUpdate

router = APIRouter()

@router.get("/")
def list_users(db: Session = Depends(get_db), _=Depends(require_permission("user:manage"))):
    users = db.query(User).all()
    return [{"id": u.id, "username": u.username, "roles": [r.role_name for r in u.roles], "is_active": u.is_active} for u in users]

@router.post("/")
def create_user(data: UserCreate, db: Session = Depends(get_db), _=Depends(require_permission("user:manage"))):
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(status_code=400, detail="用户已存在")
    roles = db.query(Role).filter(Role.role_name.in_(data.role_names)).all()
    user = User(username=data.username, password_hash=get_password_hash(data.password), roles=roles)
    db.add(user)
    db.commit()
    return {"msg": "创建成功"}

@router.put("/{user_id}")
def update_user(user_id: int, data: UserUpdate, db: Session = Depends(get_db), _=Depends(require_permission("user:manage"))):
    user = db.query(User).filter(User.id == user_id).first()
    if not user: raise HTTPException(status_code=404, detail="用户不存在")
    if data.password: user.password_hash = get_password_hash(data.password)
    if data.is_active is not None: user.is_active = data.is_active
    if data.role_names is not None:
        user.roles = db.query(Role).filter(Role.role_name.in_(data.role_names)).all()
    db.commit()
    return {"msg": "更新成功"}

@router.delete("/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), _=Depends(require_permission("user:manage"))):
    user = db.query(User).filter(User.id == user_id).first()
    if not user: raise HTTPException(status_code=404, detail="用户不存在")
    db.delete(user)
    db.commit()
    return {"msg": "删除成功"}