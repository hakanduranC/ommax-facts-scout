import argparse
import json

from .demo import run

parser = argparse.ArgumentParser(description="FACTS Scout · synthetic demo")
parser.add_argument("--json", action="store_true", help="Print all decisions and their evidence")
parser.add_argument(
    "--extra-publisher", action="store_true", help="Add a fifth publisher for instrument repairs"
)
args = parser.parse_args()
results = run(args.extra_publisher)
if args.json:
    print(json.dumps(results, indent=2, ensure_ascii=False))
else:
    print("FACTS Scout  /  fictional examples\n")
    for result in results:
        ranking = result["ranking"]
        print(f"{result['title']:<28} {result['status']:<16}", end=" ")
        if ranking:
            print(f"{ranking['total']:>5.1f} / 100")
            if result["card"] and result["validator"]["passed"]:
                fact = result["card"]["facts"][0]
                print(f"  {fact['text']} [{fact['ids'][0]}]")
        else:
            print(", ".join(g["name"] for g in result["gates"] if g["fired"]))
            for change in result["what_would_change_it"]:
                print("  " + change)
