from sqlalchemy import Column, Integer, String, Text, DateTime
from datetime import datetime
from app.database import Base

class PolicyRecord(Base):
    __tablename__ = "policy_records"

    id = Column(Integer, primary_key=True, index=True)
    cluster = Column(String(50), index=True)
    policy_type = Column(String(20))
    policy_name = Column(String(255), index=True)
    db_or_url = Column(String(500))
    
    # 4 组权限数据
    allow_user = Column(Text)
    allow_group = Column(Text)
    allow_permissions = Column(String(255))
    
    exclude_allow_user = Column(Text)
    exclude_allow_group = Column(Text)
    exclude_allow_permissions = Column(String(255))
    
    deny_user = Column(Text)
    deny_group = Column(Text)
    deny_permissions = Column(String(255))
    
    exclude_deny_user = Column(Text)
    exclude_deny_group = Column(Text)
    exclude_deny_permissions = Column(String(255))
    deny_all_other_access = Column(String(10), default="0")
    
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)