import requests
import json

BASE_URL = "http://127.0.0.1:8000"

def test_api():
    # ================= 1. 登录拿 Token =================
    print("--- [1] 尝试登录 ---")
    login_data = {"username": "admin", "password": "admin123"}
    res = requests.post(f"{BASE_URL}/api/v1/auth/login", data=login_data)
    
    if res.status_code != 200:
        print(f"❌ 登录失败！状态码: {res.status_code}, 返回: {res.text}")
        return
        
    token = res.json().get("access_token")
    print(f"✅ 登录成功，获取到 Token: {token[:20]}...")
    
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    # # ================= 2. 创建集群 (已经建过可注释) =================
    # print("\n--- [2] 尝试创建集群 (可选) ---")
    # cluster_payload = {
    #     "cluster_name": "gl_cluster",
    #     "ranger_base_url": "http://10.172.144.77:6080",
    #     "ranger_username": "admin",
    #     "ranger_password": "ranger123456",
    #     "ranger_version": "1.2.0",
    #     "hive_service_name": "perspcluster1_hive",
    #     "hdfs_service_name": "perspcluster1_hadoop",
    #     "delta_service_name": "perspcluster1_hive",
    #     "hbase_service_name": "perspcluster1_hbase",
    #     "hdfs_default_fs": "hdfs://ha",
    #     "hive_db_type": "mysql",
    #     "hive_db_host": "10.172.144.79",
    #     "hive_db_port": 3306,
    #     "hive_db_name": "hive_1",
    #     "hive_db_user": "ranger_ro",
    #     "hive_db_password": "ranger_ro@Foxconn26!",
    #     "hbase_rest_urls": "http://10.172.144.77:8080,http://10.172.144.75:8080"
    # }
    
    # res_cluster = requests.post(f"{BASE_URL}/api/v1/clusters/", headers=headers, json=cluster_payload)
    # print(f"创建集群返回: {res_cluster.status_code} - {res_cluster.text}")


    # ================= 3. 执行授权下发 =================
    print("\n--- [3] 尝试发送授权请求 ---")
    
    auth_payload = {
        "cluster_name": "gl_cluster",
        "policy_type": "hbase",
        "action": "add",
        "db_or_url": "MYTEST:[US_POPULATION,CN_POPULATION]",
        "hbase_cf": "*",
        "allow_user": "luoyoumou,huangsong",
        "allow_group": "g_bigdata",
        "allow_permissions": "rw",
        "exclude_allow_user": "",
        "exclude_allow_group": "",
        "exclude_allow_permissions": "",
        "deny_all_other_access": "0",
        "deny_user": "",
        "deny_group": "g_rec",
        "deny_permissions": "rw",
        "exclude_deny_user": "",
        "exclude_deny_group": "",
        "exclude_deny_permissions": ""
    }

    res_auth = requests.post(f"{BASE_URL}/api/v1/policy/execute", headers=headers, json=auth_payload)
    
    print(f"\n响应状态码: {res_auth.status_code}")
    
    try:
        result = res_auth.json()
        print("授权结果:\n", json.dumps(result, indent=2, ensure_ascii=False))
    except Exception:
        print("原始返回文本:\n", res_auth.text)

if __name__ == "__main__":
    test_api()