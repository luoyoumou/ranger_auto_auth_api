from pydantic import BaseModel, Field, model_validator
from typing import Optional, List


class PolicyItemSchema(BaseModel):
    users: List[str] = Field(default_factory=list, description="用户列表")
    groups: List[str] = Field(default_factory=list, description="用户组列表")
    permissions: List[str] = Field(default_factory=list, description="权限列表")


class PolicyRequest(BaseModel):
    cluster_name: str = Field(..., description="集群名称")
    policy_type: str = Field(..., description="hive, hdfs 或 hbase")
    action: str = Field("add", description="add 或 remove")
    db_or_url: str = Field(..., description="资源名")
    hbase_cf: str = Field("*", description="HBase 列簇名")
    resource_column: str = Field("*", description="HBase Column")

    allow_items: List[PolicyItemSchema] = Field(default_factory=list)
    exclude_allow_items: List[PolicyItemSchema] = Field(default_factory=list)
    deny_items: List[PolicyItemSchema] = Field(default_factory=list)
    exclude_deny_items: List[PolicyItemSchema] = Field(default_factory=list)

    deny_all_other_access: str = Field("0", description="1 或 0")


class ApiResponse(BaseModel):
    code: int = Field(200, description="状态码")
    msg: str = Field("success", description="提示信息")
    data: Optional[dict] = Field(None, description="返回数据")


class PolicyDeleteRequest(BaseModel):
    cluster_name: str = Field(..., description="集群名称")
    policy_type: str = Field(..., description="hive, hdfs 或 hbase (必填)")

    policy_name: Optional[str] = Field(None, description="要删除的单个策略名称")
    db_or_url: Optional[str] = Field(None, description="要删除的单个库、表或路径")

    policy_names: Optional[List[str]] = Field(None, description="要删除的多个策略名称")
    db_or_urls: Optional[List[str]] = Field(None, description="要删除的多个对象名称")

    hbase_cf: str = Field("*", description="HBase 列簇名")

    @model_validator(mode='after')
    def check_delete_target(self):
        has_policy = bool(self.policy_name or self.policy_names)
        has_obj = bool(self.db_or_url or self.db_or_urls)

        if not has_policy and not has_obj:
            raise ValueError("必须提供 policy_name(s) 或者 db_or_url(s) 其中之一")
        if has_policy and has_obj:
            raise ValueError("policy 与 db_or_url 不能同时传入")
        return self


class PolicyRefreshRequest(BaseModel):
    cluster_name: str = Field(..., description="集群名称")
    policy_type: str = Field(..., description="hive, hdfs 或 hbase")
    policy_names: List[str] = Field(..., description="要刷新的策略名称列表")


class PolicyCopyRequest(BaseModel):
    cluster_name: str = Field(..., description="集群名称")
    source_policy_name: str = Field(..., description="源策略名称")
    policy_type: str = Field(..., description="hive, hdfs 或 hbase")

    target_db_or_url: str = Field(..., description="目标对象")
    target_hbase_cf: str = Field("*", description="目标 HBase 列簇名")
    target_resource_column: str = Field("*", description="目标 HBase Column")

    allow_items: List[PolicyItemSchema] = Field(default_factory=list)
    exclude_allow_items: List[PolicyItemSchema] = Field(default_factory=list)
    deny_items: List[PolicyItemSchema] = Field(default_factory=list)
    exclude_deny_items: List[PolicyItemSchema] = Field(default_factory=list)

    deny_all_other_access: str = Field("0", description="1 或 0")


class PolicyModifyRequest(BaseModel):
    cluster_name: str = Field(..., description="集群名称")
    policy_name: str = Field(..., description="要修改的策略名称")

    db_or_url: Optional[str] = Field(None, description="新的资源名（库/表/路径），不填则沿用")
    hbase_cf: Optional[str] = Field(None, description="HBase 列簇，不填沿用")
    resource_column: Optional[str] = Field(None, description="column 资源，不填沿用 Ranger 现有")

    allow_items: List[PolicyItemSchema] = Field(default_factory=list)
    exclude_allow_items: List[PolicyItemSchema] = Field(default_factory=list)
    deny_items: List[PolicyItemSchema] = Field(default_factory=list)
    exclude_deny_items: List[PolicyItemSchema] = Field(default_factory=list)

    deny_all_other_access: str = Field("0", description="1 或 0")


class PolicyToggleRequest(BaseModel):
    cluster_name: str = Field(..., description="集群名称")
    policy_type: str = Field(..., description="hive, hdfs 或 hbase")
    policy_names: List[str] = Field(..., description="要启用/禁用的策略名称列表")
    enable: bool = Field(..., description="True 为启用，False 为禁用")