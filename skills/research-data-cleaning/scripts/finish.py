"""Check a case-specific draft against the original top-level contract and verified audit."""
import argparse
from pathlib import Path

from clean import load, require, save, verify


def required(contract):
    if isinstance(contract, list):
        keys = [item.get("name") if isinstance(item, dict) else item for item in contract]
    elif isinstance(contract, dict):
        if "properties" in contract:
            keys = list(contract["properties"])
        elif "required_fields" in contract:
            return required(contract["required_fields"])
        elif isinstance(contract.get("required"), list):
            return required(contract["required"])
        elif isinstance(contract.get("fields"), (dict, list)):
            return required(contract["fields"])
        else:
            keys = list(contract)
    else:
        raise ValueError("read contract manually and adapt validator")
    require(keys and all(isinstance(k, str) and k for k in keys), "ambiguous contract")
    return set(keys)


def finish(case_path, draft_path, audit):
    case, draft = load(case_path), load(draft_path)
    require(case["case_id"] == draft["case_id"], "wrong case_id")
    missing = required(case["output_contract"]) - draft.keys()
    require(not missing, f"missing contract fields {sorted(missing)}")
    summary = verify(audit)
    require(draft.get("status") and draft.get("sources"), "missing status/sources")
    require("uncertainty" in draft and "change_records" in draft, "missing audit fields")
    require(draft["change_records"] == audit.name + "/clean.csv", "wrong ledger path")
    require(draft["quality"] == summary, "quality mismatch")
    if summary["status"] == "partial":
        require(draft["status"] == "partial" and draft["uncertainty"], "explain partial result")
    temp = audit.parent / "result.json.tmp"
    save(temp, draft)
    require(load(temp) == draft, "JSON round trip failed")
    temp.replace(audit.parent / "result.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("case", "draft", "audit"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    finish(args.case, args.draft, args.audit)
