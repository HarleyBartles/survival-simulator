"""Validate the repository's checked-in OpenAPI 3.1 document for CI."""

import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.openapi_contract import OPENAPI_PATH, validate_schema_file


def main():
    validate_schema_file()
    print(f"OpenAPI 3.1 contract is valid: {OPENAPI_PATH}")


if __name__ == "__main__":
    main()
