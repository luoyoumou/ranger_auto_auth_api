import re
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.deps import require_permission
from app.core.models import Policy, ClusterConfig
from app.core.pre_checker import fetch_hive_databases, fetch_hbase_namespaces
from app.schemas.policy import (
    PolicyRequest, PolicyDeleteRequest, PolicyRefreshRequest,
    PolicyCopyRequest, PolicyModifyRequest, PolicyToggleRequest
)
from app.services.auth_service import (
    process_auth_request, delete_policies, refresh_policies,
    copy_policy, modify_policy, get_cluster_ranger_identities,
    toggle_policy_status,
    get_cluster_hive_dbs, get_cluster_hive_tables,
    get_cluster_hbase_namespaces, get_cluster_hbase_tables
)

router = APIRouter()

@router.post("/execute", summary="执行授权/回收权限")
def execute_policy(req: PolicyRequest, db: Session = Depends(get_db), _=Depends(require_permission("policy:execute"))):
    return process_auth_request(req, db)

@router.get("/records", summary="查询历史策略记录")
def get_records(cluster_name: str = None, db: Session = Depends(get_db), _=Depends(require_permission("policy:read"))):
    query = db.query(Policy)
    if cluster_name and cluster_name != "all":
        query = query.filter(Policy.cluster_name == cluster_name)

    records = query.options(joinedload(Policy.items)).all()

    data = []
    for r in records:
        item = {
            "cluster_name": r.cluster_name,
            "policy_id": r.policy_id,
            "policy_type": r.policy_type,
            "policy_name": r.policy_name,
            "db_or_url": r.db_or_url,
            "hbase_cf": r.hbase_cf,
            "deny_all_other_access": r.deny_all_other_access,
            "is_enabled": r.is_enabled,
            "created_at": str(r.created_at) if r.created_at else None,
            "updated_at": str(r.updated_at) if r.updated_at else None,
            "details": []
        }

        for sub_item in r.items:
            item["details"].append({
                "item_type": sub_item.item_type,
                "user_name": [u.strip() for u in re.split(r'[;,]', sub_item.user_name) if u.strip()] if sub_item.user_name else [],
                "group_name": [g.strip() for g in re.split(r'[;,]', sub_item.group_name) if g.strip()] if sub_item.group_name else [],
                "permissions": [p.strip() for p in re.split(r'[;,]', sub_item.permissions) if p.strip()] if sub_item.permissions else []
            })
        data.append(item)

    return {"code": 200, "data": data}

@router.post("/delete", summary="删除策略 (支持按名或按对象)")
def delete_policy_api(req: PolicyDeleteRequest, db: Session = Depends(get_db), _=Depends(require_permission("policy:delete"))):
    return delete_policies(req, db)

@router.post("/refresh", summary="从 Ranger 刷新最新权限到数据库")
def refresh_policy_api(req: PolicyRefreshRequest, db: Session = Depends(get_db), _=Depends(require_permission("policy:execute"))):
    return refresh_policies(req, db)

@router.post("/copy", summary="拷贝策略 (同集群)")
def copy_policy_api(req: PolicyCopyRequest, db: Session = Depends(get_db), _=Depends(require_permission("policy:execute"))):
    return copy_policy(req, db)

@router.post("/modify", summary="修改已有策略 (全量覆盖四组权限)")
def modify_policy_api(req: PolicyModifyRequest, db: Session = Depends(get_db), _=Depends(require_permission("policy:modify"))):
    return modify_policy(req, db)

@router.get("/ranger/identities", summary="获取指定集群的 Ranger 用户或用户组列表")
def get_ranger_identities_api(cluster_name: str, type: str = "users", db: Session = Depends(get_db), _=Depends(require_permission("policy:read"))):
    data = get_cluster_ranger_identities(cluster_name, type, db)
    return {"code": 200, "data": data}

@router.post("/toggle", summary="启用/禁用策略")
def toggle_policy_api(req: PolicyToggleRequest, db: Session = Depends(get_db), _=Depends(require_permission("policy:modify"))):
    return toggle_policy_status(req, db)

@router.get("/hive/databases", summary="获取 Hive 数据库列表")
def get_hive_databases_api(cluster: str, db: Session = Depends(get_db), _=Depends(require_permission("policy:read"))):
    return {"code": 200, "data": get_cluster_hive_dbs(cluster, db)}

@router.get("/hive/tables", summary="获取 Hive 表列表")
def get_hive_tables_api(cluster: str, db_name: str, db: Session = Depends(get_db), _=Depends(require_permission("policy:read"))):
    return {"code": 200, "data": get_cluster_hive_tables(cluster, db_name, db)}

@router.get("/hbase/namespaces", summary="获取 HBase 命名空间列表")
def get_hbase_namespaces_api(cluster_name: str, db: Session = Depends(get_db), _=Depends(require_permission("policy:read"))):
    return {"code": 200, "data": get_cluster_hbase_namespaces(cluster_name, db)}

@router.get("/hbase/tables", summary="获取 HBase 表列表")
def get_hbase_tables_api(cluster_name: str, namespace: str, db: Session = Depends(get_db), _=Depends(require_permission("policy:read"))):
    return {"code": 200, "data": get_cluster_hbase_tables(cluster_name, namespace, db)}

# ==================== 极简测试接口 ====================
@router.get("/test/hive_dbs")
def test_get_hive_dbs(cluster_name: str, db: Session = Depends(get_db)):
    try:
        c = db.query(ClusterConfig).filter(ClusterConfig.cluster_name == cluster_name).first()
        if not c: return {"code": 400, "msg": "集群不存在"}
        hive_config = {
            'db_type': c.hive_db_type, 'host': c.hive_db_host, 'port': c.hive_db_port,
            'db_name': c.hive_db_name, 'user': c.hive_db_user, 'password': c.hive_db_password
        }
        res = fetch_hive_databases(cluster_name, hive_config)
        return {"code": 200, "data": res}
    except Exception as e:
        return {"code": 500, "msg": str(e)}

@router.get("/test/hbase_ns")
def test_get_hbase_ns(cluster_name: str, db: Session = Depends(get_db)):
    try:
        c = db.query(ClusterConfig).filter(ClusterConfig.cluster_name == cluster_name).first()
        if not c: return {"code": 400, "msg": "集群不存在"}
        urls = c.hbase_rest_urls.split(',') if c.hbase_rest_urls else []
        principal = c.hbase_kerberos_principal if c.hbase_kerberos_enabled else None
        keytab = c.hbase_kerberos_keytab if c.hbase_kerberos_enabled else None
        res = fetch_hbase_namespaces(
            cluster_name, urls,
            hbase_kerberos_principal=principal,
            hbase_kerberos_keytab=keytab
        )
        return {"code": 200, "data": res}
    except Exception as e:
        return {"code": 500, "msg": str(e)}