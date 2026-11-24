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

    # ================= 2. 执行添加权限测试 =================
    print("\n--- [2] 执行添加权限测试 ---")
    print("\n--- [2.1] 执行 Hive 添加权限测试 ---")
    auth_hive_payload = {
        "cluster_name": "mycluster",
        "policy_type": "hive",
        "action": "add",
        "db_or_url": "test1,test2",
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

    res_auth_hive = requests.post(f"{BASE_URL}/api/v1/policy/execute", headers=headers, json=auth_hive_payload)
    print(f"\n响应状态码: {res_auth_hive.status_code}")
    
    try:
        result = res_auth_hive.json()
        print("授权结果:\n", json.dumps(result, indent=2, ensure_ascii=False))
    except Exception:
        print("原始返回文本:\n", res_auth_hive.text)


    print("\n--- [2.2] 执行 Hbase 添加权限测试 ---")
    auth_hbase_payload = {
        "cluster_name": "mycluster",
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

    res_auth_hbase = requests.post(f"{BASE_URL}/api/v1/policy/execute", headers=headers, json=auth_hbase_payload)
    print(f"\n响应状态码: {res_auth_hbase.status_code}")
    
    try:
        result = res_auth_hbase.json()
        print("授权结果:\n", json.dumps(result, indent=2, ensure_ascii=False))
    except Exception:
        print("原始返回文本:\n", res_auth_hbase.text)
if __name__ == "__main__":
    test_api()