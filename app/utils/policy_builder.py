import logging
logger = logging.getLogger(__name__)

def _map_permissions_for_hdfs(perms):
    hdfs_perms = set()
    for p in perms:
        p_lower = str(p).lower()
        if p_lower in ['select', 'read', '_read']: 
            hdfs_perms.update(['read', 'execute'])
        elif p_lower in ['update', 'write', 'create', 'drop', 'alter', 'index', 'lock', '_write', '_create', '_update']: 
            hdfs_perms.update(['write', 'execute'])
        elif p_lower == 'execute': 
            hdfs_perms.add('execute')
        elif p_lower == 'all': 
            hdfs_perms.update(['read', 'write', 'execute'])
    return hdfs_perms

def _build_json_items(users_map, groups_map, is_hdfs=False):
    grouped = {}
    def _add_to_group(name, perms, is_user):
        if not perms: return
        if is_hdfs:
            perms = _map_permissions_for_hdfs(perms)
            if not perms: return
        
        p_set = perms if isinstance(perms, set) else set(perms)
        perm_key = frozenset(p_set)
        if perm_key not in grouped: grouped[perm_key] = {'users': set(), 'groups': set()}
        if is_user: grouped[perm_key]['users'].add(name)
        else: grouped[perm_key]['groups'].add(name)

    if isinstance(users_map, dict):
        for u, perms in users_map.items(): _add_to_group(u, perms, True)
    elif isinstance(users_map, set):
        for u in users_map: _add_to_group(u, {'read', 'write', 'create', 'admin', 'execute'}, True)

    if isinstance(groups_map, dict):
        for g, perms in groups_map.items(): _add_to_group(g, perms, False)
    elif isinstance(groups_map, set):
        for g in groups_map: _add_to_group(g, {'read', 'write', 'create', 'admin', 'execute'}, False)
        
    items = []
    for perm_key, data in grouped.items():
        if not data['users'] and not data['groups']: continue
        items.append({
            "users": list(data['users']),
            "groups": list(data['groups']),
            "accesses": [{"type": p, "isAllowed": True} for p in perm_key],
            "delegatedAdmin": False
        })
    return items


def build_policy_jsons(policy_type, policy_name, hive_db_or_table=None, hive_location=None,
                       delta_path=None, hdfs_path=None, ranger_config=None, merged_data=None,
                       hbase_cf="*", resource_column="*"):
    policies_to_create = []
    
    if not merged_data:
        merged_data = {
            'allow': {'users': {}, 'groups': {}},
            'exclude': {'users': {}, 'groups': {}},
            'deny': {'users': {}, 'groups': {}},
            'exclude_deny': {'users': {}, 'groups': {}},
            'deny_all': False
        }
    if not ranger_config:
        ranger_config = {}

    # 1. 通用权限条目
    common_hive_items = _build_json_items(merged_data['allow']['users'], merged_data['allow']['groups'], is_hdfs=False)
    common_hive_exclude = _build_json_items(merged_data['exclude']['users'], merged_data['exclude']['groups'], is_hdfs=False)
    common_hive_deny = _build_json_items(merged_data['deny']['users'], merged_data['deny']['groups'], is_hdfs=False)
    common_hive_exclude_deny = _build_json_items(merged_data['exclude_deny']['users'], merged_data['exclude_deny']['groups'], is_hdfs=False)

    common_json = {
        "policyItems": common_hive_items,
        "denyPolicyItems": common_hive_deny,
        "excludePolicyItems": common_hive_exclude,
        "excludeDenyPolicyItems": common_hive_exclude_deny,
        "isEnabled": True, 
        "isAuditEnabled": True
    }

    # ================= 处理 HDFS 类型 =================
    if policy_type == 'hdfs':
        hdfs_service = ranger_config.get('hdfs_service_name')
        if not hdfs_service:
            raise Exception("未配置 hdfs_service_name")
            
        hdfs_json = {
            "name": policy_name,
            "service": hdfs_service,
            "resources": {
                "path": {
                    "values": [hdfs_path or hive_db_or_table], # 兼容传入
                    "isRecursive": True,
                    "isExcludes": False
                }
            },
            "policyItems": _build_json_items(merged_data['allow']['users'], merged_data['allow']['groups'], is_hdfs=True),
            "denyPolicyItems": _build_json_items(merged_data['deny']['users'], merged_data['deny']['groups'], is_hdfs=True),
            "allowExceptions": _build_json_items(merged_data['exclude']['users'], merged_data['exclude']['groups'], is_hdfs=True),
            "denyExceptions": _build_json_items(merged_data['exclude_deny']['users'], merged_data['exclude_deny']['groups'], is_hdfs=True),
            "isEnabled": True,
            "isAuditEnabled": True,
            "denyAllOtherAccess": merged_data.get('deny_all', False)
        }
        policies_to_create.append({"service": hdfs_service, "json": hdfs_json})

    # ================= 处理 HBase 类型 =================
    elif policy_type == 'hbase':
        hbase_service = ranger_config.get('hbase_service_name')
        if not hbase_service:
            raise Exception("未配置 hbase_service_name")
            
        hbase_resources = {
            "table": {"values": [hive_db_or_table]},
            "column-family": {"values": [hbase_cf or "*"]},
            "column": {"values": [resource_column or "*"]}
        }
        json_data = {"name": policy_name, "service": hbase_service, "resources": hbase_resources}
        json_data.update(common_json)
        json_data["denyAllOtherAccess"] = merged_data.get('deny_all', False)
        policies_to_create.append({"service": hbase_service, "json": json_data})

    # ================= 处理 Hive 类型 =================
    elif policy_type == 'hive':
        db_name, tb_name = ("*", "*")
        if "." in hive_db_or_table:
            db_name, tb_name = hive_db_or_table.split(".", 1)
        else:
            db_name = hive_db_or_table

        hive_resources = {
            "database": {"values": [db_name]},
            "table": {"values": [tb_name]},
            "column": {"values": [resource_column or "*"]}
        }
        hive_service = ranger_config.get('hive_service_name')
        json_data = {"name": policy_name, "service": hive_service, "resources": hive_resources}
        json_data.update(common_json)
        json_data["denyAllOtherAccess"] = merged_data.get('deny_all', False)
        policies_to_create.append({"service": hive_service, "json": json_data})

        # Hive 联动 HDFS 策略
        hdfs_service = ranger_config.get('hdfs_service_name')
        if hive_location:
            hdfs_resources = {"path": {"values": [hive_location], "isRecursive": True, "isExcludes": False}}
            hdfs_json = {
                "name": policy_name, "service": hdfs_service, "resources": hdfs_resources,
                "policyItems": _build_json_items(merged_data['allow']['users'], merged_data['allow']['groups'], is_hdfs=True),
                "denyPolicyItems": _build_json_items(merged_data['deny']['users'], merged_data['deny']['groups'], is_hdfs=True),
                "allowExceptions": _build_json_items(merged_data['exclude']['users'], merged_data['exclude']['groups'], is_hdfs=True),
                "denyExceptions": _build_json_items(merged_data['exclude_deny']['users'], merged_data['exclude_deny']['groups'], is_hdfs=True),
                "isEnabled": True, 
                "isAuditEnabled": True,
                "denyAllOtherAccess": merged_data.get('deny_all', False)
            }
            policies_to_create.append({"service": hdfs_service, "json": hdfs_json})
        else:
            logger.warning(f"策略 [{policy_name}] 未获取到 HDFS 路径，跳过 HDFS 策略下发。")

    return policies_to_create