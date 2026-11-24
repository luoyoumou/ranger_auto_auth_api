import logging

# ==================== 配置日志 ====================
# 配置根 Logger 的级别和输出格式
logging.basicConfig(
    level=logging.INFO,  # 设置全局最低日志级别为 INFO
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s", # 日志格式：时间 - 级别 - 模块名 - 消息
    handlers=[
        logging.StreamHandler() # 将日志输出到控制台（黑窗口）
    ]
)

# 为了防止 Uvicorn 的默认访问日志（比如 GET /api/xxx）被我们覆盖，
# 我们可以单独获取 Uvicorn 的 logger 并确保其级别
logger = logging.getLogger("uvicorn.access")
logger.setLevel(logging.INFO)
# =================================================

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.database import engine, Base, SessionLocal
from app.core.security import get_password_hash
from app.core.models import User, Role
from app.api import auth, users, clusters, endpoints

app = FastAPI(title="Ranger 自动化权限管理系统 API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api/v1/auth", tags=["Auth"])
app.include_router(users.router, prefix="/api/v1/users", tags=["Users"])
app.include_router(clusters.router, prefix="/api/v1/clusters", tags=["Clusters"])
app.include_router(endpoints.router, prefix="/api/v1/policy", tags=["Policy"])

@app.on_event("startup")
def startup_event():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    # 初始化超级管理员
    if not db.query(User).filter(User.username == "admin").first():
        admin_role = db.query(Role).filter(Role.role_name == "admin").first()
        if admin_role:
            admin = User(username="admin", password_hash=get_password_hash("admin123"), roles=[admin_role])
            db.add(admin)
            db.commit()
    db.close()