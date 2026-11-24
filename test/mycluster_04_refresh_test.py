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

    print("\n--- [2] 测试刷新功能 ---")
    refresh_payload = {
        "cluster_name": "mycluster",
        "policy_type": "hive",
        "policy_names": ["hi_test1", "hi_test2"]
    }
    res_refresh = requests.post(f"{BASE_URL}/api/v1/policy/refresh", headers=headers, json=refresh_payload)
    try:
        print(json.dumps(res_refresh.json(), indent=2, ensure_ascii=False))
    except:
        print(res_refresh.text)

if __name__ == "__main__":
    test_api()