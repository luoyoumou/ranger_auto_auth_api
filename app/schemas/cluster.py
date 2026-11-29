from pydantic import BaseModel, Field
from typing import Optional

class HiveTestRequest(BaseModel):
    hive_db_type: str = Field(..., description="mysql, postgresql 或 oracle")
    hive_db_host: str = Field(..., description="数据库主机")
    hive_db_port: int = Field(..., description="数据库端口")
    hive_db_name: str = Field(..., description="数据库名")
    hive_db_user: str = Field(..., description="数据库用户名")
    hive_db_password: str = Field(..., description="数据库密码")

class HdfsTestRequest(BaseModel):
    cluster_name: str = Field(..., description="集群名称")
    hdfs_webhdfs_hosts: str = Field(..., description="多台 NameNode 主机")
    hdfs_webhdfs_port: int = Field(..., description="WebHDFS 端口")
    kerberos_enabled: bool = Field(False, description="是否启用 Kerberos")
    kerberos_principal: Optional[str] = Field(None)
    kerberos_keytab: Optional[str] = Field(None)
    kerberos_krb5_conf: Optional[str] = Field(None)

class HbaseTestRequest(BaseModel):
    cluster_name: str = Field(..., description="集群名称")
    hbase_rest_urls: str = Field(..., description="逗号分隔的 REST URL")
    kerberos_enabled: bool = Field(False, description="是否启用 Kerberos")
    kerberos_principal: Optional[str] = Field(None)
    kerberos_keytab: Optional[str] = Field(None)
    kerberos_krb5_conf: Optional[str] = Field(None)

class KeytabUploadResponse(BaseModel):
    relative_path: str = Field(...)
    filename: str