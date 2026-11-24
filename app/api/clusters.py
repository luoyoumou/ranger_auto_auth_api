from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.models import ClusterConfig
from app.core.deps import require_permission
from app.schemas.cluster import HiveTestRequest
from app.core.pre_checker import get_dialect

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
            'db_type': req.hive_db_type,
            'host': req.hive_db_host,
            'port': req.hive_db_port,
            'db_name': req.hive_db_name,
            'user': req.hive_db_user,
            'password': req.hive_db_password
        }
        dialect = get_dialect(req.hive_db_type)
        conn = dialect.get_connection(config)
        conn.close()
        return {"code": 200, "msg": "数据库连接成功！"}
    except Exception as e:
        return {"code": 400, "msg": f"数据库连接失败: {str(e)}"}