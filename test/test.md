
# 1. 前期准备
## 1.1  安装依赖
```
pip install -r requirements.txt

```

## 1.2 安装 redis (单实例 或 集群)

## 1.3 安装 postgres，并创建数据库用户 & 数据库

## 1.4 执行建表 SQL   sql/schema_pg.sql

## 1.5 配置 config/settings.yaml

# 2. 启动 API 服务
```
python run.py

```

# 3. 测试 RBAC 与用户登录
## 浏览器打开：http://127.0.0.1:8000/docs
## 3.1 登录获取 Token
```
打开浏览器访问: http://127.0.0.1:8000/docs
调接口: POST /api/v1/auth/login
参数: username="admin", password="admin123"
复制返回的 access_token

{
  "username": "admin",
  "password": "admin123"
}

```
### 执行返回结果类似如下：
```
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJhZG1pbiIsImV4cCI6MTc5MzE5NTcyNn0.rEz5GfceaOZvn3NwjqShej-Y-blIRaQKbYPpj496xKA",
  "token_type": "bearer",
  "user_info": {
    "username": "admin",
    "roles": [
      "admin"
    ],
    "permissions": [
      "cluster:manage",
      "cluster:read",
      "policy:execute",
      "policy:delete",
      "policy:read",
      "user:manage",
      "policy:modify"
    ]
  }
}

```

## 3.2 在 Swagger 中授权
### 点击页面右上角的 "Authorize" 按钮，把 Token 粘贴进去。

## 3.3 测试创建集群
```
# 调接口: POST /api/v1/clusters/
# 参数填入您的集群信息，返回 "添加成功"。

# mycluster
{
  "cluster_name": "mycluster",
  "ranger_base_url": "http://ranger.wanfeng169.com:6081",
  "ranger_username": "admin",
  "ranger_password": "Lymranger456",
  "ranger_version": "2.7.0",
  "hive_service_name": "mycluster_hive",
  "hdfs_service_name": "mycluster_hdfs",
  "delta_service_name": "mycluster_hive",
  "hbase_service_name": "mycluster_hbase",
  "hdfs_default_fs": "hdfs://mycluster",
  "hive_db_type": "postgresql",
  "hive_db_host": "192.168.1.120",
  "hive_db_port": 5000,
  "hive_db_name": "hivemeta",
  "hive_db_user": "hivems",
  "hive_db_password": "hivems#123456",
  "hbase_rest_urls": "http://master01.wanfeng169.com:8090,http://master02.wanfeng169.com:8090"
}


# gl_cluster
{
  "cluster_name": "gl_cluster",
  "ranger_base_url": "http://10.172.144.77:6080",
  "ranger_username": "admin",
  "ranger_password": "ranger123456",
  "ranger_version": "1.2.0",
  "hive_service_name": "perspcluster1_hive",
  "hdfs_service_name": "perspcluster1_hadoop",
  "delta_service_name": "perspcluster1_hive",
  "hbase_service_name": "perspcluster1_hbase",
  "hdfs_default_fs": "hdfs://ha",
  "hive_db_type": "mysql",
  "hive_db_host": "10.172.144.79",
  "hive_db_port": 3306,
  "hive_db_name": "hive_1",
  "hive_db_user": "ranger_ro",
  "hive_db_password": "ranger_ro@Foxconn26!",
  "hbase_rest_urls": "http://10.172.144.77:8080,http://10.172.144.75:8080"
}

```

## 3.4 测试下发策略
```
# 调接口: POST /api/v1/policy/execute
# 参数填入您的授权信息，返回 "授权成功"。

{
  "cluster_name": "mycluster",
  "policy_type": "hbase",
  "action": "add",
  "db_or_url": "MYTEST:[US_POPULATION,CN_POPULATION]",
  "hbase_cf": "*",
  "allow_user": "luoyoumou,huangsong,caojian,zhangkaili",
  "allow_group": "g_bigdata",
  "allow_permissions": "rw",
  "exclude_allow_user": "",
  "exclude_allow_group": "",
  "exclude_allow_permissions": "",
  "deny_all_other_access": "0",
  "deny_user": "",
  "deny_group": "g_rec",
  "deny_permissions": "rw",
  "exclude_deny_user": "",
  "exclude_deny_group": "",
  "exclude_deny_permissions": ""
}

```




