import subprocess
import logging
import pymysql
import re
import requests
import urllib3
import json
from app.core.cache_manager import (
    redis_client, TTL,
    get_hbase_cache_key, get_hbase_namespace_cache_key, get_hbase_table_cache_key,
    get_hive_db_cache_key, get_hive_table_cache_key
)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)

# --- 数据库方言适配器 ---
class BaseDialect:
    def get_connection(self, config): raise NotImplementedError
    def get_db_sql(self): raise NotImplementedError
    def get_table_sql(self): raise NotImplementedError
    def get_db_location_col(self): raise NotImplementedError
    def get_table_location_col(self): raise NotImplementedError

class MySQLDialect(BaseDialect):
    def get_connection(self, config):
        import pymysql
        return pymysql.connect(
            host=config.get('host', '127.0.0.1'), 
            port=int(config.get('port', 3306)),
            user=config.get('user', 'root'), 
            password=config.get('password', ''), 
            database=config.get('db_name', 'hive'), 
            charset='utf8mb4', 
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=5
        )
    def get_db_sql(self): return "SELECT DB_LOCATION_URI FROM DBS WHERE NAME=%s"
    def get_table_sql(self): return "SELECT SDS.LOCATION FROM TBLS JOIN DBS ON TBLS.DB_ID = DBS.DB_ID JOIN SDS ON TBLS.SD_ID = SDS.SD_ID WHERE DBS.NAME=%s AND TBLS.TBL_NAME=%s"
    def get_db_location_col(self): return "DB_LOCATION_URI"
    def get_table_location_col(self): return "LOCATION"

class PostgreSQLDialect(BaseDialect):
    def get_connection(self, config):
        import psycopg2
        conn = psycopg2.connect(
            host=config.get('host', '127.0.0.1'),
            port=int(config.get('port', 5432)),
            user=config.get('user', 'postgres'),
            password=config.get('password', ''),
            dbname=config.get('db_name', 'hive'),
            options='-c search_path=public',
            connect_timeout=5
        )
        return conn
    def get_db_sql(self): return 'SELECT "DB_LOCATION_URI" FROM "DBS" WHERE "NAME"=%s'
    def get_table_sql(self):
        return """
            SELECT sds."LOCATION" 
            FROM "TBLS" tbls 
            JOIN "DBS" dbs ON tbls."DB_ID" = dbs."DB_ID" 
            JOIN "SDS" sds ON tbls."SD_ID" = sds."SD_ID" 
            WHERE dbs."NAME"=%s AND tbls."TBL_NAME"=%s
        """
    def get_db_location_col(self): return "DB_LOCATION_URI"
    def get_table_location_col(self): return "LOCATION"

class OracleDialect(BaseDialect):
    def get_connection(self, config):
        import cx_Oracle
        dsn = cx_Oracle.makedsn(config.get('host'), config.get('port', 1521), service_name=config.get('db_name'))
        return cx_Oracle.connect(user=config.get('user'), password=config.get('password'), dsn=dsn)
    def get_db_sql(self): return "SELECT DB_LOCATION_URI FROM DBS WHERE NAME=:1"
    def get_table_sql(self): return "SELECT SDS.LOCATION FROM TBLS JOIN DBS ON TBLS.DB_ID = DBS.DB_ID JOIN SDS ON TBLS.SD_ID = SDS.SD_ID WHERE DBS.NAME=:1 AND TBLS.TBL_NAME=:2"
    def get_db_location_col(self): return "DB_LOCATION_URI"
    def get_table_location_col(self): return "LOCATION"

def get_dialect(db_type):
    db_type = db_type.lower()
    if db_type == 'mysql': return MySQLDialect()
    elif db_type in ['postgresql', 'postgres']: return PostgreSQLDialect()
    elif db_type == 'oracle': return OracleDialect()
    else: raise ValueError(f"不支持的数据库类型: {db_type}")

