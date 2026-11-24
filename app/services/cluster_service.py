from sqlalchemy.orm import Session
from app.core.models import ClusterConfig

def get_cluster_dict(db: Session, cluster_name: str):
    c = db.query(ClusterConfig).filter(ClusterConfig.cluster_name == cluster_name).first()
    if not c: raise ValueError(f"集群 {cluster_name} 未配置")
    
    # 按逗号拆分为列表，支持 1 个或 2 个 URL
    base_urls = [url.strip().rstrip('/') for url in c.ranger_base_url.split(',') if url.strip()]

    return {
        'ranger': {
            'base_urls': base_urls, 
            'username': c.ranger_username, 
            'password': c.ranger_password,
            'hive_service_name': c.hive_service_name,
            'hdfs_service_name': c.hdfs_service_name, 
            'delta_service_name': c.delta_service_name, 
            'hbase_service_name': c.hbase_service_name,
        },
        'hdfs_default_fs': c.hdfs_default_fs,
        'hive_config': {'db_type': c.hive_db_type, 'host': c.hive_db_host, 'port': c.hive_db_port, 'db_name': c.hive_db_name, 'user': c.hive_db_user, 'password': c.hive_db_password},
        'hbase_rest_urls': c.hbase_rest_urls.split(',') if c.hbase_rest_urls else []
    }