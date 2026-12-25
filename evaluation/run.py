"""Run with python -m evaluation.run from the project root."""
import asyncio
import json
from pathlib import Path
from masar_app.app import prepare_opportunity
from masar_app.search_policy import verify_ranked

ROOT = Path(__file__).parent


async def evaluate():
    rows = []
    for case in json.loads((ROOT / "cases.json").read_text(encoding="utf-8")):
        row = {key: case[key] for key in ("id", "group", "expected")}
        if case["group"] == "recovery":
            pattern = case["pattern"]
            records = [{"url": str(i+1), "contact_email": ""} for i in range(len(pattern))]

            async def inspect(rank, email):
                return {"reachable": pattern[int(rank)-1] == "1"}

            for name in ("baseline", "full"):
                kept, trace = await verify_ranked(records, 4, inspect, adaptive=name == "full")
                row[name] = "".join(r["url"] for r, _ in kept)
                row[name+"_checks"] = sum(step["requested"] for step in trace)
        else:
            item = dict(company="Lab", title="AI Intern", location="Amman",
                        url="https://lab.example/intern", confidence_score=90)
            item.update({k:v for k,v in case.items() if k not in row})
            row["baseline"] = row["full"] = prepare_opportunity(item, "open_roles", "Amman", career_level="early") is not None
        rows.append(row)
    return {"cases": len(rows), "matches": {m:sum(r[m]==r["expected"] for r in rows)
            for m in ["baseline", "full"]}, "rows": rows}


if __name__ == "__main__":
    result = asyncio.run(evaluate())
    (ROOT / "results.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print(result["matches"])
    print([r for r in result["rows"] if r["expected"] != r["full"]])
    print({m: sum(r.get(m+"_checks",0) for r in result["rows"]) for m in ("baseline","full")})
