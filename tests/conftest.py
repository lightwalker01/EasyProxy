import os
import sys
import tempfile

os.environ["CONFIG_DIR"] = tempfile.mkdtemp(prefix="easyproxy-test-")
os.environ["API_PASSWORD"] = "test-api"
os.environ["ADMIN_PASSWORD"] = "test-admin"
os.environ.pop("ALLOW_PRIVATE_NETWORKS", None)
os.environ.pop("ALLOWED_PRIVATE_HOSTS", None)
os.environ.pop("TRUSTED_PROXIES", None)
# Le prove restano in locale: nessun proxy di sistema.
for _name in ("http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_name, None)
    os.environ.pop(_name.upper(), None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
