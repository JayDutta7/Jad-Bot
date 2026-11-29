"""Redirect to tests/test_desktop.py for backward compatibility."""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tests.test_desktop import *

if __name__ == "__main__":
    unittest.main()
