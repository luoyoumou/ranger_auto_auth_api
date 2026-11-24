import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# 读取 yaml 中的 database url
with open('config/settings.yaml', 'r', encoding='utf-8') as f:
    config = yaml.safe_load(f)

SQLALCHEMY_DATABASE_URL = config.get('database', {}).get('url')

# 注意：由于您使用的是 postgresql，确保 psycopg2 驱动已安装
engine = create_engine(SQLALCHEMY_DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()