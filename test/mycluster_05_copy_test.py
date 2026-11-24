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

    print("\n--- [2] 测试拷贝功能 ---")
    print("\n--- [2.1] 测试 HBase 拷贝功能 ---")
    copy_hbase_payload = {
        "cluster_name": "mycluster",
        "source_policy_name": "hb_mytest-us_population",
        "target_db_or_urls": "MYTEST:CN_POPULATION",
        "target_hbase_cf": "*"
    }
    res_hbase_copy = requests.post(f"{BASE_URL}/api/v1/policy/copy", headers=headers, json=copy_hbase_payload)
    try:
        print(json.dumps(res_hbase_copy.json(), indent=2, ensure_ascii=False))
    except:
        print(res_hbase_copy.text)

    print("\n--- [2.2] 测试 Hive 拷贝功能 ---")
    copy_hive_payload = {
        "cluster_name": "mycluster",
        "source_policy_name": "hi_test2",
        "target_db_or_urls": "test1",
        "target_hbase_cf": "*"
    }
    res_hive_copy = requests.post(f"{BASE_URL}/api/v1/policy/copy", headers=headers, json=copy_hive_payload)
    try:
        print(json.dumps(res_hive_copy.json(), indent=2, ensure_ascii=False))
    except:
        print(res_hive_copy.text)

if __name__ == "__main__":
    test_api()