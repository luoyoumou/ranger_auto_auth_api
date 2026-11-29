import logging
logger = logging.getLogger(__name__)

import os
import re
import shutil
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.models import ClusterConfig
from app.core.deps import require_permission
from app.core.paths import keytab_dir
from app.schemas.cluster import (
    HiveTestRequest, HdfsTestRequest, HbaseTestRequest, KeytabUploadResponse
)
from app.core.pre_checker import get_dialect, test_hdfs_connection, test_hbase_connection

router = APIRouter()

@router.get("/")
def list_clusters(db: Session = Depends(get_db), _=Depends(require_permission("cluster:read"))):
    return db.query(ClusterConfig).all()

@router.post("/")
def create_cluster(data: dict, db: Session = Depends(get_db), _=Depends(require_permission("cluster:manage"))):
    if db.query(ClusterConfig).filter(ClusterConfig.cluster_name == data.get("cluster_name")).first():
        raise HTTPException(status_code=400, detail="集群已存在")
    new_cluster = ClusterConfig(**data)
    db.add(new_cluster)
    db.commit()
    return {"msg": "添加成功"}

@router.put("/{cluster_name}")
def update_cluster(cluster_name: str, data: dict, db: Session = Depends(get_db), _=Depends(require_permission("cluster:manage"))):
    cluster = db.query(ClusterConfig).filter(ClusterConfig.cluster_name == cluster_name).first()
    if not cluster: raise HTTPException(status_code=404, detail="集群不存在")
    for k, v in data.items(): setattr(cluster, k, v)
    db.commit()
    return {"msg": "更新成功"}

@router.post("/test-hive-connection", summary="测试 Hive 元数据库连通性")
def test_hive_connection(req: HiveTestRequest, _=Depends(require_permission("cluster:manage"))):
    try:
        config = {
            'db_type': req.hive_db_type, 'host': req.hive_db_host, 'port': req.hive_db_port,
            'db_name': req.hive_db_name, 'user': req.hive_db_user, 'password': req.hive_db_password
        }
        dialect = get_dialect(req.hive_db_type)
        conn = dialect.get_connection(config)
        conn.close()
        return {"code": 200, "msg": "数据库连接成功！"}
    except Exception as e:
        return {"code": 400, "msg": f"数据库连接失败: {str(e)}"}

@router.post("/test-hdfs-connection", summary="测试 WebHDFS / Kerberos 连通性")
def test_hdfs_connection_api(req: HdfsTestRequest, _=Depends(require_permission("cluster:manage"))):
    principal = req.kerberos_principal if req.kerberos_enabled else None
    keytab = req.kerberos_keytab if req.kerberos_enabled else None
    krb5_conf = req.kerberos_krb5_conf if req.kerberos_enabled else None
    ok, msg, _ = test_hdfs_connection(req.cluster_name, req.hdfs_webhdfs_hosts, req.hdfs_webhdfs_port, keytab, principal, krb5_conf)
    return {"code": 200 if ok else 400, "msg": msg}

@router.post("/test-hbase-connection", summary="测试 HBase REST / Kerberos 连通性")
def test_hbase_connection_api(req: HbaseTestRequest, _=Depends(require_permission("cluster:manage"))):
    logger.info(f"请求参数: {req}")
    principal = req.kerberos_principal if req.kerberos_enabled else None
    keytab = req.kerberos_keytab if req.kerberos_enabled else None
    krb5_conf = req.kerberos_krb5_conf if req.kerberos_enabled else None
    ok, msg, _ = test_hbase_connection(req.cluster_name, req.hbase_rest_urls, keytab, principal, krb5_conf)
    return {"code": 200 if ok else 400, "msg": msg}

@router.post("/upload-keytab", response_model=KeytabUploadResponse, summary="上传 keytab 文件")
def upload_keytab(
    cluster_name: str = Form(...), service: str = Form(..., description="hdfs 或 hbase"),
    principal: str = Form(...), file: UploadFile = File(...), _=Depends(require_permission("cluster:manage"))
):
    if service not in ("hdfs", "hbase"): raise HTTPException(status_code=400, detail="service 只能是 hdfs 或 hbase")
    if not principal or "@" not in principal: raise HTTPException(status_code=400, detail="principal 必须包含 @REALM")
    
    user_part = principal.split("@", 1)[0].strip()
    
    # 【核心修复】将 / 和 \ 替换为 _，防止被文件系统误认为目录层级
    user_part = re.sub(r'[\\/]', '_', user_part)
    
    target_dir = keytab_dir(cluster_name, service)
    os.makedirs(target_dir, exist_ok=True)
    
    filename = f"{user_part}.keytab"
    abs_path = os.path.join(target_dir, filename)
    try:
        with open(abs_path, "wb") as out: shutil.copyfileobj(file.file, out)
    finally: file.file.close()

    rel_path = os.path.relpath(abs_path, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))).replace("\\", "/")
    return KeytabUploadResponse(relative_path=rel_path, filename=filename)

@router.get("/krb5-template", summary="获取默认的 krb5.conf 模板")
def get_krb5_template(_=Depends(require_permission("cluster:manage"))):
    template = """[libdefaults]
  default_realm = WANFENG169.COM
  dns_lookup_realm = false
  dns_lookup_kdc = true
  rdns = false
  ticket_lifetime = 24h
  forwardable = true
  udp_preference_limit = 0

[realms]
  WANFENG169.COM = {
  kdc = hdp-ipa01.wanfeng169.com:88
  kdc = hdp-ipa02.wanfeng169.com:88
  master_kdc = hdp-ipa01.wanfeng169.com:88
  admin_server = hdp-ipa01.wanfeng169.com:749
  default_domain = wanfeng169.com
}

[domain_realm]
  .wanfeng169.com = WANFENG169.COM
  wanfeng169.com = WANFENG169.COM
  win01.wanfeng169.com = WANFENG169.COM
  master01.wanfeng169.com = WANFENG169.COM
  master02.wanfeng169.com = WANFENG169.COM
"""
    return {"code": 200, "data": {"template": template}}

@router.post("/upload-krb5-conf", summary="保存 krb5.conf 配置（上传或文本生成）")
def upload_krb5_conf(
    cluster_name: str = Form(...), service: str = Form(..., description="hdfs 或 hbase"),
    file: UploadFile = File(None), content: str = Form(None), _=Depends(require_permission("cluster:manage"))
):
    if service not in ("hdfs", "hbase"): raise HTTPException(status_code=400, detail="service 只能是 hdfs 或 hbase")

    target_dir = os.path.join("config", cluster_name, "kerberos")
    os.makedirs(target_dir, exist_ok=True)
    
    filename = f"{service}_krb5.conf"
    abs_path = os.path.join(target_dir, filename)

    try:
        if file:
            with open(abs_path, "wb") as out: shutil.copyfileobj(file.file, out)
        elif content:
            with open(abs_path, "w", encoding="utf-8") as out: out.write(content)
        else:
            raise HTTPException(status_code=400, detail="必须提供文件或文本内容")
    finally:
        if file: file.file.close()

    rel_path = abs_path.replace("\\", "/")
    return {"relative_path": rel_path, "msg": "krb5 配置保存成功"}