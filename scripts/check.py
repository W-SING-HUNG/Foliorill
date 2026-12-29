"""Run the self-hosted functional tests with an isolated data directory."""
from pathlib import Path
import sys
import tempfile
import unittest
import os

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
with tempfile.TemporaryDirectory() as data:
    os.environ.update(FOLIORILL_DATA=data, FOLIORILL_VERIFY_EMAIL='0', FOLIORILL_SECURE_COOKIES='0', FOLIORILL_PUBLIC_ORIGIN='')
    tests=unittest.TestSuite()
    tests.addTests(unittest.TestLoader().discover(str(ROOT/'tests'), pattern='test_*.py'))
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful())
