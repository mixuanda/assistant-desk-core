"""Validate the fixed Linear operations against an offline copy of the SDK schema."""

import argparse
import ast
from pathlib import Path

from graphql import GraphQLError, build_schema, parse, validate


def operations():
    module = Path(__file__).resolve().parents[1] / "adc/adapters/collaboration.py"
    tree = ast.parse(module.read_text(), filename=str(module))
    adapter = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Linear")
    for node in ast.walk(adapter):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "gql"
        ):
            # Reject dynamic queries. Values belong in GraphQL variables.
            if (
                not node.args
                or not isinstance(node.args[0], ast.Constant)
                or not isinstance(node.args[0].value, str)
            ):
                raise ValueError(f"Line {node.lineno} needs a fixed GraphQL document")
            yield node.lineno, node.args[0].value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schema", type=Path, help="Path to a trusted Linear SDK schema.graphql")
    schema = build_schema(parser.parse_args().schema.read_text(), assume_valid_sdl=True)
    docs = list(operations())
    if not docs:
        raise SystemExit("No Linear documents found")
    errors = []
    for number, query in docs:
        try:
            issues = validate(schema, parse(query))
        except GraphQLError as exc:
            issues = [exc]
        errors.extend(f"Line {number} · {issue.message}" for issue in issues)
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Validated {len(docs)} Linear documents against the supplied schema.")


if __name__ == "__main__":
    main()
