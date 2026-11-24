
# Ranger policy 主要有两种：
# 1. Delta Lake
```
# 1. 数据库级别的 policy 的名称为 d1_{db_name} 为准；
# 2. 表级别的 policy 的名称为 d1_{db_name}.{tb_name} 为准；
# 3. 都是 url 类型的 policy 无需在 hdfs 在额外授权；
```
# 2. Hive
```
# 1. 数据库级别的 policy 的名称为 h1_{db_name} 为准；
# 2. 表级别的 policy 的名称为 h1_{db_name}.{tb_name} 为准；
# 3. 都是 database 类型的 policy 需在 hdfs 在额外授权，此时需要首先根据元数据去获取该数据库或表的相关 hdfs 路径；
```
# 3. 所有的 用户的权限形成excel，写 Python 代码传参授权，模板中有如下字段
```
policy_name               -- policy名称，不能为空
db_or_url                 -- 如果hive资源是 Delta Lake ，此处填url；如果是 hive，此处填 ${db_name} 或者 ${db_name}.${tb_name}，注意：如果只有 ${db_name}，那么 hive policy 中的 table 字段填 "*" ,"hive Column" 字段默认填 "*"；
allow_group               -- 允许访问的“用户组”
allow_user                -- 允许访问的“用户”
allow_permissions         -- 允许的权限列表
exclude_allow_group       -- 排除允许访问的“用户组”
exclude_allow_user        -- 排除允许访问的“用户”
exclude_allow_permissions -- 排除允许的权限列表
deny_all_other_access     -- 是否禁止所有其他权限: 1 - 是；0 - 否，该字段为默认为0（即默认为否），如果为1则忽略该行后续所有的 deny & exclude_deny 字段；
deny_group                -- 禁止权限的“用户组”
deny_user                 -- 禁止权限的“用户”
deny_permissions          -- 禁止的权限列表
exclude_deny_group        -- 排除禁止权限的“用户组”
exclude_deny_user         -- 排除禁止权限的“用户”
exclude_deny_permissions  -- 排除禁止的权限列表
```
# 注意1：policy_name & url_database 对对应的所有列可以有多行；
# 注意2：相关permissions字段（即allow_permissions & exclude_allow_permissions & deny_permissions & exclude_deny_permissions 这4个字段）一致和hive 遵循的原则为准。
# "Read" 如果为 "read" 或者 "Read" 在 hive policy 中表示 "select" & "Read" & "update" & "Write"，在 hdfs 中表示 "Read" & "write"，如果是 "all" 则hive & hdfs 中均表示所有权限；

# 4. 举例 如果 需要读取 delta 的 表 的权限，
```
select * from delta.`/apps/spark/delta_lake/delta_silver/project/alb_1h_nophone_sftp_images_consumer_img_parse_detail`
```
# 4. 举例 如计划下的 delta 表 授权 其 policy 名称为：d1_alb_1h_nophone_sftp_images_consumer_img_parse_detail

# 5. 授权之前需要作如下判断
```
# 1. 如果是 Delta Lake 相关 policy，其 db_or_url 字段必须以 "/" 或者 core-site.xml 配置文件中的 fs.defaultFS 参数开头；如果是以 "/" 开头，必须补充 core-site.xml 配置文件中的 fs.defaultFS 参数值；
# 2. 如果是 Delta Lake 相关 policy，需要判断其 hdfs 路径是否存在；是表级别的路径还是数据库级别的路径（即如果表 d1_{db_name}，则表是级别的路径），只存在表才作相应授权；
# 3. 如果是 hive 相关的 policy，其 db_or_url 字段不应该包含 "/" 字符；
# 4. 如果是 hive 相关的 policy，需要判断其 ${db_name} 或者 ${db_name}.${tb_name} 是否在 hive 元数据库中存在，只有存在才作相应授权；
# 5. 如果 policy 存在，且同上判断OK，则更新已经存在的 policy；否则，创建相关 policy；
```
# 6. 常量定义
```
cluster_name=g1_cluster # 集群的名称，脚本需要根据该值去线程 range_policy.xlsx 文件对应名称的 sheet 名
hive_db_host        # hive metadata 主机名
hive_db_name        # hive metadata 数据库名
hive_db_user_name   # hive metadata 数据库登录用户名
hive_db_user_pwd    # hive metadata 数据库登录用户密码
```

