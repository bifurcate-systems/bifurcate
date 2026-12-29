set -euo pipefail
python3 -m pip install pytest '.[test]'
python3 -m pytest -q tests
