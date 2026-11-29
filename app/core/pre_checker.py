import subprocess
import logging
import pymysql
import re
import os
import requests
import urllib3
import json
import threading
import hashlib
from requests_gssapi import HTTPSPNEGOAuth, OPTIONAL
from app.core.cache_manager import (
    redis_client, TTL,
    get_hbase_cache_key, get_hbase_namespace_cache_key, get_hbase_table_cache_key,
    get_hive_db_cache_key, get_hive_table_cache_key
)
from app.core.paths import resolve_path

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)

_kerberos_lock = threading.Lock()

# ==================== 数据库方言适配器 ====================
class BaseDialect:
    def get_connection(self, config): raise NotImplementedError
    def get_db_sql(self): raise NotImplementedError
    def get_table_sql(self): raise NotImplementedError
    def get_db_location_col(self): raise NotImplementedError
    def get_table_location_col(self): raise NotImplementedError


class MySQLDialect(BaseDialect):
    def get_connection(self, config):
        return pymysql.connect(
            host=config.get('host', '127.0.0.1'), port=int(config.get('port', 3306)),
            user=config.get('user', 'root'), password=config.get('password', ''),
            database=config.get('db_name', 'hive'), charset='utf8mb4',
            cursorclass=pymysql.cursors.DictCursor, connect_timeout=5
        )
    def get_db_sql(self): return "SELECT DB_LOCATION_URI FROM DBS WHERE NAME=%s"
    def get_table_sql(self): return "SELECT SDS.LOCATION FROM TBLS JOIN DBS ON TBLS.DB_ID = DBS.DB_ID JOIN SDS ON TBLS.SD_ID = SDS.SD_ID WHERE DBS.NAME=%s AND TBLS.TBL_NAME=%s"
    def get_db_location_col(self): return "DB_LOCATION_URI"
    def get_table_location_col(self): return "LOCATION"


class PostgreSQLDialect(BaseDialect):
    def get_connection(self, config):
        import psycopg2
        return psycopg2.connect(
            host=config.get('host', '127.0.0.1'), port=int(config.get('port', 5432)),
            user=config.get('user', 'postgres'), password=config.get('password', ''),
            dbname=config.get('db_name', 'hive'), options='-c search_path=public',
            connect_timeout=5
        )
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


# ==================== 核心认证 ====================
def _build_kerberos_auth(cluster_name, service, principal, keytab_rel_path, krb5_conf_rel_path=None):
    if not principal or not keytab_rel_path:
        return None

    keytab_abs = resolve_path(keytab_rel_path)
    krb5_abs = resolve_path(krb5_conf_rel_path) if krb5_conf_rel_path else None

    if not os.path.exists(keytab_abs):
        logger.warning(f"Kerberos keytab 文件不存在: {keytab_abs}")
        return None

    cache_dir = resolve_path(f"config/{cluster_name}/kerberos")
    os.makedirs(cache_dir, exist_ok=True)
    
    safe_principal = hashlib.md5(principal.encode()).hexdigest()
    cache_path = os.path.join(cache_dir, f"{safe_principal}_{service}_krb5cc")

    with _kerberos_lock:
        env = os.environ.copy()
        if krb5_abs: env['KRB5_CONFIG'] = krb5_abs
        env['KRB5CCNAME'] = f"FILE:{cache_path}"

        need_kinit = True
        if os.path.exists(cache_path):
            try:
                proc = subprocess.run(["klist", "-s"], capture_output=True, text=True, env=env, timeout=5)
                if proc.returncode == 0: need_kinit = False
            except Exception: pass

        if need_kinit:
            logger.info(f"[Kerberos 调试] 正在调用 kinit... Principal: {principal}")
            try:
                proc = subprocess.run(["kinit", "-kt", keytab_abs, principal], capture_output=True, text=True, timeout=15, env=env)
                if proc.returncode != 0:
                    logger.error(f"kinit 失败: {proc.stderr}")
                    return None
                logger.info(f"[Kerberos 调试] 票据获取成功，缓存文件: {cache_path}")
            except subprocess.TimeoutExpired:
                logger.error("kinit 执行超时")
                return None

        os.environ['KRB5CCNAME'] = f"FILE:{cache_path}"
        if krb5_abs: os.environ['KRB5_CONFIG'] = krb5_abs

    return HTTPSPNEGOAuth(opportunistic_auth=True)


