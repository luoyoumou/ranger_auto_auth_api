import requests
import json

BASE_URL = "http://127.0.0.1:8000"

def test_delete():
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

    print("\n--- [2] 测试按对象名删除 ---")
    del_by_obj_payload = {
        "cluster_name": "mycluster",
        "policy_type": "hbase",
        "db_or_url": "MYTEST:US_POPULATION",
        "hbase_cf": "*"
    }
    res_del_obj = requests.post(f"{BASE_URL}/api/v1/policy/delete", headers=headers, json=del_by_obj_payload)
    print(f"响应状态码: {res_del_obj.status_code}")
    try:
        print("返回结果:\n", json.dumps(res_del_obj.json(), indent=2, ensure_ascii=False))
    except:
        print("原始文本返回:\n", res_del_obj.text)

    print("\n--- [3] 测试按 Policy 名称批量删除 ---")
    del_by_name_payload = {
        "cluster_name": "mycluster",
        "policy_type": "hive",
        "policy_names": ["hi_test1"]
    }
    res_del_name = requests.post(f"{BASE_URL}/api/v1/policy/delete", headers=headers, json=del_by_name_payload)
    print(f"响应状态码: {res_del_name.status_code}")
    try:
        print("返回结果:\n", json.dumps(res_del_name.json(), indent=2, ensure_ascii=False))
    except:
        print("原始文本返回:\n", res_del_name.text)

if __name__ == "__main__":
    test_delete()