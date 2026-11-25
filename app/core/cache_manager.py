import redis
from redis.sentinel import Sentinel
from redis.cluster import RedisCluster, ClusterNode
import yaml
import logging
import hashlib

logger = logging.getLogger(__name__)

# 读取 yaml 配置
with open('config/settings.yaml', 'r', encoding='utf-8') as f:
    config = yaml.safe_load(f)

redis_conf = config.get('redis', {})
redis_client = None

try:
    mode = redis_conf.get('mode', 'standalone').lower()
    password = redis_conf.get('password') or None
    db = redis_conf.get('db', 0)
    
    if mode == 'sentinel':
        # ================= 哨兵模式 =================
        sentinels = []
        for addr in redis_conf.get('sentinel_addresses', []):
            host, port = addr.split(':')
            sentinels.append((host, int(port)))
            
        if not sentinels:
            raise ValueError("未配置 sentinel_addresses")
            
        master_name = redis_conf.get('sentinel_master_name', 'mymaster')
        sentinel_password = redis_conf.get('sentinel_password') or None
        
        sentinel_kwargs = {}
        if sentinel_password:
            sentinel_kwargs['password'] = sentinel_password
            sentinel_kwargs['socket_timeout'] = 2
            
        sentinel = Sentinel(sentinels, sentinel_kwargs=sentinel_kwargs)
        
        # 获取主节点连接 (用于读写，单机直连)
        redis_client = sentinel.master_for(
            master_name,
            password=password,
            db=db,
            decode_responses=True,
            socket_timeout=2,
            socket_connect_timeout=2
        )
        redis_client.ping()
        logger.info("Redis 哨兵模式连接成功")

    elif mode == 'cluster':
        # ================= 集群模式 =================
        nodes = []
        for node_str in redis_conf.get('startup_nodes', []):
            host, port = node_str.split(':')
            nodes.append(ClusterNode(host, int(port)))
            
        if not nodes:
            raise ValueError("未配置 startup_nodes")
            
        redis_client = RedisCluster(
            startup_nodes=nodes, 
            password=password, 
            decode_responses=True,
            socket_timeout=2,
            socket_connect_timeout=2,
            skip_full_coverage_check=True
        )
        redis_client.ping()
        logger.info("Redis 集群模式连接成功")

    else:
        # ================= 单机模式 =================
        redis_client = redis.Redis(
            host=redis_conf.get('host', '127.0.0.1'), 
            port=redis_conf.get('port', 6379),
            password=password, 
            db=db, 
            decode_responses=True, 
            socket_timeout=2,
            socket_connect_timeout=2
        )
        redis_client.ping()
        logger.info("Redis 单机模式连接成功")

except Exception as e:
    logger.warning(f"Redis 连接失败，将不使用缓存运行。错误详情: {e}")
    redis_client = None

TTL = redis_conf.get('ttl', 3600)

def get_hbase_cache_key(cluster_name, urls):
    return f"ranger_auth:hbase_tables:{cluster_name}:{hashlib.md5(str(urls).encode()).hexdigest()}"

def get_hbase_namespace_cache_key(cluster_name):
    return f"ranger_auth:hbase_namespaces:{cluster_name}"

def get_hbase_table_cache_key(cluster_name, namespace):
    return f"ranger_auth:hbase_tables:{cluster_name}:{namespace}"

def get_hive_db_cache_key(cluster_name):
    return f"ranger_auth:hive_dbs:{cluster_name}"

def get_hive_table_cache_key(cluster_name, db_name):
    return f"ranger_auth:hive_tables:{cluster_name}:{db_name}"

def get_ranger_users_cache_key(cluster_name):
    return f"ranger_auth:ranger_users:{cluster_name}"

def get_ranger_groups_cache_key(cluster_name):
    return f"ranger_auth:ranger_groups:{cluster_name}"