# --- 核心校验 ---
def run_shell_cmd(cmd):
    try:
        result = subprocess.run(cmd, shell=True, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return True, result.stdout.strip()
    except subprocess.CalledProcessError as e:
        return False, e.stderr.strip()
    except FileNotFoundError:
        return False, "找不到命令"

def validate_delta_path(dbtb_or_url, hdfs_default_fs):
    dbtb_or_url = dbtb_or_url.strip()
    if not (dbtb_or_url.startswith('/') or dbtb_or_url.startswith('hdfs://')):
        return False, f"Delta 路径非法: {dbtb_or_url}", None
    if dbtb_or_url.startswith('/'):
        check_path = f"{hdfs_default_fs.rstrip('/')}{dbtb_or_url}"
    else:
        if not dbtb_or_url.startswith(hdfs_default_fs):
            return False, f"Delta 路径前缀错误: {dbtb_or_url}", None
        check_path = dbtb_or_url
    is_success, stderr_msg = run_shell_cmd(f"hdfs dfs -test -e {check_path}")
    if not is_success:
        return False, f"Delta HDFS 路径不存在或无法访问: {check_path} | 错误详情: {stderr_msg}", None
    is_success_log, _ = run_shell_cmd(f"hdfs dfs -test -d {check_path}/_delta_log")
    level_msg = "表级别路径" if is_success_log else "库级别路径"
    return True, f"{check_path} ({level_msg})", check_path

def validate_hive_meta(db_or_table, hive_config, hdfs_default_fs):
    if db_or_table.startswith('/'):
        return False, "Hive 库表名不能以 '/' 开头", None
    db_type = hive_config.get('db_type', 'mysql')
    dialect = get_dialect(db_type)
    conn = None
    try:
        conn = dialect.get_connection(hive_config)
        if db_type.lower() == 'postgresql':
            import psycopg2.extras
            cursor = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        else:
            cursor = conn.cursor()
        raw_location = None
        if "." in db_or_table:
            db_name, tb_name = db_or_table.split(".", 1)
            sql = dialect.get_table_sql()
            cursor.execute(sql, (db_name, tb_name))
            result = cursor.fetchone()
            if result: 
                raw_location = result[dialect.get_table_location_col()]
        else:
            db_name = db_or_table
            sql = dialect.get_db_sql()
            cursor.execute(sql, (db_name,))
            result = cursor.fetchone()
            if result: 
                raw_location = result[dialect.get_db_location_col()]
        cursor.close()
        if raw_location:
            raw_location = str(raw_location).strip()
            final_location = re.sub(r'^hdfs://[^/]+', '', raw_location)
            if not final_location.startswith('/'):
                parts = final_location.split('/', 1)
                final_location = '/' + parts[1] if len(parts) > 1 else '/' + final_location
            return True, f"Hive 资源存在，HDFS 路径: {final_location}", final_location
        
        # 【修改】：返回具体的表名，方便前端排查
        return False, f"Hive 库/表不存在: {db_or_table}", None
    except Exception as e:
        logger.error(f"查询 Hive 元数据 ({db_type}) 失败: {str(e)}")
        # 【修改】：把真实的 SQL 报错抛出去
        return False, f"Hive 元数据查询异常 ({db_type}): {str(e)}", None
    finally:
        if conn: conn.close()

def validate_hbase_meta(cluster_name, table_name, hbase_rest_urls, cf_name="*"):
    if not hbase_rest_urls:
        return False, "未配置 hbase_rest_urls", None
    if isinstance(hbase_rest_urls, str):
        hbase_rest_urls = [hbase_rest_urls]

    # 【兜底】不带冒号且不以 :* 结尾，视为 Namespace 授权
    if ":" not in table_name and not table_name.endswith(":*"):
        table_name = f"{table_name}:*"

    is_namespace = table_name.endswith(":*")
    target_ns = table_name[:-2] if is_namespace else None

    # 1. 查 Redis 缓存
    cache_key = get_hbase_cache_key(cluster_name, hbase_rest_urls)
    existing_tables = []
    if redis_client:
        cached_tables = redis_client.get(cache_key)
        if cached_tables:
            existing_tables = json.loads(cached_tables)
            logger.info("[Redis] 命中 HBase 表列表缓存")

    for url in hbase_rest_urls:
        base_url = url.rstrip('/')

        # 2. 如果没有缓存，请求 API
        if not existing_tables:
            try:
                list_url = f"{base_url}/"
                response = requests.get(list_url, timeout=5, headers={"Accept": "application/json"}, verify=False)
                if response.status_code == 200:
                    try:
                        data = response.json()
                        existing_tables = [t.get('name') for t in data.get('table', [])]
                    except ValueError:
                        existing_tables = [t.strip() for t in response.text.splitlines() if t.strip()]

                    # 写入缓存
                    if redis_client and existing_tables:
                        redis_client.setex(cache_key, TTL, json.dumps(existing_tables))
                        logger.info("[Redis] 更新 HBase 表列表缓存")
                else:
                    continue
            except Exception as e:
                logger.warning(f"连接 HBase REST API 失败: {e}")
                continue

        # 3. 校验
        if is_namespace:
            # 【核心修复】只要 Namespace 存在即可，不要求其下有表
            # 从表列表中提取所有已存在的 namespace 前缀
            existing_ns = set()
            for t in existing_tables:
                if ":" in t:
                    existing_ns.add(t.split(":", 1)[0])
            # HBase 系统内置命名空间，永远视为存在
            existing_ns.update({"default", "hbase"})

            if target_ns not in existing_ns:
                return False, f"HBase 命名空间 [{target_ns}] 不存在", None
            return True, f"HBase 命名空间校验通过: {target_ns}", None

        # 表级别校验
        if table_name not in existing_tables:
            return False, f"HBase 表不存在: {table_name}", None

        # 列簇校验
        if cf_name and cf_name != "*":
            schema_url = f"{base_url}/{table_name}/schema"
            schema_res = requests.get(schema_url, timeout=5, headers={"Accept": "application/json"}, verify=False)
            if schema_res.status_code == 200:
                try:
                    column_schemas = schema_res.json().get('ColumnSchema', [])
                    existing_cfs = {c.get('name') for c in column_schemas if c.get('name')}
                    if cf_name not in existing_cfs:
                        return False, f"HBase 表 [{table_name}] 中不存在列簇 [{cf_name}]", None
                except ValueError:
                    pass

        return True, f"HBase 资源校验通过: {table_name}", None

    return False, "HBase API 连接异常", None

# --- 给前端使用的专用查询接口逻辑 ---
def fetch_hive_databases(cluster_name, hive_config):
    """获取 Hive 库列表（带缓存），供前端下拉框使用"""
    cache_key = get_hive_db_cache_key(cluster_name)
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached: 
                logger.info(f"[Redis] 命中 Hive 库列表缓存: {cluster_name}")
                return json.loads(cached)
        except Exception as e:
            logger.warning(f"[Redis] 读取缓存失败: {e}")
        
    db_type = hive_config.get('db_type', 'mysql')
    dialect = get_dialect(db_type)
    
    conn = None
    try:
        logger.info(f"尝试连接 Hive 元数据库: {hive_config.get('host')}:{hive_config.get('port')}")
        conn = dialect.get_connection(hive_config)
        cursor = conn.cursor()
        sql = "SELECT NAME FROM DBS" if db_type == 'mysql' else 'SELECT "NAME" FROM "DBS"'
        cursor.execute(sql)
        dbs = [row['NAME'] if isinstance(row, dict) else row[0] for row in cursor.fetchall()]
        cursor.close()
        logger.info(f"成功获取 Hive 库列表，共 {len(dbs)} 个")
    except Exception as e:
        # 这里把驱动的详细错误抛出来
        logger.error(f"Hive 元数据库查询异常: {type(e).__name__} - {str(e)}")
        raise Exception(f"数据库连接或查询失败: {type(e).__name__} - {str(e)}")
    finally:
        if conn:
            conn.close()
        
    if redis_client:
        try:
            redis_client.setex(cache_key, TTL, json.dumps(dbs))
        except Exception as e:
            logger.warning(f"[Redis] 写入缓存失败: {e}")
    return dbs

def fetch_hive_tables(cluster_name, hive_config, db_name):
    """获取指定 Hive 库下的表列表（带缓存），供前端下拉框使用"""
    cache_key = get_hive_table_cache_key(cluster_name, db_name)
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached: return json.loads(cached)
        except Exception as e:
            logger.warning(f"[Redis] 读取缓存失败: {e}")
            
    db_type = hive_config.get('db_type', 'mysql')
    dialect = get_dialect(db_type)
    conn = dialect.get_connection(hive_config)
    try:
        cursor = conn.cursor()
        if db_type == 'mysql':
            sql = "SELECT TBLS.TBL_NAME FROM TBLS JOIN DBS ON TBLS.DB_ID = DBS.DB_ID WHERE DBS.NAME=%s"
        else:
            sql = 'SELECT tbls."TBL_NAME" FROM "TBLS" tbls JOIN "DBS" dbs ON tbls."DB_ID" = dbs."DB_ID" WHERE dbs."NAME"=%s'
        cursor.execute(sql, (db_name,))
        
        tables = []
        for row in cursor.fetchall():
            if isinstance(row, dict):
                # 字典取键名
                tables.append(list(row.values())[0])
            else:
                # 元组取下标
                tables.append(row[0])
                
        cursor.close()
    except Exception as e:
        logger.error(f"获取 Hive 表查询异常: {e}")
        tables = []
    finally:
        conn.close()
        
    if redis_client:
        redis_client.setex(cache_key, TTL, json.dumps(tables))
    return tables

def fetch_hbase_namespaces(cluster_name, hbase_rest_urls):
    """从 HBase REST API 获取所有的 Namespace（带 Redis 缓存，按集群区分）"""
    import requests
    import urllib3
    import json
    from app.core.cache_manager import redis_client, TTL, get_hbase_namespace_cache_key

    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    if not hbase_rest_urls:
        return ["default"]
    if isinstance(hbase_rest_urls, str):
        hbase_rest_urls = [hbase_rest_urls]

    # HBase 系统内置命名空间，不向用户暴露（hbase 下全是系统表）
    SYSTEM_NAMESPACES = {"hbase"}

    cache_key = get_hbase_namespace_cache_key(cluster_name)
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached is not None:
                logger.info(f"[Redis] 命中 HBase 命名空间缓存: {cluster_name}")
                return json.loads(cached)
        except Exception as e:
            logger.warning(f"[Redis] 读取 HBase 命名空间缓存失败: {e}")

    for url in hbase_rest_urls:
        try:
            base_url = url.strip().rstrip('/')
            logger.info(f"正在请求 HBase REST API: {base_url}/namespaces")
            response = requests.get(f"{base_url}/namespaces", timeout=5, verify=False)

            if response.status_code == 200:
                ns_list = []
                try:
                    data = response.json()
                    if isinstance(data, dict) and 'Namespace' in data:
                        for item in data['Namespace']:
                            if isinstance(item, dict) and 'name' in item:
                                ns_list.append(item['name'])
                            elif isinstance(item, str):
                                ns_list.append(item)
                    elif isinstance(data, list):
                        for item in data:
                            if isinstance(item, dict) and 'name' in item:
                                ns_list.append(item['name'])
                            elif isinstance(item, str):
                                ns_list.append(item)
                except ValueError:
                    ns_list = [line.strip() for line in response.text.splitlines() if line.strip()]

                if ns_list:
                    # 1. 去重 + 过滤系统保留命名空间（hbase 不展示给用户授权）
                    filtered = sorted(set(n for n in ns_list if n and n not in SYSTEM_NAMESPACES))

                    # 2. 确保 default 始终存在（如果 API 没返回，或它被过滤逻辑漏掉）
                    if "default" not in filtered:
                        filtered.append("default")

                    # 3. 排序：业务 namespace 按字母序在前，default 放最后
                    business = sorted([n for n in filtered if n != "default"])
                    result = business + (["default"] if "default" in filtered else [])

                    if redis_client:
                        try:
                            redis_client.setex(cache_key, TTL, json.dumps(result))
                        except Exception as e:
                            logger.warning(f"[Redis] 写入 HBase 命名空间缓存失败: {e}")
                    return result
            else:
                logger.warning(f"HBase 接口返回异常状态码: {response.status_code}, 内容: {response.text}")

        except Exception as e:
            logger.warning(f"连接 HBase REST API ({url}) 失败: {e}")
            continue

    logger.warning("所有 HBase REST URL 均失败，将只返回 default")
    return ["default"]

def fetch_hbase_tables(cluster_name, hbase_rest_urls, namespace="default"):
    import requests
    import urllib3
    import json
    from app.core.cache_manager import redis_client, TTL

    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    if not hbase_rest_urls:
        return []
    if isinstance(hbase_rest_urls, str):
        hbase_rest_urls = [hbase_rest_urls]

    cache_key = get_hbase_table_cache_key(cluster_name, namespace)

    # 1. 查 Redis
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached is not None:
                logger.info(f"[Redis] 命中 HBase 表列表缓存: {namespace}")
                return json.loads(cached)
        except Exception as e:
            logger.warning(f"[Redis] 读取 HBase 表缓存失败: {e}")

    # 2. 请求 HBase API
    for url in hbase_rest_urls:
        try:
            base_url = url.strip().rstrip('/')
            list_url = f"{base_url}/namespaces/{namespace}/tables"
            
            headers = {"Accept": "application/json"}
            logger.info(f"【HBase 调试】请求 API: {list_url}")
            response = requests.get(list_url, timeout=5, headers=headers, verify=False)
            
            if response.status_code == 200:
                try:
                    # 解析标准 JSON
                    data = response.json()
                    tables = []
                    if isinstance(data, dict) and 'table' in data:
                        tables = [item.get('name') for item in data['table'] if item.get('name')]
                    elif isinstance(data, list):
                        tables = [item.get('name') if isinstance(item, dict) else str(item) for item in data]
                    
                    tables = sorted(list(set(tables)))
                    logger.info(f"【HBase 调试】成功解析表: {tables}")
                    
                    # 3. 写入 Redis
                    if redis_client:
                        try:
                            redis_client.setex(cache_key, TTL, json.dumps(tables))
                        except Exception as e:
                            logger.warning(f"[Redis] 写入 HBase 表缓存失败: {e}")
                    
                    return tables
                except ValueError:
                    logger.error(f"【HBase 调试】JSON 解析失败，返回内容: {response.text[:100]}")
        except Exception as e:
            logger.error(f"【HBase 调试】请求异常: {e}")
            continue
            
    return []

