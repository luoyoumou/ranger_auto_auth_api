import logging

logger = logging.getLogger(__name__)

def check_users_and_groups(client, users, groups):
    for user in users:
        if not user: continue
        if not client.check_user_exists(user):
            raise ValueError(f"Ranger 中不存在用户: {user}")
    for group in groups:
        if not group: continue
        if not client.check_group_exists(group):
            raise ValueError(f"Ranger 中不存在用户组: {group}")
    logger.info("Ranger 用户与用户组存在性校验全部通过")