import sys
import os
# 将项目根目录添加到 Python 搜索路径中
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import SessionLocal
from app.core.models import User
from app.core.security import get_password_hash

def fix():
    db = SessionLocal()
    admin = db.query(User).filter(User.username == "admin").first()

    if admin:
        admin.password_hash = get_password_hash("admin123")
        db.commit()
        print("✅ admin 用户的密码已成功重置为: admin123")
    else:
        print("❌ 数据库中没有找到 admin 用户，请确保您之前的建表和初始化操作成功。")
    db.close()

if __name__ == "__main__":
    fix()