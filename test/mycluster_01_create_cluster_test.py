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

    # ================= 2. 创建集群 (已经建过可注释) =================
    print("\n--- [2] 尝试创建集群 (可选) ---")
    # cluster_payload = {
    #     "cluster_name": "mycluster",
    #     "ranger_base_url": "http://ranger.wanfeng169.com:6081",
    #     "ranger_username": "admin",
    #     "ranger_password": "Lymranger456",
    #     "ranger_version": "2.7.0",
    #     "hive_service_name": "mycluster_hive",
    #     "hdfs_service_name": "mycluster_hdfs",
    #     "delta_service_name": "mycluster_hive",
    #     "hbase_service_name": "mycluster_hbase",
    #     "hdfs_default_fs": "hdfs://mycluster",
    #     "hive_db_type": "postgresql",
    #     "hive_db_host": "192.168.1.120",
    #     "hive_db_port": 5432,
    #     "hive_db_name": "hivemeta",
    #     "hive_db_user": "hivems",
    #     "hive_db_password": "hivems#123456",
    #     "hbase_rest_urls": "http://master01.wanfeng169.com:8090,http://master02.wanfeng169.com:8090"
    # }

    cluster_payload = {
        "cluster_name": "mycluster",
        "ranger_base_url": "http://hdp-client01.wanfeng169.com:6080",
        "ranger_username": "admin",
        "ranger_password": "bee#56915",
        "hive_service_name": "mycluster_hive",
        "hdfs_service_name": "mycluster_hadoop",
        "delta_service_name": "mycluster_hive",
        "hbase_service_name": "mycluster_hbase",
        "hdfs_default_fs": "hdfs://mycluster",
        "hive_db_type": "mysql",
        "hive_db_host": "192.168.1.136",
        "hive_db_port": 3306,
        "hive_db_name": "hive",
        "hive_db_user": "hive",
        "hive_db_password": "Wfhive_4321",
        "hbase_rest_urls": "http://hdp-master01.wanfeng169.com:8090,http://hdp-master02.wanfeng169.com:8090"
    }

    
    res_cluster = requests.post(f"{BASE_URL}/api/v1/clusters/", headers=headers, json=cluster_payload)
    print(f"创建集群返回: {res_cluster.status_code} - {res_cluster.text}")


    # ================= 3. 执行授权下发 =================
    print("\n--- [3] 尝试发送授权请求 ---")
    
    auth_payload = {
        "cluster_name": "mycluster",
        "policy_type": "hive",
        "action": "add",
        "db_or_url": "test1[t,t1],test2",
        "hbase_cf": "*",
        "allow_user": "bigdata,luoyoumou,huangsong",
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