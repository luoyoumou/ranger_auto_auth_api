from sqlalchemy.orm import Session
from app.core.models import ClusterConfig


def get_cluster_dict(db: Session, cluster_name: str):
    c = db.query(ClusterConfig).filter(ClusterConfig.cluster_name == cluster_name).first()
    if not c:
        raise ValueError(f"集群 {cluster_name} 未配置")

    base_urls = [url.strip().rstrip('/') for url in c.ranger_base_url.split(',') if url.strip()]

    hdfs_kerberos_enabled = bool(c.hdfs_kerberos_enabled)
    hdfs_principal = c.hdfs_kerberos_principal if hdfs_kerberos_enabled else None
    hdfs_keytab = c.hdfs_kerberos_keytab if hdfs_kerberos_enabled else None
    hdfs_krb5_conf = c.hdfs_kerberos_krb5_conf if hdfs_kerberos_enabled else None

    hbase_kerberos_enabled = bool(c.hbase_kerberos_enabled)
    if hbase_kerberos_enabled:
        hbase_principal = c.hbase_kerberos_principal or (c.hdfs_kerberos_principal if hdfs_kerberos_enabled else None)
        hbase_keytab = c.hbase_kerberos_keytab or (c.hdfs_kerberos_keytab if hdfs_kerberos_enabled else None)
        hbase_krb5_conf = c.hbase_kerberos_krb5_conf or (c.hdfs_kerberos_krb5_conf if hdfs_kerberos_enabled else None)
    else:
        hbase_principal = None
        hbase_keytab = None
        hbase_krb5_conf = None

    return {
        'ranger': {
            'base_urls': base_urls,
            'username': c.ranger_username,
            'password': c.ranger_password,
            'hive_service_name': c.hive_service_name,
            'hdfs_service_name': c.hdfs_service_name,
            'hbase_service_name': c.hbase_service_name,
        },
        'hdfs': {
            'default_fs': c.hdfs_default_fs,
            'webhdfs_hosts': c.hdfs_webhdfs_hosts,
            'webhdfs_port': c.hdfs_webhdfs_port,
            'kerberos_enabled': hdfs_kerberos_enabled,
            'kerberos_principal': hdfs_principal,
            'kerberos_keytab': hdfs_keytab,
            'kerberos_krb5_conf': hdfs_krb5_conf,
        },
        'hive': {
            'db_type': c.hive_db_type,
            'host': c.hive_db_host,
            'port': c.hive_db_port,
            'db_name': c.hive_db_name,
            'user': c.hive_db_user,
            'password': c.hive_db_password,
        },
        'hbase': {
            'rest_urls': c.hbase_rest_urls.split(',') if c.hbase_rest_urls else [],
            'kerberos_enabled': hbase_kerberos_enabled,
            'kerberos_principal': hbase_principal,
            'kerberos_keytab': hbase_keytab,
            'kerberos_krb5_conf': hbase_krb5_conf,
        },
    }