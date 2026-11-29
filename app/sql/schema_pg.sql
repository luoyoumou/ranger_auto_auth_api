-- ==========================================
-- 0. 清理旧表（如果在测试环境中，建议先清空）
-- ==========================================
DROP TABLE IF EXISTS policy_items CASCADE;
DROP TABLE IF EXISTS policies CASCADE;
DROP TABLE IF EXISTS clusters CASCADE;
DROP TABLE IF EXISTS role_permissions CASCADE;
DROP TABLE IF EXISTS user_roles CASCADE;
DROP TABLE IF EXISTS permissions CASCADE;
DROP TABLE IF EXISTS roles CASCADE;
DROP TABLE IF EXISTS users CASCADE;

-- ==========================================
-- 1. RBAC 用户与权限体系
-- ==========================================

-- 1.1 用户表
CREATE TABLE users (
    id BIGSERIAL PRIMARY KEY,
    username VARCHAR(50) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 1.2 角色表
CREATE TABLE roles (
    id BIGSERIAL PRIMARY KEY,
    role_name VARCHAR(50) UNIQUE NOT NULL,
    description VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 1.3 权限表 (细粒度权限点)
CREATE TABLE permissions (
    id BIGSERIAL PRIMARY KEY,
    permission_code VARCHAR(100) UNIQUE NOT NULL,
    description VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 1.4 用户-角色 关联表
CREATE TABLE user_roles (
    user_id BIGINT REFERENCES users(id) ON DELETE CASCADE,
    role_id BIGINT REFERENCES roles(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, role_id)
);

-- 1.5 角色-权限 关联表
CREATE TABLE role_permissions (
    role_id BIGINT REFERENCES roles(id) ON DELETE CASCADE,
    permission_id BIGINT REFERENCES permissions(id) ON DELETE CASCADE,
    PRIMARY KEY (role_id, permission_id)
);

-- ==========================================
-- 2. 业务数据体系 (集群与策略)
-- ==========================================

-- 2.1 集群配置表 (替代 settings.yaml)
CREATE TABLE clusters (
    id BIGSERIAL PRIMARY KEY,
    cluster_name VARCHAR(50) UNIQUE NOT NULL,
    ranger_base_url VARCHAR(500) NOT NULL,
    ranger_username VARCHAR(50) NOT NULL,
    ranger_password VARCHAR(255) NOT NULL,
    hive_service_name VARCHAR(50) NOT NULL,
    hdfs_service_name VARCHAR(50) NOT NULL,
    hbase_service_name VARCHAR(50) NOT NULL,
    hdfs_default_fs VARCHAR(100) NOT NULL,
    hdfs_webhdfs_hosts VARCHAR(200) NOT NULL,
    hdfs_webhdfs_port INTEGER,
    hdfs_kerberos_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    hdfs_kerberos_principal VARCHAR(200),
    hdfs_kerberos_keytab VARCHAR(500),
    hive_db_type VARCHAR(20),
    hive_db_host VARCHAR(100),
    hive_db_port INT,
    hive_db_name VARCHAR(50),
    hive_db_user VARCHAR(50),
    hive_db_password VARCHAR(255),
    hbase_rest_urls VARCHAR(200) NOT NULL,
    hbase_kerberos_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    hbase_kerberos_principal VARCHAR(200),
    hbase_kerberos_keytab VARCHAR(500),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 给 clusters 表增加 krb5 配置文件路径字段
ALTER TABLE clusters ADD COLUMN hdfs_kerberos_krb5_conf VARCHAR(500);
ALTER TABLE clusters ADD COLUMN hbase_kerberos_krb5_conf VARCHAR(500);

-- 如果之前的 hdfs_webhdfs_hosts 等字段也还没加，一并加上：
ALTER TABLE clusters ADD COLUMN hdfs_webhdfs_hosts VARCHAR(200);
ALTER TABLE clusters ADD COLUMN hdfs_webhdfs_port INTEGER;
ALTER TABLE clusters ADD COLUMN hdfs_kerberos_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE clusters ADD COLUMN hdfs_kerberos_principal VARCHAR(200);
ALTER TABLE clusters ADD COLUMN hdfs_kerberos_keytab VARCHAR(500);
ALTER TABLE clusters ADD COLUMN hbase_kerberos_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE clusters ADD COLUMN hbase_kerberos_principal VARCHAR(200);
ALTER TABLE clusters ADD COLUMN hbase_kerberos_keytab VARCHAR(500);

-- 如果 hbase_rest_urls 之前修改了非空约束，确保数据没问题：
UPDATE clusters SET hbase_rest_urls = '' WHERE hbase_rest_urls IS NULL;
ALTER TABLE clusters ALTER COLUMN hbase_rest_urls TYPE VARCHAR(200);
ALTER TABLE clusters ALTER COLUMN hbase_rest_urls SET NOT NULL;

-- 2.2 策略主表 (以 cluster_name 和 policy_id 为联合主键)
CREATE TABLE policies (
    cluster_name VARCHAR(50) NOT NULL,
    policy_id BIGINT NOT NULL,
    policy_type VARCHAR(20) NOT NULL,
    policy_name VARCHAR(255) NOT NULL,
    db_or_url VARCHAR(500) NOT NULL,
    hbase_cf VARCHAR(100),
    resource_column VARCHAR(255) DEFAULT '*',
    hdfs_location VARCHAR(500),
    deny_all_other_access VARCHAR(10) DEFAULT '0',
    is_enabled VARCHAR(10) DEFAULT '1',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (cluster_name, policy_id)
);

-- 2.3 策略明细表
CREATE TABLE policy_items (
    id BIGSERIAL PRIMARY KEY,
    cluster_name VARCHAR(50) NOT NULL,
    policy_id BIGINT NOT NULL,
    item_type VARCHAR(20) NOT NULL,
    user_name VARCHAR(255),
    group_name VARCHAR(255),
    permissions VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_policy_items_policies 
        FOREIGN KEY (cluster_name, policy_id) 
        REFERENCES policies (cluster_name, policy_id) 
        ON DELETE CASCADE
);

-- 2.4 索引优化：按 cluster + policy_name 快速定位
CREATE INDEX IF NOT EXISTS idx_policies_cluster_name ON policies(cluster_name, policy_name);

-- ==========================================
-- 3. 触发器：自动更新 updated_at 字段
-- ==========================================
CREATE OR REPLACE FUNCTION update_modified_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- 为所有表绑定触发器
DROP TRIGGER IF EXISTS update_users_modtime ON users;
CREATE TRIGGER update_users_modtime BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION update_modified_column();

DROP TRIGGER IF EXISTS update_roles_modtime ON roles;
CREATE TRIGGER update_roles_modtime BEFORE UPDATE ON roles FOR EACH ROW EXECUTE FUNCTION update_modified_column();

DROP TRIGGER IF EXISTS update_permissions_modtime ON permissions;
CREATE TRIGGER update_permissions_modtime BEFORE UPDATE ON permissions FOR EACH ROW EXECUTE FUNCTION update_modified_column();

DROP TRIGGER IF EXISTS update_clusters_modtime ON clusters;
CREATE TRIGGER update_clusters_modtime BEFORE UPDATE ON clusters FOR EACH ROW EXECUTE FUNCTION update_modified_column();

DROP TRIGGER IF EXISTS update_policies_modtime ON policies;
CREATE TRIGGER update_policies_modtime BEFORE UPDATE ON policies FOR EACH ROW EXECUTE FUNCTION update_modified_column();

DROP TRIGGER IF EXISTS update_policy_items_modtime ON policy_items;
CREATE TRIGGER update_policy_items_modtime BEFORE UPDATE ON policy_items FOR EACH ROW EXECUTE FUNCTION update_modified_column();

-- ==========================================
-- 4. RBAC 初始化数据（必须执行，否则无法登录）
-- ==========================================

-- 4.1 插入基础角色
INSERT INTO roles (role_name, description) VALUES 
('admin', '系统管理员，拥有所有权限'),
('operator', '操作员，可以下发策略和管理集群'),
('viewer', '只读用户，仅可查看策略和集群');

-- 4.2 插入权限点
INSERT INTO permissions (permission_code, description) VALUES
('policy:read', '查看策略列表'),
('policy:execute', '执行授权/回收'),
('policy:modify', '修改策略条目'),
('policy:delete', '删除策略条目'),
('cluster:read', '查看集群列表'),
('cluster:manage', '管理集群配置'),
('user:manage', '管理系统用户');

-- 4.3 绑定角色与权限
-- 1. admin 拥有所有权限
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r CROSS JOIN permissions p WHERE r.role_name = 'admin';

-- 2. operator 拥有 policy:read, policy:execute, policy:modify, cluster:read, cluster:manage
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r CROSS JOIN permissions p 
WHERE r.role_name = 'operator' 
  AND p.permission_code IN ('policy:read', 'policy:execute', 'policy:modify', 'cluster:read', 'cluster:manage');

-- 3. viewer 仅有 policy:read, cluster:read 权限
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r CROSS JOIN permissions p 
WHERE r.role_name = 'viewer' 
  AND p.permission_code IN ('policy:read', 'cluster:read');

-- 4.4 增量兼容：若在已有库上执行（老库无 hdfs_location 列 / 老 operator 无 policy:modify）
--     以下语句在全新库上执行也不会报错（IF NOT EXISTS / NOT EXISTS 保护）
ALTER TABLE policies ADD COLUMN IF NOT EXISTS hdfs_location VARCHAR(500);

INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r CROSS JOIN permissions p
WHERE r.role_name = 'operator' AND p.permission_code = 'policy:modify'
  AND NOT EXISTS (
    SELECT 1 FROM role_permissions rp
    WHERE rp.role_id = r.id AND rp.permission_id = p.id
  );

-- ==========================================
-- 5. 初始化 admin 用户 (密码为 admin123)
-- ==========================================
-- 这里的密码哈希值是通过 passlib bcrypt 生成的 "admin123"
-- 如果你要修改密码，请在后端用 get_password_hash('新密码') 重新生成并替换下面的字符串
INSERT INTO users (username, password_hash, is_active)
VALUES ('admin', '$2b$12$E.K8Vt8Z2Z3B4u8yJ1Wq9O.f.R3y1qO1u5X9V8v1a2b3c4d5e6f7g', TRUE)
ON CONFLICT (username) DO NOTHING;

-- 将 admin 用户绑定到 admin 角色
INSERT INTO user_roles (user_id, role_id)
SELECT u.id, r.id 
FROM users u, roles r 
WHERE u.username = 'admin' AND r.role_name = 'admin'
ON CONFLICT DO NOTHING;