"""
Run the batch evaluation from the command line, without opening the UI.

    uv run python run_eval.py                      # all versions, 3 runs per case
    uv run python run_eval.py --versions v1 --runs 1
    uv run python run_eval.py --compare-saved      # compare latest saved experiments only
"""

import argparse
import sys

import pandas as pd

import evaluation
import main


def _print_report(experiments):
    report = evaluation.compare(experiments)
    with pd.option_context("display.max_columns", None, "display.width", 200, "display.max_colwidth", 60):
        print("\n=== Summary ===")
        print(pd.DataFrame(report["summary_rows"]).to_string(index=False))
        if len(experiments) > 1:
            print(f"\n=== Cases where versions differ: {report['differing_cases']}/{report['total_cases']} ===")
            if report["diff_rows"]:
                print(pd.DataFrame(report["diff_rows"]).to_string(index=False))
        failures = [r for r in evaluation.detail_rows(experiments) if r["pass rate"] != "100%"]
        if failures:
            print("\n=== Cases that did not pass every run ===")
            print(pd.DataFrame(failures)[["version", "case", "pass rate", "expected", "outputs"]].to_string(index=False))
    for warning in report["warnings"]:
        print(f"WARNING: {warning}")


def cli(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--versions", nargs="+", choices=list(main.PROMPTS), default=list(main.PROMPTS))
    parser.add_argument("--runs", type=int, default=3, help="runs per test case (default 3)")
    parser.add_argument("--compare-saved", action="store_true", help="only compare the latest saved experiments")
    args = parser.parse_args(argv)

    if args.compare_saved:
        experiments = evaluation.load_latest(args.versions)
        if not experiments:
            print("No valid saved experiments found.")
            return 1
        _print_report(experiments)
        return 0

    if main.USE_MOCK:
        print("WARNING: MOCK mode - answers do not depend on the prompt.")

    experiments = []
    for version in args.versions:
        print(f"Running {version}: {len(evaluation.TEST_CASES)} cases x {args.runs} runs ...", flush=True)
        experiment = evaluation.run_experiment(
            version,
            main.PROMPTS[version],
            lambda text, v=version: main.generate_command(text, v),
            runs=args.runs,
            model=main.MODEL,
            temperature=main.TEMPERATURE,
            mock=main.USE_MOCK,
        )
        path = evaluation.save_experiment(experiment)
        experiment["file"] = path.name
        print(f"  {experiment['status']}: {experiment['summary']['accuracy']}% -> {path.name}")
        experiments.append(experiment)

    _print_report(experiments)
    try:
        if evaluation.append_run_log(experiments):
            print(f"\nResults added to {evaluation.LOG_PATH.name}")
    except OSError as e:
        print(f"WARNING: could not write {evaluation.LOG_PATH.name}: {e}")
    return 1 if any(e["status"] == "invalid" for e in experiments) else 0


if __name__ == "__main__":
    sys.exit(cli())
