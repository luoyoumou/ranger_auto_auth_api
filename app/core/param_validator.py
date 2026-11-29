import logging
import re

logger = logging.getLogger(__name__)

PERMISSION_MAP = {'r': {'read', 'select'}, 'w': {'write', 'update'}, 'rw': {'read', 'select', 'write', 'update'}}
HBASE_PERMISSION_MAP = {'r': {'read'}, 'w': {'write'}, 'rw': {'read', 'write'}}


def clean_permissions(perm_str, policy_type="hive"):
    """
    清洗并展开权限。仅支持 Ranger 1.2.0。
    """
    if not perm_str or not str(perm_str).strip():
        return set()

    if policy_type == 'hbase':
        all_perms = {'read', 'write', 'create', 'admin'}
    elif policy_type == 'hdfs':
        all_perms = {'read', 'write', 'execute'}
    else:
        all_perms = {
            'select', 'update', 'create', 'drop', 'alter', 'index', 'lock', 'all', 
            'read', 'write', 'repladmin', 'serviceadmin', 'tempudfadmin', 'refresh'
        }

    current_map = dict(PERMISSION_MAP)
    if policy_type == 'hbase':
        current_map.update(HBASE_PERMISSION_MAP)
    elif policy_type == 'hdfs':
        current_map = {'r': {'read'}, 'w': {'write'}, 'rw': {'read', 'write'}, 'a': {'read', 'write', 'execute'}}
    else:
        current_map['a'] = all_perms

    raw_items = {p.strip().lower() for p in re.split(r'[;,]', str(perm_str)) if p.strip()}
    final_perms = set()

    for item in raw_items:
        # 兼容前端传入带空格的展示名
        item = item.replace(' ', '')
        if item in current_map:
            mapped = current_map[item]
            if policy_type in ('hbase', 'hdfs'):
                mapped = {p for p in mapped if p in all_perms}
            final_perms.update(mapped)
        else:
            if item in all_perms:
                final_perms.add(item)
            elif item in ['select/deselect all', 'select/deselect all']:
                pass

    return final_perms


def validate_and_parse_args(args):
    policy_type = args.policy_type.lower()
    if policy_type not in ['hive', 'hdfs', 'hbase']:
        raise ValueError("policy_type 错误，仅支持 hive, hdfs, hbase")
    action = getattr(args, 'action', 'add').lower()
    if action not in ['add', 'remove']:
        raise ValueError("action 错误")

    raw_str = args.db_or_url.strip()
    if not raw_str:
        raise ValueError("db_or_url 不能为空")

    db_or_url_list = []

    groups = [g.strip() for g in re.split(r';', raw_str) if g.strip()]

    for group in groups:
        parts = [p.strip() for p in re.split(r',(?![^\[]*\])', group) if p.strip()]

        for part in parts:
            match = re.match(r'^(.*?)\[(.*?)\]$', part)
            if match:
                father = match.group(1).strip()
                children = [c.strip() for c in match.group(2).split(',') if c.strip()]
                if not children:
                    raise ValueError(f"方括号内不能为空对象: {part}")

                for sub in children:
                    if policy_type == 'hdfs':
                        if father:
                            db_or_url_list.append(f"{father.rstrip('/')}/{sub}")
                        else:
                            db_or_url_list.append(sub)
                    elif policy_type == 'hbase':
                        if father:
                            db_or_url_list.append(f"{father.rstrip(':')}:{sub}")
                        else:
                            db_or_url_list.append(sub)
                    else:  # hive
                        if father:
                            db_or_url_list.append(f"{father.rstrip('.')}.{sub}")
                        else:
                            db_or_url_list.append(sub)
            else:
                db_or_url_list.append(part)

    db_or_url_list = list(dict.fromkeys(db_or_url_list))

    if policy_type == 'hbase':
        hbase_cf = getattr(args, 'hbase_cf', '*')
        if hbase_cf != "*" and len(db_or_url_list) > 1:
            raise ValueError("指定了具体的 hbase_cf 时，--db_or_url 只能解析出唯一的一个表名。")

    return policy_type, action, db_or_url_list