# ==================== HDFS 核心校验 ====================
def _iter_webhdfs_urls(hdfs_webhdfs_hosts, hdfs_webhdfs_port):
    if not hdfs_webhdfs_hosts: return []
    hosts = [h.strip() for h in str(hdfs_webhdfs_hosts).split(',') if h.strip()]
    return [f"http://{h}:{hdfs_webhdfs_port}/webhdfs/v1" for h in hosts]


def validate_hdfs_path(cluster_name, path, hdfs_webhdfs_hosts, hdfs_webhdfs_port, keytab_rel_path=None, principal=None, krb5_conf_rel_path=None):
    if not path.startswith('/'): return False, f"HDFS 路径必须以 '/' 开头: {path}", None
    if not hdfs_webhdfs_hosts: return False, "未配置 hdfs_webhdfs_hosts", None
    if not hdfs_webhdfs_port: return False, "未配置 hdfs_webhdfs_port", None

    auth = _build_kerberos_auth(cluster_name, "hdfs", principal, keytab_rel_path, krb5_conf_rel_path)
    bases = _iter_webhdfs_urls(hdfs_webhdfs_hosts, hdfs_webhdfs_port)
    last_err = None
    not_found = False

    for base in bases:
        url = f"{base}{path}?op=GETFILESTATUS"
        try:
            res = requests.get(url, auth=auth, timeout=(5, 15), verify=False)
            if res.status_code == 200: return True, "HDFS 路径存在", path
            elif res.status_code == 404: not_found = True; last_err = f"404: {path}"
            elif res.status_code == 403: return False, f"HDFS 路径访问被拒绝(权限不足): {path}", None
            else: last_err = f"状态码 {res.status_code}: {res.text[:200]}"
        except Exception as e:
            last_err = str(e)

    if not_found: return False, f"HDFS 路径不存在: {path}", None
    return False, f"HDFS 校验失败: {last_err}", None


def test_hdfs_connection(cluster_name, hdfs_webhdfs_hosts, hdfs_webhdfs_port, keytab_rel_path=None, principal=None, krb5_conf_rel_path=None):
    if not hdfs_webhdfs_hosts: return False, "未配置 hdfs_webhdfs_hosts", None
    if not hdfs_webhdfs_port: return False, "未配置 hdfs_webhdfs_port", None

    auth = _build_kerberos_auth(cluster_name, "hdfs", principal, keytab_rel_path, krb5_conf_rel_path)
    bases = _iter_webhdfs_urls(hdfs_webhdfs_hosts, hdfs_webhdfs_port)
    last_err = None

    for base in bases:
        try:
            res = requests.get(f"{base}/?op=LISTSTATUS", auth=auth, timeout=(5, 15), verify=False)
            if res.status_code in (200, 403): return True, f"WebHDFS 连接成功: {base}", None
            last_err = f"状态码 {res.status_code}: {res.text[:200]}"
        except Exception as e:
            last_err = str(e)

    return False, f"WebHDFS 连接失败: {last_err}", None


# ==================== HBase 核心校验 ====================
def test_hbase_connection(cluster_name, hbase_rest_urls, keytab_rel_path=None, principal=None, krb5_conf_rel_path=None):
    if not hbase_rest_urls: return False, "未配置 hbase_rest_urls", None
    if isinstance(hbase_rest_urls, str): hbase_rest_urls = [u.strip() for u in hbase_rest_urls.split(',') if u.strip()]

    auth = _build_kerberos_auth(cluster_name, "hbase", principal, keytab_rel_path, krb5_conf_rel_path)
    last_err = None

    for url in hbase_rest_urls:
        base_url = url.strip().rstrip('/')
        test_url = f"{base_url}/namespaces"
        
        try:
            response = requests.get(test_url, timeout=(5, 15), auth=auth, verify=False)
            if response.status_code == 200:
                return True, f"HBase REST API 连接成功: {base_url}", None
            last_err = f"状态码 {response.status_code}, 内容: {response.text[:200]}"
        except Exception as e:
            last_err = str(e)

    return False, f"HBase REST API 连接失败: {last_err}", None


