import os
import sys
import tempfile

os.environ["CONFIG_DIR"] = tempfile.mkdtemp(prefix="easyproxy-test-")
os.environ["API_PASSWORD"] = "test-api"
os.environ["ADMIN_PASSWORD"] = "test-admin"
os.environ.pop("ALLOW_PRIVATE_NETWORKS", None)
os.environ.pop("ALLOWED_PRIVATE_HOSTS", None)
os.environ.pop("TRUSTED_PROXIES", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
