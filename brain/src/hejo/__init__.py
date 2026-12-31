"""해조 브레인."""
import os

__version__ = "0.3.0-beta11"


def _inherit_environment(env):
    """모듈이 설정을 읽기 전에 한 번만 적용한다. 새 값이 빈 문자열이어도 우선한다."""
    prefix = "OPENSKYDIVE_"
    for key, value in list(env.items()):
        if key.startswith(prefix):
            env.setdefault("HEJO_" + key[len(prefix):], value)


_inherit_environment(os.environ)