def validate_hbase_meta(cluster_name, table_name, hbase_rest_urls, cf_name="*",
                        hbase_kerberos_principal=None, hbase_kerberos_keytab=None, hbase_kerberos_krb5_conf=None):
    if not hbase_rest_urls: return False, "未配置 hbase_rest_urls", None
    if isinstance(hbase_rest_urls, str): hbase_rest_urls = [hbase_rest_urls]

    if ":" not in table_name and not table_name.endswith(":*"): 
        table_name = f"{table_name}:*"

    is_namespace = table_name.endswith(":*")
    target_ns = table_name[:-2] if is_namespace else None

    auth = _build_kerberos_auth(cluster_name, "hbase", hbase_kerberos_principal, hbase_kerberos_keytab, hbase_kerberos_krb5_conf)
    
    # --- 核心修复：如果是校验 Namespace，直接调 /namespaces 接口拿真实列表 ---
    if is_namespace:
        for url in hbase_rest_urls:
            base_url = url.strip().rstrip('/')
            test_url = f"{base_url}/namespaces"
            try:
                response = requests.get(test_url, timeout=(5, 15), auth=auth, verify=False)
                if response.status_code == 200:
                    # 兼容返回格式：可能是每行一个字符串，也可能是 JSON
                    try:
                        data = response.json()
                        # 如果是这种格式：{"Namespace": [{"name": "MYTEST"}]} 或者是列表
                        ns_list = []
                        if isinstance(data, dict) and 'Namespace' in data:
                            ns_list = [item.get('name') if isinstance(item, dict) else item for item in data['Namespace']]
                        elif isinstance(data, list):
                            ns_list = [item.get('name') if isinstance(item, dict) else str(item) for item in data]
                        existing_ns = set(ns_list)
                    except ValueError:
                        # 纯文本格式："MYTEST\nSYSTEM\ndefault\nhbase"
                        existing_ns = set(line.strip() for line in response.text.splitlines() if line.strip())
                    
                    existing_ns.update({"default", "hbase"})
                    
                    if target_ns not in existing_ns:
                        return False, f"HBase 命名空间 [{target_ns}] 不存在", None
                    return True, f"HBase 命名空间校验通过: {target_ns}", None
                else:
                    # 如果 /namespaces 接口报 500，退化为从所有表名中解析
                    logger.warning(f"查询 Namespace 接口报错 {response.status_code}，尝试通过根路径表名推导")
                    break
            except Exception as e:
                logger.warning(f"连接 HBase REST API ({url}) 失败: {e}")
                continue
        
        # 兜底逻辑：如果 /namespaces 接口不可用，尝试用根路径查全量 Table 反推
        all_tables = fetch_hbase_tables(cluster_name, hbase_rest_urls, "default", 
                                        hbase_kerberos_principal, hbase_kerberos_keytab, hbase_kerberos_krb5_conf)
        existing_ns = set(t.split(":", 1)[0] for t in all_tables if ":" in t)
        existing_ns.update({"default", "hbase", "SYSTEM"}) # 加入系统默认，防止被拦截
        if target_ns not in existing_ns:
            return False, f"HBase 命名空间 [{target_ns}] 不存在", None
        return True, f"HBase 命名空间校验通过: {target_ns}", None

    # --- 以下为 Table 级别的校验逻辑（保持不变） ---
    cache_key = get_hbase_cache_key(cluster_name, hbase_rest_urls)
    existing_tables = []
    if redis_client:
        cached_tables = redis_client.get(cache_key)
        if cached_tables:
            existing_tables = json.loads(cached_tables)
            logger.info("[Redis] 命中 HBase 表列表缓存")

    for url in hbase_rest_urls:
        base_url = url.rstrip('/')
        
        if not existing_tables:
            try:
                list_url = f"{base_url}/namespaces/default/tables"
                response = requests.get(list_url, timeout=(5, 15), auth=auth, headers={"Accept": "application/json"}, verify=False)
                if response.status_code == 200:
                    try:
                        data = response.json()
                        existing_tables = [t.get('name') for t in data.get('table', [])]
                    except ValueError:
                        existing_tables = [t.strip() for t in response.text.splitlines() if t.strip()]
                    if redis_client and existing_tables: 
                        redis_client.setex(cache_key, TTL, json.dumps(existing_tables))
                else:
                    continue
            except Exception as e:
                logger.warning(f"连接 HBase REST API 失败: {e}")
                continue

        if table_name not in existing_tables: 
            return False, f"HBase 表不存在: {table_name}", None
        
        if cf_name and cf_name != "*":
            schema_url = f"{base_url}/{table_name}/schema"
            schema_res = requests.get(schema_url, timeout=(5, 15), auth=auth, headers={"Accept": "application/json"}, verify=False)
            if schema_res.status_code == 200:
                try:
                    existing_cfs = {c.get('name') for c in schema_res.json().get('ColumnSchema', []) if c.get('name')}
                    if cf_name not in existing_cfs:
                        return False, f"HBase 表 [{table_name}] 中不存在列簇 [{cf_name}]", None
                except ValueError: pass
        return True, f"HBase 资源校验通过: {table_name}", None
    return False, "HBase API 连接异常", None

