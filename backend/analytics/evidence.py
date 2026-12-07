import hashlib
import json

REGISTRY: dict[str, dict] = {}


def register(tool, args, files, rows, filters, result, entities):
    evidence = {
        "tool": tool,
        "args": args,
        "source": {"files": list(files), "rows": rows, "filters": filters},
        "result": result,
        "entities": entities,
    }
    content = json.dumps(evidence, sort_keys=True, ensure_ascii=False, allow_nan=False)
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:8]
    evidence_id = f"E-{tool}-{digest}"
    return REGISTRY.setdefault(evidence_id, {"evidence_id": evidence_id, **evidence})
