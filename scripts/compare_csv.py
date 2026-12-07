"""Compare two date windows of schema-compatible production data without a model."""
from argparse import ArgumentParser
import json
from pathlib import Path

from backend.analytics import data, tools


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--entity-type", choices=("plant", "line", "machine", "sku"), default="line")
    parser.add_argument("--entity-id", required=True)
    parser.add_argument("--kpi", default="units_per_run_hour")
    parser.add_argument("--baseline", nargs=2, required=True, metavar=("START", "END"))
    parser.add_argument("--current", nargs=2, required=True, metavar=("START", "END"))
    args = parser.parse_args()
    data.DATA_DIR = args.data.resolve()

    def make_window(bounds: list[str]) -> dict[str, str]:
        return {"date_from": bounds[0], "date_to": bounds[1]}

    try:
        result = tools.compare_kpi(
            args.entity_type, args.entity_id, args.kpi,
            make_window(args.baseline), make_window(args.current),
        )
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
