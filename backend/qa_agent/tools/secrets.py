"""Stand-in vault: reads secrets from environment variables.

A secret reference such as ``shop-login`` is looked up as ``QA_SECRET_SHOP_LOGIN``.
Replace this class with a real vault client (HashiCorp Vault, AWS Secrets Manager)
without touching the wrapper: it depends only on the ``SecretProvider`` Protocol.
"""

import os
import re


class EnvSecretProvider:
    def __init__(self, prefix: str = "QA_SECRET_") -> None:
        self._prefix = prefix

    def get(self, ref: str) -> str:
        name = self._prefix + re.sub(r"[^A-Za-z0-9]+", "_", ref).upper()
        value = os.environ.get(name)
        if value is None:
            raise KeyError(ref)  # the wrapper turns this into a clean SecretUnavailable
        return value