# 7. 支持的传参
```
--policy &policy 名称传参，可以一次性传多个policy(权限级别为5)
--user  用户名称传参，可以一次性传多个用户名，以逗号分隔
--group 用户组名称传参，可以一次性传多个用户名，以逗号分隔
```
# 注意：
```
1. 以上三个参数每次只能传其中的一个参数，即如果 --policy 传参，就不应该带 --user & --group 传参了；
2. 如果 --policy 传参，则根据该权限级生成或授权的 json 与已有的权限比对：有变化则更新，无变化，则日志告警提示并退出；
3. 如果 --user 传参，则获取 allow_user & exclude_allow_user & deny_user & exclude_deny_user 这4个字段，遍历是否包含该用户，如果包含，则记录相关 policy 名称，拼接权限json字符串，最后循环判断&更新；
4. 如果 --group 传参，则获取 allow_group & exclude_allow_group & deny_group & exclude_deny_group 这4个字段，遍历是否包含该用户组，如果包含，则记录相关 policy 名称，拼接权限json字符串，最后循环判断&更新；
5. 如果 是 Delta Lake 相关 policy，只需要考虑在 hive 中添加或更新相关 policy；如果是 hive 相关 policy，需要考虑在 hive & hdfs 中均添加或更新相关 policy(两者的policy名称是一致的)，如果只在其一找到相关 policy 名称，则抛出异常（hive & hdfs 两者均没有找到相关 policy，当然就需要创建了）；
```

# ---------------------------------------------------------------
我现在思路变了：
```
1. 不管是 Hive 或者 Delta Lake，都是一个数据库 或者一个表对应一个单独的 Policy；
2. 我需要先根据集群的名称去更新 range_policy.xlsx 文件中不同的 sheet (sheet 名称以集群名称命名)；
3. 但我可以传参如下：
policy_type               -- policy类型，不能为空，两个值之一：hi - hive; dl - Delta Lake;
db_or_url                 -- 如果hive资源是 Delta Lake ，此处填url；如果是 hive，此处填 ${db_name} 或者 ${db_name}.${tb_name}，注意：如果只有 ${db_name}，那么 hive policy 中的 table 字段填 "*" ,"hive Column" 字段默认填 "*"；
allow_group               -- 允许访问的“用户组”
allow_user                -- 允许访问的“用户”
allow_permissions         -- 允许的权限列表
exclude_allow_group       -- 排除允许访问的“用户组”
exclude_allow_user        -- 排除允许访问的“用户”
exclude_allow_permissions -- 排除允许的权限列表
deny_all_other_access     -- 是否禁止所有其他权限: 1 - 是；0 - 否，该字段为默认为0（即默认为否），如果为1则忽略该行后续所有的 deny & exclude_deny 字段；
deny_group                -- 禁止权限的“用户组”
deny_user                 -- 禁止权限的“用户”
deny_permissions          -- 禁止的权限列表
exclude_deny_group        -- 排除禁止权限的“用户组”
exclude_deny_user         -- 排除禁止权限的“用户”
exclude_deny_permissions  -- 排除禁止的权限列表

4. 根据以上传参中的 policy_type & db_or_url 确定 policy_name 值；db_or_url 参数可以一次传多个值，以 ';'（分号）分隔，但这些值必须是同一个 policy_type(即要么全部是 hive 类型，要么全部是 Delta Lake 类型。判断 db_or_url 对应的 policy_type 类型也很简单，只需要判断 db_or_url 参数中是否包含'/'字符，如果包含即为 Delta Lake 类型，否则为 hive 类型；这样的话 policy_name 的前缀就能定下来了(是 hi_ 或者 dl_ )，就能根据 db_or_url 解析分隔后的值去生成对应的 policy_name。如果是Delta Lake 类型，就先判断 hdfs 路径是否存在 _delta_log 子目录，如果存在即为 Delta Lake 表级别路径，即根据 '/' 分隔解析最后两段并以 '.' 拼接，在其前面添加 'dl_' 即为 policy_name 值了。如果是 hive 的话，只需要在分隔后的每个值前面添加 'hi_' 即可了。
5. 根据上面的传参，还需要判断每个用户（allow_user & exclude_allow_user & deny_user & exclude_deny_user）或用户组 (allow_group & exclude_allow_group & deny_group & exclude_deny_group)在Ranger 中是否存在，只要有一个不存在，就异常退出，如果全部合法（用户&用户组在Ranger中均存在；所有 Delta Lake 路径在 hdfs 中均存在；或者所有 Hive 库 或表在 hive 元数据中均存在，即插入或更新 range_policy.xlsx 对应的 sheet(以集群名称命名)，但每次在更新该文件之前，先备份到 bakup 目录中（加个秒级别的时间戳命名，如 range_policy_345333399912.xlsx)
如果存在相同的 policy_name & db_or_url & 授权字段(即 allow_permissions or exclude_allow_permissions or deny_permissions or exclude_deny_permissions )即更新，否则插入；最后还需要根据 policy_name & db_or_url 排序一下，不同的 policy_name 用不同的颜色分隔开，方便查看。
6. 根据上面的更新记录影响的 policy_name，一次性统一更新到 Ranger中（更新逻辑与之前讨论的不变。即：如果是 hive 库或表的话，还需要更新或添加对应的 hdfs policy）。

```

麻烦再次仔细规划，并给出完整的目录 & 完整的代码。传参类似如下：
python ./main.py --cluster gl_cluster --policy_type hi --action add --db_or_url test --allow_group g_bigdata --allow_user luoyoumou --allow_permissions r

python ./main.py --cluster gl_cluster --policy_type hi --action add --db_or_url test --allow_group g_rec --allow_user huangsong --allow_permissions w

