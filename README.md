# 1. 创建 ranger 数据库、用户 # 在 pg 集群任一节点执行
```

su - postgres
psql -Upostgres -hlocalhost -p5000 -t
CREATE USER rangerpm WITH PASSWORD 'rangerpm456';
CREATE DATABASE rangerpmdb 
WITH
  OWNER rangerpm
  ENCODING = 'UTF8'
  TEMPLATE = template0;

```

# 2. 测试
## 2.1 
```
python run.py


SELECT policy_text FROM x_policy WHERE id = 49

```

# 3. 策略相关接口说明
```
# 1. /execute
批量执行策略权限的给予与撤销；

# 2. /records
查询策略记录

# 3. /copy
策略拷贝: 执行拷贝之前必须先检验 Ranger 里的 Policy 与 项目 PG 数据库里的完全一致；

# 4. /refresh
策略刷新：即从 Ranger同步最新的策略信息到项目PG数据库，执行刷新之前先判断项目PG数据库中的权限及权限涉及的对象是否完全一致，如果完全一致则无需刷新；

# 5. /delete
删除策略

# 6. modify
策略修改，策略涉及的对象，只能显示，不能修改。可以修改的是4组权限及相关用户& 用户组等信息；

注意：1. 所有涉及 hive 策略的修改，都需要考虑同步更新 对应的 hdfs 策略。
2. 所有接口涉及到的判断项目PG数据库中的权限及权限涉及的对象是否完全一致，如果完全一致则无需刷新；现在策略涉及到的对象没有判断；


```

# 4. hbase api test
```
[root@hdp-master02 ~]# curl -v http://hdp-master01.wanfeng169.com:8090/namespaces/MYTEST/tables
* About to connect() to hdp-master01.wanfeng169.com port 8090 (#0)
*   Trying 192.168.1.131...
* Connected to hdp-master01.wanfeng169.com (192.168.1.131) port 8090 (#0)
> GET /namespaces/MYTEST/tables HTTP/1.1
> User-Agent: curl/7.29.0
> Host: hdp-master01.wanfeng169.com:8090
> Accept: */*
> 
< HTTP/1.1 200 OK
< Content-Type: text/plain
< Content-Length: 28
< 
CN_POPULATION
US_POPULATION
* Connection #0 to host hdp-master01.wanfeng169.com left intact

curl -v -H "Accept: application/json" http://hdp-master01.wanfeng169.com:8090/namespaces/MYTEST/tables

```

# 5. 判断 Policy 是否需要刷新的逻辑还是不正确
```
应该是：
1. 相关 Policy 涉及到的对象没有改变（即数据库中与Ranger 中完全一致）；
2. 4组权限集合及其对应的 用户集合 & 用户组集合完全一致；

这个时候才不需要刷新。否则：需要刷新；

```

# 6. 这个拷贝功能我希望与修改功能类似，但界面多了一个“源” & “目标” 对象（可多选，即生成多个权限一致但对象不一样的policy），而且目标对象在选择的时候不能与源对象完全一致。页面就可以校验。
同理：拷贝之前需要判断 "源" Policy 已经是最新状态（即无需刷新）
即如果是 HBase，有源的 "HBase Namespace" & "HBase Table"(对应当前的拷贝对象的值，不能更改); 也有目标的 "HBase Namespace" & "HBase Table"（需要更改，不能跟源对应的完全一致）
所以：这个估计对应的接口都需要更改，而且在 拷贝的同时，对应的各种权限还能修改。这个需要很灵活。
拷贝的时候，目标 Policy 必须是新生成的，任意一个已经存在的相关 Policy ，将导致整个 拷贝操作失败。

# 7. Bug 修复
```
"新增 Ranger 授权" 界面，
如果是 "HBase" 授权类型，其 "HBase Namespace" 下拉菜单的内容应该随着 "集群" 的不同而不同（这个还有问题）；
如果是 "Hive" 授权类型，其 "Hive Database" 下拉菜单的内容应该随着 "集群" 的不同而不同（这个已经是OK的）；
现在怀疑问题出在 Redis 缓存 cache_manager.py 中的 get_hbase_cache_key 函数应该要带一个 cluster_name 参数，
其他函数也统一一下：将 cluaster 参数统一修改为 cluster_name；

1. 前端策略名称字段不显示；
2. 明细显示的顺序：集群|类型|资源对象；
3. 这几个栏位之间挨的近一点试试，“只读”的信息放在左边，中间留空，编辑的按钮在右边“；
   然后这里的这个策略明细，可以不要了，直接显示出明细表格；

```

git config --global http.proxy http://127.0.0.1:10808
git config --global https.proxy http://127.0.0.1:10808

现在需要将 delta 相关代码去掉，或者说将 delta 部分实现替换为 hdfs，也同样支持多个 hdfs 路径一次性授权，但也是类似 hive, 对应一个  hdfs 路径对应生成一个 policy，
其 policy 名 'hd_'+ 取 hdfs 路径的最后3级目录（替换其 '/' 为 '_';如果只是 '/' ,取名为 'root_dir') + '4位随机数'，以防止与之前的 policy 冲突(如果有冲突，先判断其对应对象的路径是否一样：一样：异常退出；不一样，重新生成新的4位随机数给 policy 名称）。遇到报错也需全部回滚；
在生成 policy 之前需判断 hdfs 路径是否存在，不存在即抛出异常，然后回滚。判断路径是否存在不用 hdfs 命令，需要用接口的形式。另外： hdfs 是 kerberos 环境，需提供 kerberos keytab；麻烦仔细规划，并先给出完整的后端代码。

我希望 hdfs & hbase 的 kerberos 配置，有个开关，启用 "kerberos" ，才需要配置 principal & keytab ，两个配置都有测试按钮；麻烦修改相应的后端与前端代码，给出修改后的完整代码：一行也不能少