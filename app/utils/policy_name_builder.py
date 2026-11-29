import random
import re
import logging

logger = logging.getLogger(__name__)


def build_policy_name(policy_type, db_or_url, suffix="", hbase_cf="*"):
    """
    生成 Policy 名称
    """
    if policy_type == 'hive':
        # 保持原有逻辑（如您原有实现不同，请保留原有分支）
        prefix = 'hi_'
        base = db_or_url.replace('.', '_').replace('*', 'all')
        return f"{prefix}{base}"

    elif policy_type == 'hbase':
        prefix = 'hb_'
        base = db_or_url.replace(':', '_').replace('*', 'all')
        return f"{prefix}{base}"

    elif policy_type == 'hdfs':
        return _build_hdfs_policy_name(db_or_url)

    return f"unknown_{policy_type}"


def _build_hdfs_policy_name(path):
    """
    HDFS 命名规则:
    'hd_' + 最后3级目录 ( '/' 替换为 '_' ) + '_' + '4位随机数'
    如果只是 '/', 取名为 'root_dir'
    """
    clean_path = (path or "").strip().rstrip('/')
    if not clean_path:
        base_name = "root_dir"
    else:
        parts = [p for p in clean_path.split('/') if p]
        last_3 = parts[-3:] if len(parts) > 3 else parts
        base_name = "_".join(last_3)
        # 去掉非法字符（保守做法）
        base_name = re.sub(r'[^A-Za-z0-9_\-]', '_', base_name)

    rand_suffix = str(random.randint(1000, 9999))
    return f"hd_{base_name}_{rand_suffix}"


def resolve_hdfs_name_conflict(client, hdfs_service_name, path, expected_policy_name):
    """
    判断命名冲突逻辑：如果 Ranger 中存在同名 Policy，比对路径是否一致。
    - 一致：异常退出（该路径已授权）
    - 不一致：重新生成4位随机数，最多重试 10 次
    """
    max_retries = 10
    current_name = expected_policy_name

    for _ in range(max_retries):
        existing = client.get_policy_by_name(hdfs_service_name, current_name)
        if not existing:
            return current_name

        # 提取 Ranger 中该 Policy 的路径
        res_path = None
        try:
            res_path = (existing.get('resources', {}).get('path', {}).get('values') or [None])[0]
        except Exception:
            res_path = None

        # 路径一致 → 拒绝重复授权
        if res_path == path:
            raise ValueError(f"策略名称 [{current_name}] 与该 HDFS 路径 [{path}] 已存在绑定，不能重复创建。")

        # 路径不一致 → 重新生成随机数重试
        current_name = _build_hdfs_policy_name(path)

    raise ValueError(f"系统繁忙，无法为路径 [{path}] 分配唯一 Policy 名称，请稍后重试。")