python ./main.py --cluster gl_cluster --policy_type hi --action add --db_or_url test --allow_group g_da --allow_user zhangkaili --allow_permissions a

python ./main.py --cluster gl_cluster --policy_type hi --action add --db_or_url test --allow_group g_bigdata --allow_user zhangxiaoyan --allow_permissions a

python ./main.py --cluster gl_cluster --policy_type hi --action remove --db_or_url test --allow_user zhangxiaoyan,zhangkaili --allow_permissions a

python ./main.py --cluster gl_cluster --policy_type hi --action remove --db_or_url test --allow_group g_bigdata --allow_user zhangxiaoyan,zhangkaili --allow_permissions a

python ./main.py --cluster gl_cluster --policy_type hi --action remove --db_or_url test --allow_group g_da --allow_user luoyoumou --allow_permissions a

python ./main.py --cluster mycluster --policy_type hive --action add --db_or_url dws,dwd,ods --allow_group g_da --allow_user luoyoumou --allow_permissions a


## 注意：allow_permissions 除真正的权限值以为还可以传'r','w','rw','sa'，分别表示如下：
r: select & read
w: update & write
rw: select & read & update & write
a: 所有权限值

但是以上值，到 Excel 后，需规范化，即 Excle 中不再有 'r','w','rw','sa'之类的字符；

不对啊：
权限不能每次被全部覆盖呢。应该还需要一个参数：用于标识是“添加权限”，还是“删除权限”。
1. 如果是“添加权限”，就必须与已经存在的权限合并，我的思路是根据每个用户 & 用户组 去合并其权限，最后再根据"权限集合"分组求所含的 "用户" & "用户组"，写回 Ranger，同时更新 Excel，即写 Excel 步骤在其后；
2. 如果是“删除权限”，就根据该"用户"或"用户组"当前的权限与要删除的权限取反，然后同样再根据"权限集合"分组求所含的 "用户" & "用户组"，写回 Ranger，同时更新 Excel，即写 Excel 步骤在其后；
3. 其他逻辑不能变，即：要么全部成功，要么全部失败；
4. 事务的操作除了 Ranger Policy 相关操作外，写回 Postgres 也应该包括在内，形成一个整体；要么全部成功，要么全部失败；

# -----------------------------------------------------------------
现在有更进一步的需求了：
1. 该项目必须有用户登录体系。即“用户管理模块”，包括用户的增/删/改；
2. 有角色体系，主要包括：管理员角色，操作员角色，查看（只读）角色；
3. Ranger 集群管理模块，以前 settings.yaml 中集群的管理各参数配置必须全部保持到数据库中；除了 "add" & "remove" 两个执行逻辑不变外，还应该添加一个 "modify" & "delete" 的执行逻辑，"modify" 是对 policies & policy_items 查询出来的结果可以直接修改；"delete" 是对查询出来的结果可以删除某个条目，即可以根据某个 policy_items 直接修改或删除；麻烦仔细分析并重新合理规划项目结构，并给出完整的代码。
4. 现在还有一个这样的问题：如果我 "remove" 一个 policy 的所有权限， ranger 里面还保留有该空 policy , Postgres 里的 item 表确实也没有记录行（权限一致）。但这样总感觉怪怪的。 如果经过 remove 操作后，Ranger 里面的 policy 为空（4组权限没有任何数据了），那么是不是应该删除该 policy 呢？？？？？？？ -- 暂未考虑
5. 还需要有一个这样的功能：根据 hbase or hive or delta 中的对象名称 或者 policy 名称 去删除对应的 policy (这个对象可能是数据库，也可能是表但必须严谨能解析，且相关的对象存在)，删除失败必须给出提示为啥失败。即：delete 操作：一次可以传多个对象名 或多个 policy 名，但需要封装成事务。
6. 还需实现要有 policy 刷新功能，即将最新的权限信息刷新回 pg 数据库，但刷新前需作个判断：policy 对应的 对象没有变更（必须完全一致）；如果两者完全一致（即4组权限里面的 "权限集合" & 对应的 用户 & 用户组完全一致），则无需刷新，告警提示即可；
7. 还需要实现有 policy 拷贝的功能。即：将已经存在的一个 policy 拷贝权限集合 给同类对象集合（即：如果对应的 policy 是 hbase，那么目标对象也只能是 hbase）。
注意：暂时只支持同集群拷贝；需先刷新源policy，然后拷贝生成新的 policy（注意：需先判断目标对象是否均存在，且目标对象集合对应的新的 policy 集合均不应该存在，如果存在，拷贝失败）



python run.py
http://127.0.0.1:8000/docs

-- 前端调用
// 前端 Vue/React 调用代码
fetch('http://127.0.0.1:8000/api/v1/policy/execute', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
        "cluster": "gl_cluster",
        "policy_type": "hive",
        "action": "add",
        "db_or_url": "test1,test2",
        "allow_group": "g_test",
        "allow_user": "luoyoumou",
        "allow_permissions": "rw"
    })
})
.then(res => res.json())
.then(data => console.log(data));