def validate_hive_meta(db_or_table, hive_config):
    if db_or_table.startswith('/'): return False, "Hive 库表名不能以 '/' 开头", None
    db_type = hive_config.get('db_type', 'mysql')
    dialect = get_dialect(db_type)
    conn = None
    try:
        conn = dialect.get_connection(hive_config)
        if db_type.lower() == 'postgresql':
            import psycopg2.extras
            cursor = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        else: cursor = conn.cursor()
        raw_location = None
        if "." in db_or_table:
            db_name, tb_name = db_or_table.split(".", 1)
            cursor.execute(dialect.get_table_sql(), (db_name, tb_name))
            result = cursor.fetchone()
            if result: raw_location = result[dialect.get_table_location_col()]
        else:
            cursor.execute(dialect.get_db_sql(), (db_or_table,))
            result = cursor.fetchone()
            if result: raw_location = result[dialect.get_db_location_col()]
        cursor.close()
        if raw_location:
            final_location = re.sub(r'^hdfs://[^/]+', '', str(raw_location).strip())
            if not final_location.startswith('/'):
                parts = final_location.split('/', 1)
                final_location = '/' + parts[1] if len(parts) > 1 else '/' + final_location
            return True, f"Hive 资源存在，HDFS 路径: {final_location}", final_location
        return False, f"Hive 库/表不存在: {db_or_table}", None
    except Exception as e:
        return False, f"Hive 元数据查询异常 ({db_type}): {str(e)}", None
    finally:
        if conn: conn.close()


# ==================== 前端查询接口 ====================
def fetch_hive_databases(cluster_name, hive_config):
    cache_key = get_hive_db_cache_key(cluster_name)
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached: return json.loads(cached)
        except Exception: pass

    db_type = hive_config.get('db_type', 'mysql')
    dialect = get_dialect(db_type)
    conn = None
    try:
        conn = dialect.get_connection(hive_config)
        cursor = conn.cursor()
        sql = "SELECT NAME FROM DBS" if db_type == 'mysql' else 'SELECT "NAME" FROM "DBS"'
        cursor.execute(sql)
        dbs = [row['NAME'] if isinstance(row, dict) else row[0] for row in cursor.fetchall()]
        cursor.close()
    except Exception as e:
        raise Exception(f"数据库连接或查询失败: {str(e)}")
    finally:
        if conn: conn.close()

    if redis_client:
        try: redis_client.setex(cache_key, TTL, json.dumps(dbs))
        except Exception: pass
    return dbs


