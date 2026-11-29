import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KEYTAB_ROOT = os.path.join(BASE_DIR, "config")


def resolve_path(rel_or_abs_path: str) -> str:
    if not rel_or_abs_path:
        return rel_or_abs_path
    if os.path.isabs(rel_or_abs_path):
        return rel_or_abs_path
    return os.path.join(BASE_DIR, rel_or_abs_path)


def keytab_dir(cluster_name: str, service: str) -> str:
    return os.path.join(KEYTAB_ROOT, cluster_name, "keytabs", service)