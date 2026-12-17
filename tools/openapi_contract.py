"""Loading and validating the maintained OpenAPI 3.1 contract."""

from pathlib import Path

from openapi_schema_validator import OAS31Validator
from openapi_spec_validator import OpenAPIV31SpecValidator, validate
from openapi_spec_validator.readers import read_from_filename


OPENAPI_PATH = Path(__file__).resolve().parents[1] / "docs" / "api" / "openapi.yaml"


def load_openapi_document():
    """Parse and validate the checked-in OpenAPI 3.1 document."""
    document, _ = read_from_filename(str(OPENAPI_PATH))
    if document.get("openapi") != "3.1.0":
        raise ValueError(f"Expected OpenAPI 3.1.0, got {document.get('openapi')!r}")
    validate(document, cls=OpenAPIV31SpecValidator)
    return document


def resolve_local_refs(value, document):
    """Resolve local component refs for schema-instance validation."""
    if isinstance(value, list):
        return [resolve_local_refs(item, document) for item in value]
    if not isinstance(value, dict):
        return value

    resolved = {}
    reference = value.get("$ref")
    if reference is not None:
        if not reference.startswith("#/"):
            raise ValueError(f"Only local OpenAPI references are allowed in response schemas: {reference}")
        target = document
        for segment in reference[2:].split("/"):
            target = target[segment.replace("~1", "/").replace("~0", "~")]
        resolved.update(resolve_local_refs(target, document))
    resolved.update({key: resolve_local_refs(item, document)
                     for key, item in value.items() if key != "$ref"})
    return resolved


def validate_response(instance, schema, document):
    """Validate one observed JSON body against a resolved OpenAPI Schema Object."""
    OAS31Validator(resolve_local_refs(schema, document)).validate(instance)


def validate_schema_file():
    """CLI-compatible validation entrypoint."""
    load_openapi_document()


if __name__ == "__main__":
    validate_schema_file()
    print(f"Valid OpenAPI 3.1 contract: {OPENAPI_PATH}")
