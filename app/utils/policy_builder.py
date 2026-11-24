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

def build_policy_jsons(policy_type, policy_name, hive_db_or_table, hive_location,
                       delta_path, ranger_config, merged_data,
                       hbase_cf="*", resource_column="*"):
    policies_to_create = []

    hive_policy_items = _build_json_items(merged_data['allow']['users'], merged_data['allow']['groups'], is_hdfs=False)
    hive_exclude_items = _build_json_items(merged_data['exclude']['users'], merged_data['exclude']['groups'], is_hdfs=False)
    hive_deny_items = _build_json_items(merged_data['deny']['users'], merged_data['deny']['groups'], is_hdfs=False)
    hive_exclude_deny_items = _build_json_items(merged_data['exclude_deny']['users'], merged_data['exclude_deny']['groups'], is_hdfs=False)

    common_json = {
        "policyItems": hive_policy_items,
        "denyPolicyItems": hive_deny_items,
        "excludePolicyItems": hive_exclude_items,
        "excludeDenyPolicyItems": hive_exclude_deny_items,
        "isEnabled": True, 
        "isAuditEnabled": True
    }

    if policy_type == 'delta':
        resources = {"url": {"values": [delta_path]}}
        service = ranger_config.get('delta_service_name', ranger_config['hive_service_name'])
        json_data = {"name": policy_name, "service": service, "resources": resources}
        json_data.update(common_json)
        policies_to_create.append({"service": service, "json": json_data})

    elif policy_type == 'hbase':
        hbase_resources = {
            "table": {"values": [hive_db_or_table]},
            "column-family": {"values": [hbase_cf]},
            "column": {"values": [resource_column or "*"]}
        }
        hbase_service = ranger_config['hbase_service_name']
        json_data = {"name": policy_name, "service": hbase_service, "resources": hbase_resources}
        json_data.update(common_json)
        policies_to_create.append({"service": hbase_service, "json": json_data})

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
        hive_service = ranger_config['hive_service_name']
        json_data = {"name": policy_name, "service": hive_service, "resources": hive_resources}
        json_data.update(common_json)
        policies_to_create.append({"service": hive_service, "json": json_data})

        hdfs_service = ranger_config['hdfs_service_name']
        if hive_location:
            hdfs_resources = {"path": {"values": [hive_location], "isRecursive": True, "isExcludes": False}}
            hdfs_policy_items = _build_json_items(merged_data['allow']['users'], merged_data['allow']['groups'], is_hdfs=True)
            hdfs_exclude_items = _build_json_items(merged_data['exclude']['users'], merged_data['exclude']['groups'], is_hdfs=True)
            hdfs_deny_items = _build_json_items(merged_data['deny']['users'], merged_data['deny']['groups'], is_hdfs=True)
            hdfs_exclude_deny_items = _build_json_items(merged_data['exclude_deny']['users'], merged_data['exclude_deny']['groups'], is_hdfs=True)
                
            hdfs_json = {
                "name": policy_name, "service": hdfs_service, "resources": hdfs_resources,
                "policyItems": hdfs_policy_items,
                "denyPolicyItems": hdfs_deny_items,
                "excludePolicyItems": hdfs_exclude_items,
                "excludeDenyPolicyItems": hdfs_exclude_deny_items,
                "isEnabled": True, "isAuditEnabled": True
            }
            policies_to_create.append({"service": hdfs_service, "json": hdfs_json})
        else:
            logger.warning(f"策略 [{policy_name}] 未获取到 HDFS 路径，跳过 HDFS 策略下发。")

    return policies_to_create