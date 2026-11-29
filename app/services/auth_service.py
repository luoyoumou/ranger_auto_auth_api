import logging
import re
import json
import copy
from sqlalchemy.orm import Session
from app.core.models import Policy, PolicyItem
from app.services.cluster_service import get_cluster_dict
from app.core.param_validator import validate_and_parse_args, clean_permissions
from app.core.ranger_checker import check_users_and_groups
from app.core.pre_checker import (
    validate_hdfs_path, validate_hive_meta, validate_hbase_meta,
    fetch_hive_databases, fetch_hive_tables, fetch_hbase_namespaces, fetch_hbase_tables
)
from app.utils.policy_name_builder import build_policy_name, resolve_hdfs_name_conflict
from app.core.ranger_client import RangerClient
from app.utils.policy_builder import build_policy_jsons
from app.core.permission_merger import merge_permissions
from app.schemas.policy import (
    PolicyRequest, PolicyDeleteRequest, PolicyRefreshRequest,
    PolicyCopyRequest, PolicyModifyRequest, PolicyToggleRequest
)
from app.core.cache_manager import (
    redis_client, TTL, get_ranger_users_cache_key, get_ranger_groups_cache_key
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

class ArgsMock: pass

# ==================== 一致性判断工具函数 ====================

def _extract_ranger_resource(ranger_policy, policy_type):
    res = ranger_policy.get('resources', {}) or {}

    def _vals(key):
        node = res.get(key) or {}
        v = node.get('values') or []
        return v[0] if v else None

    if policy_type == 'hbase':
        return _vals('table'), _vals('column-family'), _vals('column')
    elif policy_type == 'hive':
        db_v = _vals('database')
        tb_v = _vals('table')
        col_v = _vals('column')
        if db_v and tb_v and tb_v != '*':
            return f"{db_v}.{tb_v}", None, col_v
        return db_v, None, col_v
    else:  # hdfs
        return _vals('path'), None, None

def _extract_ranger_resource(ranger_policy, policy_type):
    res = ranger_policy.get('resources', {}) or {}
    def _vals(key):
        node = res.get(key) or {}
        v = node.get('values') or []
        return v[0] if v else None
    if policy_type == 'hbase': return _vals('table'), _vals('column-family'), _vals('column')
    elif policy_type == 'hive':
        db_v = _vals('database'); tb_v = _vals('table'); col_v = _vals('column')
        if db_v and tb_v and tb_v != '*': return f"{db_v}.{tb_v}", None, col_v
        return db_v, None, col_v
    else: return _vals('path'), None, None

def _normalize_hdfs_path(p):
    if p is None: return None
    p = str(p).strip()
    if p == "": return None
    p = re.sub(r'^hdfs://[^/]+', '', p)
    if len(p) > 1 and p.endswith('/'): p = p.rstrip('/')
    return p

def _check_resource_consistent(db_policy, ranger_policy, policy_type, hive_config=None):
    r_url, r_cf, r_col = _extract_ranger_resource(ranger_policy, policy_type)
    r_deny_all = bool(ranger_policy.get('denyAllOtherAccess', ranger_policy.get('isDenyAllElse', False)))
    r_is_enabled = bool(ranger_policy.get('isEnabled', True))

    detail = {'db_or_url': r_url, 'hbase_cf': r_cf, 'resource_column': r_col, 'hdfs_location': None, 'metastore_ok': True, 'is_enabled': '1' if r_is_enabled else '0'}

    if policy_type == 'hive' and r_url:
        is_ok, _, hive_location = validate_hive_meta(r_url, hive_config)
        if is_ok: detail['hdfs_location'] = _normalize_hdfs_path(hive_location)
        else: detail['metastore_ok'] = False

    if not db_policy: return ('inconsistent', detail)
    if (db_policy.db_or_url or None) != r_url: return ('inconsistent', detail)
    if policy_type == 'hbase' and (db_policy.hbase_cf or None) != r_cf: return ('inconsistent', detail)
    
    db_col = getattr(db_policy, 'resource_column', None)
    if r_col is not None and (db_col or '*') != (r_col or '*'): return ('inconsistent', detail)

    db_deny_all_val = getattr(db_policy, 'deny_all_other_access', '0')
    db_deny_all = str(db_deny_all_val).strip().lower() in ('1', 'true')
    if db_deny_all != r_deny_all: return ('inconsistent', detail)

    db_enabled_val = getattr(db_policy, 'is_enabled', '1')
    db_enabled = str(db_enabled_val).strip().lower() in ('1', 'true')
    if db_enabled != r_is_enabled: return ('inconsistent', detail)

    if policy_type == 'hive':
        if not detail['metastore_ok']: return ('metastore_unavailable', detail)
        db_loc = _normalize_hdfs_path(getattr(db_policy, 'hdfs_location', None))
        if (db_loc or None) != (detail['hdfs_location'] or None): return ('inconsistent', detail)

    return ('consistent', detail)


def _parse_ranger_items(items):
    res = {}
    if not isinstance(items, list): return res
    for item in items:
        if not isinstance(item, dict): continue
        perms = frozenset(str(acc.get('type')).lower() for acc in item.get('accesses', []) if isinstance(acc, dict))
        if not perms: continue
        for u in item.get('users', []): res[f"user:{u}"] = res.get(f"user:{u}", frozenset()) | perms
        for g in item.get('groups', []): res[f"group:{g}"] = res.get(f"group:{g}", frozenset()) | perms
    return res

def _parse_db_items(db_items, item_type):
    res = {}
    if not db_items: return res
    for item in db_items:
        if item.item_type != item_type: continue
        perms = frozenset(p.strip().lower() for p in item.permissions.split(',') if p.strip())
        if item.user_name:
            for u in item.user_name.split(','):
                if u: res[f"user:{u}"] = res.get(f"user:{u}", frozenset()) | perms
        if item.group_name:
            for g in item.group_name.split(','):
                if g: res[f"group:{g}"] = res.get(f"group:{g}", frozenset()) | perms
    return res

def _check_permissions_consistent(db_policy, ranger_policy):
    is_deny_all = bool(ranger_policy.get('denyAllOtherAccess'))
    r_allow = _parse_ranger_items(ranger_policy.get('policyItems', []))
    r_ex = _parse_ranger_items(ranger_policy.get('allowExceptions', []))
    d_allow = _parse_db_items(db_policy.items, 'allow') if db_policy else {}
    d_ex = _parse_db_items(db_policy.items, 'exclude_allow') if db_policy else {}

    if r_allow != d_allow or r_ex != d_ex: return False
    if not is_deny_all:
        r_deny = _parse_ranger_items(ranger_policy.get('denyPolicyItems', []))
        r_ex_deny = _parse_ranger_items(ranger_policy.get('denyExceptions', []))
        d_deny = _parse_db_items(db_policy.items, 'deny') if db_policy else {}
        d_ex_deny = _parse_db_items(db_policy.items, 'exclude_deny') if db_policy else {}
        if r_deny != d_deny or r_ex_deny != d_ex_deny: return False
    return True

def _hdfs_matches_main(existing_hdfs, main_policy, hive_location):
    if not hive_location: return True
    if not existing_hdfs: return False
    hdfs_v = (existing_hdfs.get('resources', {}).get('path', {}).get('values') or [None])[0]
    return _normalize_hdfs_path(hdfs_v) == _normalize_hdfs_path(hive_location)

def _build_dict_from_items(items, policy_type):
    u_map, g_map = {}, {}
    for item in items:
        perms = clean_permissions(";".join(item.permissions), policy_type)
        if not perms: continue
        for u in item.users:
            if u.strip(): u_map[u.strip()] = u_map.get(u.strip(), set()) | perms
        for g in item.groups:
            if g.strip(): g_map[g.strip()] = g_map.get(g.strip(), set()) | perms
    return {'users': u_map, 'groups': g_map}


# ==================== 授权 / 回收 ====================

def process_auth_request(req: PolicyRequest, db: Session):
    try:
        cluster_conf = get_cluster_dict(db, req.cluster_name)
        ranger_config = cluster_conf['ranger']
        hdfs_conf = cluster_conf['hdfs']
        hive_conf = cluster_conf['hive']
        hbase_conf = cluster_conf['hbase']
    except Exception as e: return {"code": 500, "msg": f"集群配置加载失败: {str(e)}"}

    try:
        args = ArgsMock()
        for k, v in req.model_dump().items():
            if k not in ['allow_items', 'exclude_allow_items', 'deny_items', 'exclude_deny_items']: setattr(args, k, v)
        policy_type, action, db_or_url_list = validate_and_parse_args(args)
    except ValueError as e: return {"code": 400, "msg": str(e)}

    validated_records = []
    for item in db_or_url_list:
        if policy_type == 'hdfs':
            is_valid, msg, _ = validate_hdfs_path(item, hdfs_conf['webhdfs_hosts'], hdfs_conf['webhdfs_port'], hdfs_conf['kerberos_keytab'], hdfs_conf['kerberos_principal'], hdfs_conf['kerberos_krb5_conf'])
            if not is_valid: return {"code": 400, "msg": msg}
            validated_records.append({'db_or_url': item, 'base_policy_name': build_policy_name(policy_type, item), 'hive_location': None})
        elif policy_type == 'hbase':
            is_valid, msg, _ = validate_hbase_meta(req.cluster_name, item, hbase_conf['rest_urls'], cf_name=req.hbase_cf, hbase_kerberos_principal=hbase_conf['kerberos_principal'], hbase_kerberos_keytab=hbase_conf['kerberos_keytab'], hbase_kerberos_krb5_conf=hbase_conf['kerberos_krb5_conf'])
            if not is_valid: return {"code": 400, "msg": msg}
            validated_records.append({'db_or_url': item, 'policy_name': build_policy_name(policy_type, item, "", hbase_cf=req.hbase_cf), 'hive_location': None})
        else:
            is_valid, suffix, hive_location = validate_hive_meta(item, hive_conf)
            if not is_valid: return {"code": 400, "msg": f"Hive 校验失败: {suffix}"}
            validated_records.append({'db_or_url': item, 'policy_name': build_policy_name(policy_type, item, suffix), 'hive_location': hive_location})

    target_data = _build_dict_from_items(req.allow_items, policy_type)
    exclude_data = _build_dict_from_items(req.exclude_allow_items, policy_type)
    deny_data = _build_dict_from_items(req.deny_items, policy_type)
    exclude_deny_data = _build_dict_from_items(req.exclude_deny_items, policy_type)
    deny_all = req.deny_all_other_access == '1'

    client = RangerClient(base_urls=ranger_config['base_urls'], username=ranger_config['username'], password=ranger_config['password'])
    try:
        all_users = set(target_data['users'].keys()) | set(exclude_data['users'].keys()) | set(deny_data['users'].keys()) | set(exclude_deny_data['users'].keys())
        all_groups = set(target_data['groups'].keys()) | set(exclude_data['groups'].keys()) | set(deny_data['groups'].keys()) | set(exclude_deny_data['groups'].keys())
        check_users_and_groups(client, all_users, all_groups)
    except ValueError as e: return {"code": 400, "msg": str(e)}

    affected_keys = set(rec.get('base_policy_name', rec.get('policy_name')) for rec in validated_records)
    created_policies, updated_policies = [], []

    try:
        for key in affected_keys:
            rec = next((r for r in validated_records if r.get('base_policy_name') == key or r.get('policy_name') == key), None)
            if not rec: continue

            p_name = resolve_hdfs_name_conflict(client, ranger_config['hdfs_service_name'], rec['db_or_url'], rec['base_policy_name']) if policy_type == 'hdfs' else rec['policy_name']
            service_name = ranger_config['hbase_service_name'] if policy_type == 'hbase' else (ranger_config['hdfs_service_name'] if policy_type == 'hdfs' else ranger_config['hive_service_name'])
            existing_main_policy = client.get_policy_by_name(service_name, p_name)
            existing_hdfs_policy = client.get_policy_by_name(ranger_config['hdfs_service_name'], p_name) if policy_type == 'hive' else None

            merged_data = merge_permissions(
                existing_policy=existing_main_policy, target_users=set(target_data['users'].keys()), target_groups=set(target_data['groups'].keys()),
                target_perms=set().union(*target_data['users'].values()) if target_data['users'] else set(),
                exclude_users=set(exclude_data['users'].keys()), exclude_groups=set(exclude_data['groups'].keys()), exclude_perms=set().union(*exclude_data['users'].values()) if exclude_data['users'] else set(),
                deny_users=set(deny_data['users'].keys()), deny_groups=set(deny_data['groups'].keys()), deny_perms=set().union(*deny_data['users'].values()) if deny_data['users'] else set(),
                exclude_deny_users=set(exclude_deny_data['users'].keys()), exclude_deny_groups=set(exclude_deny_data['groups'].keys()), exclude_deny_perms=set().union(*exclude_deny_data['users'].values()) if exclude_deny_data['users'] else set(),
                deny_all=deny_all, action=action
            )
            if merged_data is None: continue

            policies_to_create = build_policy_jsons(
                policy_type=policy_type, policy_name=p_name, hive_db_or_table=rec['db_or_url'], hive_location=rec.get('hive_location'),
                hdfs_path=rec['db_or_url'] if policy_type == 'hdfs' else None, ranger_config=ranger_config, merged_data=merged_data, hbase_cf=req.hbase_cf, resource_column='*'
            )

            ranger_policy_id = None
            for item in policies_to_create:
                s_name, policy_json = item["service"], item["json"]
                existing_policy = existing_hdfs_policy if s_name == ranger_config['hdfs_service_name'] else existing_main_policy
                if existing_policy:
                    updated_policies.append({'service': s_name, 'policy_id': existing_policy.get('id'), 'original_json': existing_policy})
                    policy_json['name'] = p_name
                    if not client.update_policy(existing_policy.get('id'), policy_json): raise Exception(f"更新失败")
                    if s_name == service_name: ranger_policy_id = existing_policy.get('id')
                else:
                    res = client.create_policy(policy_json)
                    if res and (res.get('id') or res.get('policyId')):
                        new_id = res.get('id') or res.get('policyId')
                        created_policies.append({'service': s_name, 'policy_id': new_id})
                        if s_name == service_name: ranger_policy_id = new_id
                    else: raise Exception(f"创建失败")

            final_hbase_cf = req.hbase_cf if policy_type == 'hbase' else None
            final_hdfs_location = rec['hive_location'] if policy_type == 'hive' else (rec['db_or_url'] if policy_type == 'hdfs' else None)
            final_resource_column = '*' if policy_type in ('hive', 'hbase') else None
            final_is_enabled = '1' if (existing_main_policy and existing_main_policy.get('isEnabled')) or not existing_main_policy else '0'

            db_policy = db.query(Policy).filter(Policy.cluster_name == req.cluster_name, Policy.policy_id == ranger_policy_id).first()
            if not db_policy:
                db_policy = Policy(cluster_name=req.cluster_name, policy_id=ranger_policy_id, policy_type=policy_type, policy_name=p_name, db_or_url=rec['db_or_url'], hbase_cf=final_hbase_cf, resource_column=final_resource_column, hdfs_location=final_hdfs_location, deny_all_other_access='1' if deny_all else '0', is_enabled=final_is_enabled)
                db.add(db_policy)
            else:
                db_policy.db_or_url = rec['db_or_url']; db_policy.hbase_cf = final_hbase_cf; db_policy.resource_column = final_resource_column; db_policy.hdfs_location = final_hdfs_location
                db_policy.deny_all_other_access = '1' if deny_all else '0'; db_policy.is_enabled = final_is_enabled
                db.query(PolicyItem).filter(PolicyItem.cluster_name == req.cluster_name, PolicyItem.policy_id == ranger_policy_id).delete()

            item_agg = {}
            def aggregate_items(users_map, groups_map, item_type):
                if item_type not in item_agg: item_agg[item_type] = {}
                for name, perms in users_map.items():
                    if not perms: continue
                    perm_str = ",".join(sorted(perms))
                    if perm_str not in item_agg[item_type]: item_agg[item_type][perm_str] = {"users": set(), "groups": set()}
                    item_agg[item_type][perm_str]["users"].add(name)
                for name, perms in groups_map.items():
                    if not perms: continue
                    perm_str = ",".join(sorted(perms))
                    if perm_str not in item_agg[item_type]: item_agg[item_type][perm_str] = {"users": set(), "groups": set()}
                    item_agg[item_type][perm_str]["groups"].add(name)

            aggregate_items(merged_data['allow']['users'], merged_data['allow']['groups'], 'allow')
            aggregate_items(merged_data['exclude']['users'], merged_data['exclude']['groups'], 'exclude_allow')
            aggregate_items(merged_data['deny']['users'], merged_data['deny']['groups'], 'deny')
            aggregate_items(merged_data['exclude_deny']['users'], merged_data['exclude_deny']['groups'], 'exclude_deny')

            for item_type, perm_groups in item_agg.items():
                for perm_str, entities in perm_groups.items():
                    db.add(PolicyItem(cluster_name=req.cluster_name, policy_id=ranger_policy_id, item_type=item_type, user_name=",".join(sorted(entities["users"])) if entities["users"] else None, group_name=",".join(sorted(entities["groups"])) if entities["groups"] else None, permissions=perm_str))

        db.commit()
    except Exception as e:
        logger.error(f"❌ 执行失败，触发全局回滚: {str(e)}")
        db.rollback()
        for up in reversed(updated_policies): client.update_policy(up['policy_id'], up['original_json'])
        for cp in reversed(created_policies): client.delete_policy(cp['policy_id'])
        return {"code": 500, "msg": f"执行失败已全局回滚: {str(e)}"}

    return {"code": 200, "msg": "授权成功并已落库"}

# ==================== 删除策略 ====================

def delete_policies(req: PolicyDeleteRequest, db: Session):
    try:
        cluster_conf = get_cluster_dict(db, req.cluster_name)
        ranger_config = cluster_conf['ranger']
    except Exception as e:
        return {"code": 500, "msg": f"配置加载失败: {str(e)}"}

    target_policy_names = set()

    if getattr(req, 'policy_name', None): target_policy_names.add(req.policy_name)
    if getattr(req, 'policy_names', None): target_policy_names.update(req.policy_names)

    obj_list = []
    if getattr(req, 'db_or_url', None): obj_list.append(req.db_or_url)
    if getattr(req, 'db_or_urls', None): obj_list.extend(req.db_or_urls)

    if obj_list:
        try:
            class ArgsMock: pass
            args = ArgsMock()
            args.policy_type = req.policy_type
            args.hbase_cf = req.hbase_cf
            args.db_or_url = ";".join(obj_list)

            parsed_type, _, list_res = validate_and_parse_args(args)
            if not list_res: return {"code": 400, "msg": "未能从 db_or_url 中解析出有效的对象名称"}

            for target_obj in list_res:
                if req.policy_type == 'hbase':
                    p_name = build_policy_name(req.policy_type, target_obj, "", hbase_cf=req.hbase_cf)
                elif req.policy_type == 'hdfs':
                    p_name = build_policy_name(req.policy_type, target_obj)
                else:
                    p_name = build_policy_name(req.policy_type, target_obj, "")
                target_policy_names.add(p_name)
        except Exception as e:
            return {"code": 400, "msg": f"参数解析异常: {str(e)}"}

    if not target_policy_names:
        return {"code": 400, "msg": "未解析出任何需要删除的 Policy 名称"}

    client = RangerClient(base_urls=ranger_config['base_urls'], username=ranger_config['username'], password=ranger_config['password'], verify_ssl=False)

    ranger_snapshots = []
    db_records_to_delete = []
    deleted_policy_names = []

    try:
        for p_name in target_policy_names:
            db_policy = db.query(Policy).filter(Policy.cluster_name == req.cluster_name, Policy.policy_name == p_name).populate_existing().first()
            policy_type = req.policy_type
            if not policy_type and db_policy: policy_type = db_policy.policy_type
            if not policy_type: continue

            if policy_type == 'hbase':
                main_service = ranger_config['hbase_service_name']
            elif policy_type == 'hdfs':
                main_service = ranger_config['hdfs_service_name']
            else:
                main_service = ranger_config['hive_service_name']

            main_policy = client.get_policy_by_name(main_service, p_name)
            hdfs_policy = client.get_policy_by_name(ranger_config['hdfs_service_name'], p_name) if policy_type == 'hive' else None

            if not main_policy and not hdfs_policy:
                if db_policy: db_records_to_delete.append(db_policy)
                continue

            if main_policy: ranger_snapshots.append({'service': main_service, 'json': main_policy})
            if hdfs_policy: ranger_snapshots.append({'service': ranger_config['hdfs_service_name'], 'json': hdfs_policy})

            if main_policy:
                if not client.delete_policy(main_policy.get('id')): raise Exception(f"删除 Ranger 主策略 [{p_name}] 失败")
            if hdfs_policy:
                if not client.delete_policy(hdfs_policy.get('id')): raise Exception(f"删除 Ranger HDFS 策略 [{p_name}] 失败")

            if db_policy: db_records_to_delete.append(db_policy)
            deleted_policy_names.append(p_name)

        for db_policy in db_records_to_delete: db.delete(db_policy)
        db.commit()
        logger.info(f"✅ 批量删除成功: {deleted_policy_names}")

    except Exception as e:
        logger.error(f"❌ 批量删除失败，触发全局回滚: {str(e)}")
        db.rollback()
        for snapshot in reversed(ranger_snapshots):
            try:
                p_json = snapshot['json']
                if 'id' in p_json: del p_json['id']
                if 'name' not in p_json and 'policyName' in p_json: p_json['name'] = p_json['policyName']
                client.create_policy(p_json)
            except Exception as ex:
                logger.error(f"补偿恢复失败! {snapshot['json'].get('name')} - {ex}")
        return {"code": 500, "msg": f"删除失败已回滚: {str(e)}"}

    return {"code": 200, "msg": f"成功删除了 {len(deleted_policy_names)} 个策略", "data": {"deleted": deleted_policy_names}}


# ==================== 刷新策略 ====================

def refresh_policies(req: PolicyRefreshRequest, db: Session):
    try:
        cluster_conf = get_cluster_dict(db, req.cluster_name)
        ranger_config = cluster_conf['ranger']
        hive_conf = cluster_conf['hive']
    except Exception as e:
        return {"code": 500, "msg": f"配置加载失败: {str(e)}"}

    client = RangerClient(base_urls=ranger_config['base_urls'], username=ranger_config['username'], password=ranger_config['password'], verify_ssl=False)

    refreshed = []
    warnings = []
    failed = []

    for p_name in req.policy_names:
        logger.info(f"\n================== 开始刷新策略: {p_name} ==================")

        if req.policy_type == 'hbase':
            main_service = ranger_config['hbase_service_name']
        elif req.policy_type == 'hdfs':
            main_service = ranger_config['hdfs_service_name']
        else:
            main_service = ranger_config['hive_service_name']

        ranger_policy = client.get_policy_by_name(main_service, p_name)

        import json as _json
        print("\n" + "="*50)
        print("【Ranger 返回的真实 JSON】:")
        print(_json.dumps(ranger_policy, indent=2, ensure_ascii=False))
        print("="*50 + "\n")

        if not ranger_policy:
            logger.warning(f"策略 {p_name} 在 Ranger 中不存在")
            failed.append({"policy_name": p_name, "msg": "Ranger 中不存在该策略"})
            continue

        db_policy = db.query(Policy).filter(Policy.cluster_name == req.cluster_name, Policy.policy_name == p_name).first()

        resource_status, resource_detail = _check_resource_consistent(
            db_policy, ranger_policy, req.policy_type,
            hive_config=hive_conf
        )

        if resource_status == 'metastore_unavailable':
            logger.warning(f"策略 {p_name} 的 Hive 元数据查询失败，跳过")
            warnings.append(f"Policy [{p_name}] Hive Metastore 查询失败，跳过刷新")
            continue

        is_resource_changed = (resource_status == 'inconsistent')
        logger.info(f"【调试】资源是否变化: {is_resource_changed}")

        r_url = resource_detail['db_or_url']
        r_cf = resource_detail['hbase_cf']
        r_col = resource_detail['resource_column']
        hive_location = resource_detail['hdfs_location']
        r_enabled = resource_detail['is_enabled']

        logger.info("【调试】准备执行 _check_permissions_consistent 比对...")
        is_permissions_changed = not _check_permissions_consistent(db_policy, ranger_policy)
        logger.info(f"【调试】权限是否变化: {is_permissions_changed}")

        if not is_resource_changed and not is_permissions_changed and db_policy is not None:
            logger.info(f"【调试】资源和权限都没变，准备检查 HDFS 联动...")
            skip = True
            if req.policy_type == 'hive':
                existing_hdfs = client.get_policy_by_name(ranger_config['hdfs_service_name'], p_name)
                if not _hdfs_matches_main(existing_hdfs, ranger_policy, hive_location):
                    logger.info(f"【调试】HDFS 路径不一致，强制不跳过！")
                    skip = False

            if skip:
                logger.info(f"【调试】跳过刷新: {p_name}")
                warnings.append(f"Policy [{p_name}] 资源对象与四组权限均未改变，无需刷新")
                continue

        logger.info(f"【调试】决定执行落库更新: {p_name}")

        try:
            if req.policy_type == 'hive' and hive_location:
                hdfs_json = {
                    "name": p_name, "service": ranger_config['hdfs_service_name'],
                    "resources": {"path": {"values": [hive_location], "isRecursive": True, "isExcludes": False}},
                    "policyItems": copy.deepcopy(ranger_policy.get('policyItems', [])),
                    "denyPolicyItems": copy.deepcopy(ranger_policy.get('denyPolicyItems', [])),
                    "allowExceptions": copy.deepcopy(ranger_policy.get('allowExceptions', [])),
                    "denyExceptions": copy.deepcopy(ranger_policy.get('denyExceptions', [])),
                    "isEnabled": bool(ranger_policy.get('isEnabled', True)),
                    "isAuditEnabled": True
                }

                def _map_perms(perms):
                    res = set()
                    for p in perms:
                        p_lower = str(p).lower()
                        if p_lower in ['select', 'read']: res.update(['read', 'execute'])
                        elif p_lower in ['update', 'write', 'create', 'drop', 'alter']: res.update(['write', 'execute'])
                    return res

                for item_key in ['policyItems', 'denyPolicyItems', 'allowExceptions', 'denyExceptions']:
                    for item in hdfs_json.get(item_key, []):
                        item['accesses'] = [{"type": p, "isAllowed": True} for p in _map_perms([acc['type'] for acc in item.get('accesses', [])])]

                existing_hdfs = client.get_policy_by_name(ranger_config['hdfs_service_name'], p_name)
                if existing_hdfs: client.update_policy(existing_hdfs['id'], hdfs_json)
                else: client.create_policy(hdfs_json)

            if not db_policy:
                db_policy = Policy(
                    cluster_name=req.cluster_name, policy_id=ranger_policy['id'],
                    policy_type=req.policy_type, policy_name=p_name, db_or_url=r_url,
                    hbase_cf=r_cf, resource_column=r_col or '*', hdfs_location=hive_location,
                    deny_all_other_access='1' if bool(ranger_policy.get('denyAllOtherAccess', ranger_policy.get('isDenyAllElse', False))) else '0',
                    is_enabled=r_enabled
                )
                db.add(db_policy)
            else:
                db_policy.db_or_url = r_url
                db_policy.hbase_cf = r_cf
                db_policy.resource_column = r_col or '*'
                db_policy.hdfs_location = hive_location
                db_policy.deny_all_other_access = '1' if bool(ranger_policy.get('denyAllOtherAccess', ranger_policy.get('isDenyAllElse', False))) else '0'
                db_policy.is_enabled = r_enabled
                db.query(PolicyItem).filter(
                    PolicyItem.cluster_name == req.cluster_name,
                    PolicyItem.policy_id == db_policy.policy_id
                ).delete()

            item_agg = {}
            def aggregate_items(items, item_type):
                if item_type not in item_agg: item_agg[item_type] = {}
                for item in items:
                    if not isinstance(item, dict): continue
                    perms = sorted(list(set(str(acc.get('type')).lower() for acc in item.get('accesses', []) if isinstance(acc, dict))))
                    if not perms: continue
                    perm_str = ",".join(perms)
                    if perm_str not in item_agg[item_type]: item_agg[item_type][perm_str] = {"users": set(), "groups": set()}
                    for u in item.get('users', []): item_agg[item_type][perm_str]["users"].add(u)
                    for g in item.get('groups', []): item_agg[item_type][perm_str]["groups"].add(g)

            aggregate_items(ranger_policy.get('policyItems', []), 'allow')
            aggregate_items(ranger_policy.get('denyPolicyItems', []), 'deny')
            aggregate_items(ranger_policy.get('allowExceptions', []), 'exclude_allow')
            aggregate_items(ranger_policy.get('denyExceptions', []), 'exclude_deny')

            for item_type, perm_groups in item_agg.items():
                for perm_str, entities in perm_groups.items():
                    db.add(PolicyItem(
                        cluster_name=req.cluster_name, policy_id=db_policy.policy_id,
                        item_type=item_type,
                        user_name=",".join(sorted(entities["users"])) if entities["users"] else None,
                        group_name=",".join(sorted(entities["groups"])) if entities["groups"] else None,
                        permissions=perm_str
                    ))

            db.flush()
            refreshed.append(p_name)
            logger.info(f"【调试】落库成功: {p_name}")

        except Exception as ex:
            logger.error(f"落库或同步 HDFS 异常: {str(ex)}")
            failed.append({"policy_name": p_name, "msg": f"落库或同步 HDFS 异常: {str(ex)}"})

    try:
        db.commit()
    except Exception as e:
        db.rollback()
        return {"code": 500, "msg": f"数据库提交失败: {str(e)}"}

    return {"code": 200, "msg": f"刷新完毕。成功 {len(refreshed)} 个，跳过 {len(warnings)} 个，失败 {len(failed)} 个。", "data": {"refreshed": refreshed, "warnings": warnings, "failed": failed}}


# ==================== 拷贝策略 ====================

def copy_policy(req: "PolicyCopyRequest", db: Session):
    try:
        cluster_conf = get_cluster_dict(db, req.cluster_name)
        ranger_config = cluster_conf['ranger']
        hdfs_conf = cluster_conf['hdfs']
        hive_conf = cluster_conf['hive']
        hbase_conf = cluster_conf['hbase']
    except Exception as e:
        return {"code": 500, "msg": f"集群配置加载失败: {str(e)}"}

    hdfs_webhdfs_hosts = hdfs_conf['webhdfs_hosts']
    hdfs_webhdfs_port = hdfs_conf['webhdfs_port']
    hdfs_kerberos_keytab = hdfs_conf['kerberos_keytab']
    hdfs_kerberos_principal = hdfs_conf['kerberos_principal']
    hbase_rest_urls = hbase_conf['rest_urls']
    hbase_kerberos_principal = hbase_conf['kerberos_principal']
    hbase_kerberos_keytab = hbase_conf['kerberos_keytab']
    hdfs_service_name = ranger_config.get('hdfs_service_name')
    hbase_service_name = ranger_config.get('hbase_service_name')

    client = RangerClient(base_urls=ranger_config['base_urls'], username=ranger_config['username'], password=ranger_config['password'], verify_ssl=False)

    db_source = db.query(Policy).filter(Policy.cluster_name == req.cluster_name, Policy.policy_name == req.source_policy_name).first()
    if not db_source:
        return {"code": 400, "msg": f"源策略 {req.source_policy_name} 不存在"}

    refresh_req = PolicyRefreshRequest(cluster_name=req.cluster_name, policy_type=db_source.policy_type, policy_names=[req.source_policy_name])
    refresh_res = refresh_policies(refresh_req, db)
    if refresh_res.get("code") != 200 or (refresh_res.get("data", {}).get("failed")):
        return {"code": 500, "msg": f"源策略刷新失败，无法拷贝: {refresh_res.get('msg')}"}

    db_source = db.query(Policy).filter(Policy.cluster_name == req.cluster_name, Policy.policy_name == req.source_policy_name).first()

    try:
        class ArgsMock: pass
        args = ArgsMock()
        args.policy_type = req.policy_type
        args.db_or_url = req.target_db_or_url
        args.hbase_cf = req.target_hbase_cf
        _, _, target_objs = validate_and_parse_args(args)
        if not target_objs: return {"code": 400, "msg": "目标对象为空"}
    except ValueError as e:
        return {"code": 400, "msg": f"目标对象解析失败: {str(e)}"}

    validated_records = []
    for obj in target_objs:
        if req.policy_type == 'hbase':
            is_valid, msg, _ = validate_hbase_meta(
                req.cluster_name, obj, hbase_rest_urls,
                cf_name=req.target_hbase_cf,
                hbase_kerberos_principal=hbase_kerberos_principal,
                hbase_kerberos_keytab=hbase_kerberos_keytab
            )
            if not is_valid: return {"code": 400, "msg": f"目标 HBase 对象校验失败: {obj} - {msg}"}
            p_name = build_policy_name(req.policy_type, obj, "", hbase_cf=req.target_hbase_cf)
            validated_records.append({'db_or_url': obj, 'policy_name': p_name, 'hive_location': None})
        elif req.policy_type == 'hdfs':
            is_valid, msg, _ = validate_hdfs_path(obj, hdfs_webhdfs_hosts, hdfs_webhdfs_port, hdfs_kerberos_keytab, hdfs_kerberos_principal)
            if not is_valid: return {"code": 400, "msg": f"目标 HDFS 路径校验失败: {obj} - {msg}"}
            base_name = build_policy_name(req.policy_type, obj)
            p_name = resolve_hdfs_name_conflict(client, hdfs_service_name, obj, base_name)
            validated_records.append({'db_or_url': obj, 'policy_name': p_name, 'hive_location': None})
        else:
            is_valid, suffix, hive_location = validate_hive_meta(obj, hive_conf)
            if not is_valid: return {"code": 400, "msg": f"目标 Hive 对象校验失败: {obj}"}
            p_name = build_policy_name(req.policy_type, obj, suffix)
            validated_records.append({'db_or_url': obj, 'policy_name': p_name, 'hive_location': hive_location})

        if req.policy_type == 'hbase':
            service_name = hbase_service_name
        elif req.policy_type == 'hdfs':
            service_name = hdfs_service_name
        else:
            service_name = ranger_config['hive_service_name']

        if client.get_policy_by_name(service_name, p_name):
            return {"code": 400, "msg": f"拷贝中止！目标对象的策略 [{p_name}] 在 Ranger 中已存在，无法覆盖"}

        if req.policy_type == 'hive' and hive_location:
            if client.get_policy_by_name(ranger_config['hdfs_service_name'], p_name):
                return {"code": 400, "msg": f"拷贝中止！目标对象的 HDFS 策略 [{p_name}] 已存在，无法覆盖"}

    target_data = _build_dict_from_items(req.allow_items, req.policy_type)
    exclude_data = _build_dict_from_items(req.exclude_allow_items, req.policy_type)
    deny_data = _build_dict_from_items(req.deny_items, req.policy_type)
    exclude_deny_data = _build_dict_from_items(req.exclude_deny_items, req.policy_type)

    merged_data_template = {
        'allow': {'users': target_data['users'], 'groups': target_data['groups']},
        'exclude': {'users': exclude_data['users'], 'groups': exclude_data['groups']},
        'deny': {'users': deny_data['users'], 'groups': deny_data['groups']},
        'exclude_deny': {'users': exclude_deny_data['users'], 'groups': exclude_deny_data['groups']},
        'deny_all': (req.deny_all_other_access == '1'),
    }

    created_policies = []
    try:
        for rec in validated_records:
            p_name = rec['policy_name']
            policies_to_create = build_policy_jsons(
                policy_type=req.policy_type, policy_name=p_name,
                hive_db_or_table=rec['db_or_url'], hive_location=rec.get('hive_location'),
                hdfs_path=rec['db_or_url'] if req.policy_type == 'hdfs' else None,
                ranger_config=ranger_config,
                merged_data=merged_data_template, hbase_cf=req.target_hbase_cf,
                resource_column=req.target_resource_column
            )

            ranger_policy_id = None
            for item in policies_to_create:
                s_name, policy_json = item["service"], item["json"]
                res = client.create_policy(policy_json)
                if res and (res.get('id') or res.get('policyId')):
                    new_id = res.get('id') or res.get('policyId')
                    created_policies.append({'service': s_name, 'policy_id': new_id})
                    if s_name == (hbase_service_name if req.policy_type == 'hbase' else (hdfs_service_name if req.policy_type == 'hdfs' else ranger_config['hive_service_name'])):
                        ranger_policy_id = new_id
                else:
                    raise Exception(f"拷贝目标策略 [{p_name}] 失败")

            if not ranger_policy_id: raise Exception(f"目标策略 [{p_name}] 未获取到 Ranger ID")

            final_hbase_cf = req.target_hbase_cf if req.policy_type == 'hbase' else None
            db_policy = Policy(
                cluster_name=req.cluster_name,
                policy_id=ranger_policy_id,
                policy_type=req.policy_type,
                policy_name=p_name,
                db_or_url=rec['db_or_url'],
                hbase_cf=final_hbase_cf,
                resource_column=req.target_resource_column if req.policy_type in ('hive', 'hbase') else None,
                hdfs_location=rec['hive_location'] if req.policy_type == 'hive' else (rec['db_or_url'] if req.policy_type == 'hdfs' else None),
                deny_all_other_access='1' if merged_data_template['deny_all'] else '0',
                is_enabled='1'
            )
            db.add(db_policy)

            item_agg = {}
            def aggregate(users_map, groups_map, item_type):
                if item_type not in item_agg: item_agg[item_type] = {}
                for name, perms in users_map.items():
                    if not perms: continue
                    perm_str = ",".join(sorted(perms))
                    bucket = item_agg[item_type].setdefault(perm_str, {"users": set(), "groups": set()})
                    bucket["users"].add(name)
                for name, perms in groups_map.items():
                    if not perms: continue
                    perm_str = ",".join(sorted(perms))
                    bucket = item_agg[item_type].setdefault(perm_str, {"users": set(), "groups": set()})
                    bucket["groups"].add(name)

            aggregate(merged_data_template['allow']['users'], merged_data_template['allow']['groups'], 'allow')
            aggregate(merged_data_template['exclude']['users'], merged_data_template['exclude']['groups'], 'exclude_allow')
            aggregate(merged_data_template['deny']['users'], merged_data_template['deny']['groups'], 'deny')
            aggregate(merged_data_template['exclude_deny']['users'], merged_data_template['exclude_deny']['groups'], 'exclude_deny')

            for item_type, perm_groups in item_agg.items():
                for perm_str, entities in perm_groups.items():
                    db.add(PolicyItem(
                        cluster_name=req.cluster_name, policy_id=db_policy.policy_id,
                        item_type=item_type,
                        user_name=",".join(sorted(entities["users"])) if entities["users"] else None,
                        group_name=",".join(sorted(entities["groups"])) if entities["groups"] else None,
                        permissions=perm_str
                    ))

        db.commit()
        return {"code": 200, "msg": f"成功拷贝了 {len(validated_records)} 个策略 (含 Hive 联动 HDFS)"}

    except Exception as e:
        logger.error(f"❌ 拷贝失败，触发全局回滚: {str(e)}")
        db.rollback()
        for cp in reversed(created_policies): client.delete_policy(cp['policy_id'])
        return {"code": 500, "msg": f"拷贝失败已回滚: {str(e)}"}


# ==================== 修改已有策略 ====================

def modify_policy(req: "PolicyModifyRequest", db: Session):
    from app.schemas.policy import PolicyModifyRequest

    try:
        cluster_conf = get_cluster_dict(db, req.cluster_name)
        ranger_config = cluster_conf['ranger']
        hdfs_conf = cluster_conf['hdfs']
        hive_conf = cluster_conf['hive']
        hbase_conf = cluster_conf['hbase']
    except Exception as e:
        return {"code": 500, "msg": f"集群配置加载失败: {str(e)}"}

    hdfs_webhdfs_hosts = hdfs_conf['webhdfs_hosts']
    hdfs_webhdfs_port = hdfs_conf['webhdfs_port']
    hdfs_kerberos_keytab = hdfs_conf['kerberos_keytab']
    hdfs_kerberos_principal = hdfs_conf['kerberos_principal']
    hbase_rest_urls = hbase_conf['rest_urls']
    hbase_kerberos_principal = hbase_conf['kerberos_principal']
    hbase_kerberos_keytab = hbase_conf['kerberos_keytab']
    hdfs_service_name = ranger_config.get('hdfs_service_name')
    hbase_service_name = ranger_config.get('hbase_service_name')

    client = RangerClient(base_urls=ranger_config['base_urls'], username=ranger_config['username'], password=ranger_config['password'], verify_ssl=False)

    policy_name = req.policy_name
    db_policy = db.query(Policy).filter(Policy.cluster_name == req.cluster_name, Policy.policy_name == policy_name).first()
    if db_policy: policy_type = db_policy.policy_type
    elif policy_name.startswith('hi_'): policy_type = 'hive'
    elif policy_name.startswith('hb_'): policy_type = 'hbase'
    elif policy_name.startswith('hd_'): policy_type = 'hdfs'
    else: return {"code": 400, "msg": f"无法识别策略类型: {policy_name}"}

    if policy_type == 'hbase':
        main_service = hbase_service_name
    elif policy_type == 'hdfs':
        main_service = hdfs_service_name
    else:
        main_service = ranger_config['hive_service_name']

    existing_main = client.get_policy_by_name(main_service, policy_name)
    if not existing_main: return {"code": 404, "msg": f"Ranger 中不存在策略 [{policy_name}]"}

    r_url, r_cf, r_col = _extract_ranger_resource(existing_main, policy_type)

    if req.db_or_url is not None and req.db_or_url.strip():
        target_url_input = req.db_or_url.strip()
        try:
            class _Args: pass
            a = _Args()
            a.policy_type = policy_type
            a.db_or_url = target_url_input
            a.hbase_cf = req.hbase_cf if req.hbase_cf is not None else (r_cf or '*')
            _, _, parsed = validate_and_parse_args(a)
            if len(parsed) != 1: return {"code": 400, "msg": f"modify 接口每次只允许修改一个对象，当前解析出 {len(parsed)} 个"}
            target_url = parsed[0]
        except ValueError as e:
            return {"code": 400, "msg": f"新资源解析失败: {e}"}
    else: target_url = r_url

    target_cf = (req.hbase_cf if req.hbase_cf is not None else (r_cf if policy_type == 'hbase' else '*'))
    target_col = (req.resource_column if getattr(req, 'resource_column', None) is not None else (r_col or '*'))

    hive_location = None
    if policy_type == 'hive':
        ok, msg, hive_location = validate_hive_meta(target_url, hive_conf)
        if not ok: return {"code": 400, "msg": f"Hive 目标校验失败: {msg}"}
        hive_location = _normalize_hdfs_path(hive_location)
    elif policy_type == 'hdfs':
        ok, msg, _ = validate_hdfs_path(target_url, hdfs_webhdfs_hosts, hdfs_webhdfs_port, hdfs_kerberos_keytab, hdfs_kerberos_principal)
        if not ok: return {"code": 400, "msg": f"HDFS 目标校验失败: {msg}"}
    elif policy_type == 'hbase':
        ok, msg, _ = validate_hbase_meta(
            req.cluster_name, target_url, hbase_rest_urls,
            cf_name=target_cf,
            hbase_kerberos_principal=hbase_kerberos_principal,
            hbase_kerberos_keytab=hbase_kerberos_keytab
        )
        if not ok: return {"code": 400, "msg": f"HBase 目标校验失败: {msg}"}

    target_data = _build_dict_from_items(req.allow_items, policy_type)
    exclude_data = _build_dict_from_items(req.exclude_allow_items, policy_type)
    deny_data = _build_dict_from_items(req.deny_items, policy_type)
    exclude_deny_data = _build_dict_from_items(req.exclude_deny_items, policy_type)

    new_data = {
        'allow': {'users': target_data['users'], 'groups': target_data['groups']},
        'exclude': {'users': exclude_data['users'], 'groups': exclude_data['groups']},
        'deny': {'users': deny_data['users'], 'groups': deny_data['groups']},
        'exclude_deny': {'users': exclude_deny_data['users'], 'groups': exclude_deny_data['groups']},
        'deny_all': (req.deny_all_other_access == '1'),
    }

    all_users, all_groups = set(), set()
    for grp in ['allow', 'exclude', 'deny', 'exclude_deny']:
        all_users |= set(new_data[grp]['users'].keys())
        all_groups |= set(new_data[grp]['groups'].keys())
    try:
        check_users_and_groups(client, all_users, all_groups)
    except ValueError as e:
        return {"code": 400, "msg": str(e)}

    target_policies = build_policy_jsons(
        policy_type=policy_type, policy_name=policy_name,
        hive_db_or_table=target_url, hive_location=hive_location,
        hdfs_path=target_url if policy_type == 'hdfs' else None,
        ranger_config=ranger_config, merged_data=new_data,
        hbase_cf=target_cf, resource_column=target_col
    )

    existing_hdfs = (client.get_policy_by_name(ranger_config['hdfs_service_name'], policy_name) if policy_type == 'hive' else None)

    resource_status, resource_detail = _check_resource_consistent(db_policy, existing_main, policy_type, hive_config=hive_conf)
    if resource_status == 'metastore_unavailable':
        return {"code": 500, "msg": "Hive Metastore 查询失败，无法校验资源一致性，已中止修改"}

    is_resource_consistent = (resource_status == 'consistent')
    if req.db_or_url is not None and req.db_or_url.strip(): is_resource_consistent = False
    if getattr(req, 'resource_column', None) is not None: is_resource_consistent = False
    if req.hbase_cf is not None: is_resource_consistent = False

    is_perm_consistent = _check_permissions_consistent(db_policy, existing_main)

    if is_resource_consistent and is_perm_consistent and db_policy is not None:
        if policy_type == 'hive':
            hdfs_consistent = _hdfs_matches_main(existing_hdfs, existing_main, hive_location)
            if not hdfs_consistent: is_perm_consistent = False
        if is_perm_consistent:
            return {"code": 200, "msg": f"策略 [{policy_name}] 资源与权限完全一致，无需修改", "data": {"skipped": True}}

    ranger_snapshots = []
    try:
        for item in target_policies:
            s_name, policy_json = item["service"], item["json"]
            exist = (existing_hdfs if s_name == ranger_config['hdfs_service_name'] else existing_main)

            if exist:
                ranger_snapshots.append({'policy_id': exist['id'], 'original_json': exist})
                policy_json['name'] = policy_name
                if not client.update_policy(exist['id'], policy_json): raise Exception(f"更新 [{s_name}] 策略失败")
            else:
                res = client.create_policy(policy_json)
                if not res or not (res.get('id') or res.get('policyId')): raise Exception(f"创建 [{s_name}] 策略失败")
                ranger_snapshots.append({'created_id': res.get('id') or res.get('policyId'), 'service': s_name})

        main_policy_id = existing_main.get('id')
        final_is_enabled = resource_detail['is_enabled']

        if not db_policy:
            db_policy = Policy(
                cluster_name=req.cluster_name,
                policy_id=main_policy_id,
                policy_type=policy_type,
                policy_name=policy_name,
                db_or_url=target_url,
                hbase_cf=target_cf if policy_type == 'hbase' else None,
                resource_column=target_col if policy_type in ('hive', 'hbase') else None,
                hdfs_location=hive_location if policy_type == 'hive' else (target_url if policy_type == 'hdfs' else None),
                deny_all_other_access='1' if new_data['deny_all'] else '0',
                is_enabled=final_is_enabled
            )
            db.add(db_policy)
        else:
            db_policy.db_or_url = target_url
            db_policy.hbase_cf = target_cf if policy_type == 'hbase' else None
            db_policy.resource_column = target_col if policy_type in ('hive', 'hbase') else None
            db_policy.hdfs_location = hive_location if policy_type == 'hive' else (target_url if policy_type == 'hdfs' else None)
            db_policy.deny_all_other_access = '1' if new_data['deny_all'] else '0'
            db_policy.is_enabled = final_is_enabled
            db.query(PolicyItem).filter(PolicyItem.cluster_name == req.cluster_name, PolicyItem.policy_id == db_policy.policy_id).delete()

        item_agg = {}
        def aggregate(users_map, groups_map, item_type):
            if item_type not in item_agg: item_agg[item_type] = {}
            for name, perms in users_map.items():
                if not perms: continue
                perm_str = ",".join(sorted(perms))
                bucket = item_agg[item_type].setdefault(perm_str, {"users": set(), "groups": set()})
                bucket["users"].add(name)
            for name, perms in groups_map.items():
                if not perms: continue
                perm_str = ",".join(sorted(perms))
                bucket = item_agg[item_type].setdefault(perm_str, {"users": set(), "groups": set()})
                bucket["groups"].add(name)

        aggregate(new_data['allow']['users'], new_data['allow']['groups'], 'allow')
        aggregate(new_data['exclude']['users'], new_data['exclude']['groups'], 'exclude_allow')
        aggregate(new_data['deny']['users'], new_data['deny']['groups'], 'deny')
        aggregate(new_data['exclude_deny']['users'], new_data['exclude_deny']['groups'], 'exclude_deny')

        for item_type, perm_groups in item_agg.items():
            for perm_str, entities in perm_groups.items():
                db.add(PolicyItem(cluster_name=req.cluster_name, policy_id=db_policy.policy_id, item_type=item_type, user_name=",".join(sorted(entities["users"])) if entities["users"] else None, group_name=",".join(sorted(entities["groups"])) if entities["groups"] else None, permissions=perm_str))

        db.commit()
        logger.info(f"✅ 策略 [{policy_name}] 修改成功")
        return {"code": 200, "msg": f"策略 [{policy_name}] 修改成功"}

    except Exception as e:
        logger.error(f"❌ 修改失败，全局回滚: {str(e)}")
        db.rollback()
        for snap in reversed(ranger_snapshots):
            try:
                if 'original_json' in snap: client.update_policy(snap['policy_id'], snap['original_json'])
                elif 'created_id' in snap: client.delete_policy(snap['created_id'])
            except Exception as ex:
                logger.error(f"回滚补偿失败: {ex}")
        return {"code": 500, "msg": f"修改失败已回滚: {str(e)}"}


# ==================== 启用/禁用策略 ====================

def toggle_policy_status(req: "PolicyToggleRequest", db: Session):
    from app.schemas.policy import PolicyToggleRequest

    try:
        cluster_conf = get_cluster_dict(db, req.cluster_name)
        ranger_config = cluster_conf['ranger']
    except Exception as e:
        return {"code": 500, "msg": f"集群配置加载失败: {str(e)}"}

    client = RangerClient(
        base_urls=ranger_config['base_urls'], username=ranger_config['username'],
        password=ranger_config['password'], verify_ssl=False
    )

    success_count = 0
    failed = []
    if req.policy_type == 'hbase':
        main_service = ranger_config['hbase_service_name']
    elif req.policy_type == 'hdfs':
        main_service = ranger_config['hdfs_service_name']
    else:
        main_service = ranger_config['hive_service_name']

    for p_name in req.policy_names:
        main_policy = client.get_policy_by_name(main_service, p_name)
        if not main_policy:
            failed.append(f"{p_name}: Ranger 中不存在该策略")
            continue

        hdfs_policy = client.get_policy_by_name(ranger_config['hdfs_service_name'], p_name) if req.policy_type == 'hive' else None

        try:
            main_policy['isEnabled'] = req.enable
            if not client.update_policy(main_policy['id'], main_policy):
                raise Exception(f"更新主策略失败")

            if hdfs_policy:
                hdfs_policy['isEnabled'] = req.enable
                client.update_policy(hdfs_policy['id'], hdfs_policy)

            db_policy = db.query(Policy).filter(
                Policy.cluster_name == req.cluster_name,
                Policy.policy_name == p_name
            ).first()
            if db_policy:
                db_policy.is_enabled = '1' if req.enable else '0'

            success_count += 1
        except Exception as e:
            failed.append(f"{p_name}: {str(e)}")

    try:
        db.commit()
    except Exception as e:
        db.rollback()
        return {"code": 500, "msg": f"数据库提交失败: {str(e)}"}

    msg = f"操作完成。成功 {success_count} 个，失败 {len(failed)} 个。"
    if failed:
        return {"code": 400, "msg": msg, "data": {"failed": failed}}
    return {"code": 200, "msg": msg}


# ==================== 用户/组列表（带 Redis 缓存） ====================

def get_cluster_ranger_identities(cluster_name: str, identity_type: str, db: Session):
    cache_key = get_ranger_users_cache_key(cluster_name) if identity_type == 'users' else get_ranger_groups_cache_key(cluster_name)

    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached: return json.loads(cached)
        except Exception as e:
            logger.warning(f"读取 Redis 缓存失败: {e}")

    try:
        cluster_conf = get_cluster_dict(db, cluster_name)
        ranger_config = cluster_conf['ranger']
        client = RangerClient(base_urls=ranger_config['base_urls'], username=ranger_config['username'], password=ranger_config['password'], verify_ssl=False)

        if identity_type == 'users': items = client.get_all_users()
        else: items = client.get_all_groups()

        items.sort()

        if redis_client and items:
            redis_client.setex(cache_key, TTL, json.dumps(items))

        return items
    except Exception as e:
        logger.error(f"获取集群 {cluster_name} {identity_type} 失败: {e}")
        return []


# ==================== 供前端调用的资源列表获取 ====================

def get_cluster_hive_dbs(cluster_name: str, db: Session):
    try:
        cluster_conf = get_cluster_dict(db, cluster_name)
        return fetch_hive_databases(cluster_name, cluster_conf['hive'])
    except Exception as e:
        logger.error(f"获取 Hive 数据库失败: {e}")
        return []

def get_cluster_hive_tables(cluster_name: str, db_name: str, db: Session):
    try:
        cluster_conf = get_cluster_dict(db, cluster_name)
        return fetch_hive_tables(cluster_name, cluster_conf['hive'], db_name)
    except Exception as e:
        logger.error(f"获取 Hive 表失败: {e}")
        return []

def get_cluster_hbase_namespaces(cluster_name: str, db: Session):
    try:
        cluster_conf = get_cluster_dict(db, cluster_name)
        hbase_conf = cluster_conf['hbase']
        return fetch_hbase_namespaces(
            cluster_name, hbase_conf['rest_urls'],
            hbase_kerberos_principal=hbase_conf['kerberos_principal'],
            hbase_kerberos_keytab=hbase_conf['kerberos_keytab']
        )
    except Exception as e:
        logger.error(f"获取 HBase Namespace 失败: {e}")
        return ["default"]

def get_cluster_hbase_tables(cluster_name: str, namespace: str, db: Session):
    try:
        cluster_conf = get_cluster_dict(db, cluster_name)
        hbase_conf = cluster_conf['hbase']
        return fetch_hbase_tables(
            cluster_name, hbase_conf['rest_urls'], namespace,
            hbase_kerberos_principal=hbase_conf['kerberos_principal'],
            hbase_kerberos_keytab=hbase_conf['kerberos_keytab']
        )
    except Exception as e:
        logger.error(f"获取 HBase 表失败: {e}")
        return []