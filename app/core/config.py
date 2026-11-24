import logging

logger = logging.getLogger(__name__)


def normalize_hdfs_default_fs(hdfs_default_fs):
    """
    规范化 HDFS defaultFS 配置。
    说明：集群配置已迁移至 PostgreSQL（ClusterConfig 表），
    本文件原 load_config（从 settings.yaml 读取 clusters 段）已废弃并删除。
    """
    if not hdfs_default_fs:
        raise ValueError("hdfs_default_fs 不能为空")
    if hdfs_default_fs.startswith("hdfs://"):
        if hdfs_default_fs == "hdfs://":
            raise ValueError("hdfs_default_fs 不能仅仅是 'hdfs://'")
        return hdfs_default_fs
    elif not hdfs_default_fs.startswith("/"):
        return f"hdfs://{hdfs_default_fs}"
    else:
        raise ValueError(f"hdfs_default_fs 格式非法: {hdfs_default_fs}")