def fetch_hive_tables(cluster_name, hive_config, db_name):
    cache_key = get_hive_table_cache_key(cluster_name, db_name)
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached: return json.loads(cached)
        except Exception: pass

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
            if isinstance(row, dict): tables.append(list(row.values())[0])
            else: tables.append(row[0])
        cursor.close()
    except Exception:
        tables = []
    finally: conn.close()

    if redis_client: redis_client.setex(cache_key, TTL, json.dumps(tables))
    return tables


def fetch_hbase_namespaces(cluster_name, hbase_rest_urls, hbase_kerberos_principal=None, hbase_kerberos_keytab=None, hbase_kerberos_krb5_conf=None):
    if not hbase_rest_urls: return ["default"]
    if isinstance(hbase_rest_urls, str): hbase_rest_urls = [hbase_rest_urls]

    SYSTEM_NAMESPACES = {"hbase"}
    cache_key = get_hbase_namespace_cache_key(cluster_name)
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached is not None: return json.loads(cached)
        except Exception: pass

    auth = _build_kerberos_auth(cluster_name, "hbase", hbase_kerberos_principal, hbase_kerberos_keytab, hbase_kerberos_krb5_conf)

    for url in hbase_rest_urls:
        try:
            base_url = url.strip().rstrip('/')
            test_url = f"{base_url}/"
            headers = {"Accept": "application/json"}
            
            # 使用 requests 内置 auth
            response = requests.get(test_url, timeout=(5, 15), auth=auth, headers=headers, verify=False)
            if response.status_code == 200:
                try:
                    data = response.json()
                    tables = [item.get('name') for item in data.get('table', []) if item.get('name')]
                except ValueError:
                    tables = []

                ns_list = set()
                for t in tables:
                    if ":" in t:
                        ns_list.add(t.split(":", 1)[0])
                    else:
                        ns_list.add("default")
                
                ns_list.update({"default"})
                
                filtered = sorted([n for n in ns_list if n and n not in SYSTEM_NAMESPACES])
                business = sorted([n for n in filtered if n != "default"])
                result = business + (["default"] if "default" in filtered else [])
                
                if redis_client:
                    try: redis_client.setex(cache_key, TTL, json.dumps(result))
                    except Exception: pass
                return result
        except Exception as e:
            logger.warning(f"获取 HBase 表列表失败: {e}")
            continue

    return ["default"]


def fetch_hbase_tables(cluster_name, hbase_rest_urls, namespace="default", hbase_kerberos_principal=None, hbase_kerberos_keytab=None, hbase_kerberos_krb5_conf=None):
    if not hbase_rest_urls: return []
    if isinstance(hbase_rest_urls, str): hbase_rest_urls = [hbase_rest_urls]

    cache_key = get_hbase_table_cache_key(cluster_name, namespace)
    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached is not None: return json.loads(cached)
        except Exception: pass

    auth = _build_kerberos_auth(cluster_name, "hbase", hbase_kerberos_principal, hbase_kerberos_keytab, hbase_kerberos_krb5_conf)

    for url in hbase_rest_urls:
        try:
            base_url = url.strip().rstrip('/')
            list_url = f"{base_url}/namespaces/{namespace}/tables"
            response = requests.get(list_url, timeout=(5, 15), auth=auth, headers={"Accept": "application/json"}, verify=False)
            if response.status_code == 200:
                try:
                    data = response.json()
                    tables = []
                    if isinstance(data, dict) and 'table' in data:
                        tables = [item.get('name') for item in data['table'] if item.get('name')]
                    elif isinstance(data, list):
                        tables = [item.get('name') if isinstance(item, dict) else str(item) for item in data]
                    tables = sorted(list(set(tables)))
                    if redis_client:
                        try: redis_client.setex(cache_key, TTL, json.dumps(tables))
                        except Exception: pass
                    return tables
                except ValueError: pass
        except Exception:
            continue

    return []