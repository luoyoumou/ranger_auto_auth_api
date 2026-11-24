def build_policy_name(policy_type, db_or_url, validated_suffix=None, hbase_cf="*"):
    """
    根据 policy_type 生成 policy_name。
    - hive   -> 使用 '.' 分隔 (hi_db.table)
    - delta  -> 使用 '.' 分隔 (dl_path_table)
    - hbase  -> 使用 '-' 分隔 (hb_namespace-table-cf)，避免表名自带 '.' 导致解析混乱
    """
    if policy_type == 'hive':
        return f"hi_{db_or_url.lower()}"
        
    elif policy_type == 'delta':
        return f"dl_{validated_suffix.lower()}"
        
    elif policy_type == 'hbase':
        lower_name = db_or_url.lower()
        if ":" in lower_name: ns, tb = lower_name.split(":", 1)
        else: ns, tb = "default", lower_name
        
        if tb == "*":
            base_name = f"hb_{ns}"
        else:
            base_name = f"hb_{ns}-{tb}"
        
        if hbase_cf and hbase_cf != "*":
            return f"{base_name}-{hbase_cf.lower()}"
            
        return base_name
    else:
        raise ValueError(f"未知的 policy_type: {policy_type}")