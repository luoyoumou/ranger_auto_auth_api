import logging
import copy

logger = logging.getLogger(__name__)

def _is_dict_map_equal(map1, map2):
    """严格比对两个字典是否完全一致"""
    if map1.keys() != map2.keys(): return False
    for k in map1:
        if map1[k] != map2[k]: return False
    return True

def merge_permissions(existing_policy, target_users, target_groups, target_perms, 
                      exclude_users, exclude_groups, exclude_perms,
                      deny_users, deny_groups, deny_perms,
                      exclude_deny_users, exclude_deny_groups, exclude_deny_perms,
                      deny_all, action='add'):
    
    # 1. 初始化 4 组权限的 Map
    allow_u, allow_g = {}, {}
    exclude_u, exclude_g = {}, {}
    deny_u, deny_g = {}, {}
    exclude_deny_u, exclude_deny_g = {}, {}

    # 2. 从 Ranger 现有策略中提取 4 组权限（仅支持 Ranger 1.2.0）
    if existing_policy and isinstance(existing_policy, dict):
        def _parse(items, u_map, g_map):
            if not isinstance(items, list): return
            for item in items:
                if not isinstance(item, dict): continue
                perms = {acc.get('type') for acc in item.get('accesses', []) if isinstance(acc, dict)}
                for u in item.get('users', []): u_map[u] = perms
                for g in item.get('groups', []): g_map[g] = perms

        _parse(existing_policy.get('policyItems', []), allow_u, allow_g)
        _parse(existing_policy.get('excludePolicyItems', []), exclude_u, exclude_g)
        _parse(existing_policy.get('denyPolicyItems', []), deny_u, deny_g)
        _parse(existing_policy.get('excludeDenyPolicyItems', []), exclude_deny_u, exclude_deny_g)

    # 3. 深拷贝原始状态用于比对
    orig_allow_u, orig_allow_g = copy.deepcopy(allow_u), copy.deepcopy(allow_g)
    orig_ex_u, orig_ex_g = copy.deepcopy(exclude_u), copy.deepcopy(exclude_g)
    orig_deny_u, orig_deny_g = copy.deepcopy(deny_u), copy.deepcopy(deny_g)
    orig_ex_d_u, orig_ex_d_g = copy.deepcopy(exclude_deny_u), copy.deepcopy(exclude_deny_g)
    orig_deny_all = existing_policy.get('denyAllOtherAccess', False) if existing_policy else False

    # 4. 增量合并 (Add / Remove)
    is_add = (action == 'add')
    
    def _merge(u_map, g_map, users, groups, perms):
        for u in users:
            if is_add: u_map[u] = u_map.get(u, set()) | perms
            else:
                if u in u_map:
                    u_map[u] = u_map[u] - perms
                    if not u_map[u]: del u_map[u]
        for g in groups:
            if is_add: g_map[g] = g_map.get(g, set()) | perms
            else:
                if g in g_map:
                    g_map[g] = g_map[g] - perms
                    if not g_map[g]: del g_map[g]

    _merge(allow_u, allow_g, target_users, target_groups, target_perms)
    _merge(exclude_u, exclude_g, exclude_users, exclude_groups, exclude_perms)
    _merge(deny_u, deny_g, deny_users, deny_groups, deny_perms)
    _merge(exclude_deny_u, exclude_deny_g, exclude_deny_users, exclude_deny_groups, exclude_deny_perms)

    final_deny_all = deny_all if is_add else orig_deny_all

    # 5. 比对是否发生变化
    is_changed = not (
        _is_dict_map_equal(allow_u, orig_allow_u) and _is_dict_map_equal(allow_g, orig_allow_g) and
        _is_dict_map_equal(exclude_u, orig_ex_u) and _is_dict_map_equal(exclude_g, orig_ex_g) and
        _is_dict_map_equal(deny_u, orig_deny_u) and _is_dict_map_equal(deny_g, orig_deny_g) and
        _is_dict_map_equal(exclude_deny_u, orig_ex_d_u) and _is_dict_map_equal(exclude_deny_g, orig_ex_d_g) and
        (final_deny_all == orig_deny_all)
    )

    if not is_changed: 
        logger.info("权限没有任何变动，跳过更新。")
        return None

    return {
        'allow': {'users': allow_u, 'groups': allow_g},
        'exclude': {'users': exclude_u, 'groups': exclude_g},
        'deny': {'users': deny_u, 'groups': deny_g},
        'exclude_deny': {'users': exclude_deny_u, 'groups': exclude_deny_g},
        'deny_all': final_deny_all
    }