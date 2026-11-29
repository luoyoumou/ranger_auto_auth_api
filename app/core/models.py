from sqlalchemy import Column, Integer, String, Boolean, DateTime, BigInteger, ForeignKeyConstraint, Text, Table, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
from app.core.database import Base

user_roles = Table('user_roles', Base.metadata,
    Column('user_id', BigInteger, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
    Column('role_id', BigInteger, ForeignKey('roles.id', ondelete='CASCADE'), primary_key=True)
)
role_permissions = Table('role_permissions', Base.metadata,
    Column('role_id', BigInteger, ForeignKey('roles.id', ondelete='CASCADE'), primary_key=True),
    Column('permission_id', BigInteger, ForeignKey('permissions.id', ondelete='CASCADE'), primary_key=True)
)

class Permission(Base):
    __tablename__ = "permissions"
    id = Column(BigInteger, primary_key=True, index=True)
    permission_code = Column(String(100), unique=True, nullable=False)
    description = Column(String(255))
    created_at = Column(DateTime(timezone=True), default=datetime.now)
    updated_at = Column(DateTime(timezone=True), default=datetime.now, onupdate=datetime.now)

class Role(Base):
    __tablename__ = "roles"
    id = Column(BigInteger, primary_key=True, index=True)
    role_name = Column(String(50), unique=True, nullable=False)
    description = Column(String(255))
    created_at = Column(DateTime(timezone=True), default=datetime.now)
    updated_at = Column(DateTime(timezone=True), default=datetime.now, onupdate=datetime.now)
    permissions = relationship("Permission", secondary=role_permissions, backref="roles")

class User(Base):
    __tablename__ = "users"
    id = Column(BigInteger, primary_key=True, index=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=datetime.now)
    updated_at = Column(DateTime(timezone=True), default=datetime.now, onupdate=datetime.now)
    roles = relationship("Role", secondary=user_roles, backref="users")

class ClusterConfig(Base):
    __tablename__ = "clusters"
    id = Column(BigInteger, primary_key=True, index=True)
    cluster_name = Column(String(50), unique=True, nullable=False)
    ranger_base_url = Column(String(255), nullable=False)
    ranger_username = Column(String(50), nullable=False)
    ranger_password = Column(String(255), nullable=False)
    hive_service_name = Column(String(50), nullable=False)
    hdfs_service_name = Column(String(50), nullable=False)
    hbase_service_name = Column(String(50), nullable=False)
    hdfs_default_fs = Column(String(100))

    # ===== HDFS =====
    hdfs_webhdfs_hosts = Column(String(200), nullable=True)
    hdfs_webhdfs_port = Column(Integer, nullable=True)
    hdfs_kerberos_enabled = Column(Boolean, default=False, nullable=False)
    hdfs_kerberos_principal = Column(String(200), nullable=True)
    hdfs_kerberos_keytab = Column(String(500), nullable=True)
    hdfs_kerberos_krb5_conf = Column(String(500), nullable=True)

    # ===== HBase REST =====
    hbase_kerberos_enabled = Column(Boolean, default=False, nullable=False)
    hbase_kerberos_principal = Column(String(200), nullable=True)
    hbase_kerberos_keytab = Column(String(500), nullable=True)
    hbase_kerberos_krb5_conf = Column(String(500), nullable=True)

    hive_db_type = Column(String(20))
    hive_db_host = Column(String(100))
    hive_db_port = Column(Integer)
    hive_db_name = Column(String(50))
    hive_db_user = Column(String(50))
    hive_db_password = Column(String(255))
    hbase_rest_urls = Column(String(200), nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.now)
    updated_at = Column(DateTime(timezone=True), default=datetime.now, onupdate=datetime.now)

class Policy(Base):
    __tablename__ = "policies"
    cluster_name = Column(String(50), primary_key=True)
    policy_id = Column(BigInteger, primary_key=True)
    policy_type = Column(String(20), nullable=False)
    policy_name = Column(String(255), nullable=False)
    db_or_url = Column(String(500), nullable=False)
    hbase_cf = Column(String(100), nullable=True)
    resource_column = Column(String(255), nullable=True, default="*")
    hdfs_location = Column(String(500), nullable=True)
    deny_all_other_access = Column(String(10), default='0')
    is_enabled = Column(String(10), default='1')
    created_at = Column(DateTime(timezone=True), default=datetime.now)
    updated_at = Column(DateTime(timezone=True), default=datetime.now, onupdate=datetime.now)
    items = relationship("PolicyItem", back_populates="policy", cascade="all, delete-orphan")

class PolicyItem(Base):
    __tablename__ = "policy_items"
    id = Column(BigInteger, primary_key=True, index=True)
    cluster_name = Column(String(50), nullable=False)
    policy_id = Column(BigInteger, nullable=False)
    item_type = Column(String(20), nullable=False)
    user_name = Column(String(512), nullable=True)
    group_name = Column(String(512), nullable=True)
    permissions = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.now)
    updated_at = Column(DateTime(timezone=True), default=datetime.now, onupdate=datetime.now)
    policy = relationship("Policy", back_populates="items")
    __table_args__ = (
        ForeignKeyConstraint(['cluster_name', 'policy_id'], ['policies.cluster_name', 'policies.policy_id'], ondelete='CASCADE'),
    )