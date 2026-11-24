from pydantic import BaseModel, Field
from typing import Optional

class HiveTestRequest(BaseModel):
    hive_db_type: str = Field(..., description="mysql, postgresql 或 oracle")
    hive_db_host: str = Field(..., description="数据库主机")
    hive_db_port: int = Field(..., description="数据库端口")
    hive_db_name: str = Field(..., description="数据库名")
    hive_db_user: str = Field(..., description="数据库用户名")
    hive_db_password: str = Field(..., description="数据库密码")