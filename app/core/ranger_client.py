import requests
import logging
import urllib3
from requests.auth import HTTPBasicAuth

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)


class RangerClient:
    def __init__(self, base_urls, username, password, verify_ssl=False):
        # 接收列表形式的 URL，支持高可用
        if isinstance(base_urls, str):
            base_urls = [base_urls]
        self.base_urls = [url.strip().rstrip('/') for url in base_urls if url.strip()]
        self.verify_ssl = verify_ssl
        self.auth = HTTPBasicAuth(username, password)

    def _request(self, method, endpoint, **kwargs):
        """高可用核心请求封装：遇到故障自动切换 URL"""
        if 'verify' not in kwargs:
            kwargs['verify'] = self.verify_ssl
        if 'timeout' not in kwargs:
            # 设置 (连接超时 5秒, 读取超时 15秒) 防止单节点卡死
            kwargs['timeout'] = (5, 15)

        last_exception = None
        for base_url in self.base_urls:
            url = f"{base_url}{endpoint}"
            try:
                response = requests.request(method, url, auth=self.auth, **kwargs)
                # 如果遇到 502/503/504 等网关错误，尝试下一个 URL
                if response.status_code in [502, 503, 504]:
                    logger.warning(f"Ranger API 网关异常 ({response.status_code})，尝试切换节点: {base_url}")
                    last_exception = Exception(f"Gateway Error {response.status_code}")
                    continue
                return response
            except requests.exceptions.RequestException as e:
                logger.warning(f"Ranger API 连接异常，尝试切换节点: {base_url} - {str(e)}")
                last_exception = e
                continue
        
        # 如果所有的 URL 都失败了
        if last_exception:
            raise last_exception
        raise Exception("无可用 Ranger URL")

    def check_user_exists(self, user_name):
        try:
            res = self._request("GET", f"/service/xusers/users/userName/{user_name}")
            return res.status_code == 200
        except Exception:
            return False

    def check_group_exists(self, group_name):
        try:
            res = self._request("GET", f"/service/xusers/groups/groupName/{group_name}")
            return res.status_code == 200
        except Exception:
            return False

    def get_policy_by_name(self, service_name, policy_name):
        try:
            res = self._request("GET", f"/service/public/v2/api/service/{service_name}/policy", params={"policyName": policy_name})
            if res.status_code == 200:
                data = res.json()
                if isinstance(data, dict) and 'policies' in data:
                    policies_list = data.get('policies')
                    if isinstance(policies_list, list) and len(policies_list) > 0:
                        return policies_list[0]
                    return None
                if isinstance(data, list):
                    if len(data) > 0:
                        return data[0]
                    return None
                if isinstance(data, dict) and ('policyItems' in data or 'name' in data):
                    return data
            return None
        except Exception as e:
            logger.error(f"查询 Policy {policy_name} 异常: {str(e)}")
            return None

    def create_policy(self, policy_json):
        try:
            res = self._request("POST", "/service/public/v2/api/policy", json=policy_json)
            if res.status_code in [200, 201]:
                logger.info(f"成功创建 Policy: {policy_json.get('name')}")
                return res.json()
            logger.error(f"创建失败: {res.status_code} - {res.text}")
            return None
        except Exception as e:
            logger.error(f"创建 Policy 异常: {str(e)}")
            return None

    def update_policy(self, policy_id, policy_json):
        try:
            res = self._request("PUT", f"/service/public/v2/api/policy/{policy_id}", json=policy_json)
            if res.status_code in [200, 201]:
                logger.info(f"成功更新 Policy: {policy_json.get('name')}")
                return True
            logger.error(f"更新失败: {res.status_code} - {res.text}")
            return False
        except Exception as e:
            logger.error(f"更新 Policy 异常: {str(e)}")
            return False

    def delete_policy(self, policy_id):
        try:
            res = self._request("DELETE", f"/service/public/v2/api/policy/{policy_id}")
            if res.status_code in [200, 204]:
                logger.info(f"成功删除 Policy ID: {policy_id}")
                return True
            logger.error(f"删除失败: {res.status_code} - {res.text}")
            return False
        except Exception as e:
            logger.error(f"删除 Policy ID {policy_id} 异常: {str(e)}")
            return False

    def get_all_users(self):
        try:
            headers = {"Accept": "application/json"}
            res = self._request("GET", "/service/xusers/users", params={"pageSize": 10000}, headers=headers)
            if res.status_code == 200:
                try:
                    data = res.json()
                    users = data.get('vXUsers', [])
                    return [u.get('name') for u in users if u.get('name')]
                except ValueError:
                    logger.error(f"用户接口返回非 JSON 格式: {res.text[:100]}")
                    return []
            else:
                logger.error(f"用户接口请求失败。状态码: {res.status_code}, 内容: {res.text}")
                return []
        except Exception as e:
            logger.error(f"获取 Ranger 用户列表异常: {str(e)}")
            return []

    def get_all_groups(self):
        try:
            headers = {"Accept": "application/json"}
            res = self._request("GET", "/service/xusers/groups", params={"pageSize": 10000}, headers=headers)
            if res.status_code == 200:
                try:
                    data = res.json()
                    groups = data.get('vXGroups', [])
                    return [g.get('name') for g in groups if g.get('name')]
                except ValueError:
                    logger.error(f"用户组接口返回非 JSON 格式: {res.text[:100]}")
                    return []
            else:
                logger.error(f"用户组接口请求失败。状态码: {res.status_code}, 内容: {res.text}")
                return []
        except Exception as e:
            logger.error(f"获取 Ranger 用户组列表异常: {str(e)}")
            return []