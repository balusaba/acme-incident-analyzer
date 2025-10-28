from .base import BaseAdapter          # abstract interface
from .file_adapter import FileAdapter  # default, offline-friendly
from .splunk_adapter import SplunkAdapter  # optional, requires token + URL
from .k8s_adapter import K8sAdapter        # optional, demo TLS settings

__all__ = ["BaseAdapter", "FileAdapter", "SplunkAdapter", "K8sAdapter"]
