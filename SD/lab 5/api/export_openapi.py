"""Generate openapi.yaml and openapi.json from the FastAPI source definitions."""

import json
from pathlib import Path

import yaml
from main import app


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    spec = app.openapi()

    json_path = out_dir / "openapi.json"
    json_path.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    yaml_path = out_dir / "openapi.yaml"
    yaml_path.write_text(
        yaml.safe_dump(spec, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

    print(f"Generated {yaml_path} and {json_path}")
    print(f"Paths: {list(spec['paths'].keys())}")
    print(f"Schemas: {list(spec['components']['schemas'].keys())}")


if __name__ == "__main__":
    main()
