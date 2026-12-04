"""
Command-line interface.

    mindgraph code   code answers into DAGs (one answer, or a CSV of answers)
    mindgraph agree  agreement among raters: model runs and human coders

--prompt and --taxonomy take a file path or the name of a built-in file
(`mindgraph list` shows them). Relative paths resolve against the current
working directory.

Examples:
    mindgraph code --prompt generic_cause_agent \\
        --taxonomy turnover_taxonomy_illustrative --outcome "employee turnover" \\
        --text-file examples/turnover/response.txt --repeats 3

    mindgraph agree --taxonomy turnover_taxonomy_illustrative \\
        --rater model=examples/turnover/agreement_demo/model.json \\
        --rater A=examples/turnover/agreement_demo/coder_A.csv \\
        --rater B=examples/turnover/agreement_demo/coder_B.csv \\
        --out-dir outputs/agreement_demo
"""

import argparse
import datetime
import json
import os
from pathlib import Path

from . import __version__, coder
from .agreement import run_agreement
from .raters import agree
from .resources import list_builtin, resolve


def _add_code_parser(sub) -> None:
    p = sub.add_parser("code", help="Code free-text answers into causal DAGs with an LLM.",
                       description="Code free-text answers into causal DAGs with an LLM.")
    p.add_argument("--prompt", required=True, help="Prompt template (.md): a path or a built-in name")
    p.add_argument("--taxonomy", required=True, help="Taxonomy (.txt): a path or a built-in name")
    p.add_argument("--outcome", default=None, help="Outcome label, fills {OUTCOME} in generic prompts")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--text", help="A single answer, inline")
    src.add_argument("--text-file", help="A single answer, from a text file")
    src.add_argument("--input", help="CSV with participant_code (or participant.label) and narrative")
    p.add_argument("--delimiter", default=",", help="CSV delimiter (default ',')")
    p.add_argument("--output", default=None, help="Output JSON (default: print to screen)")
    p.add_argument("--model", default=os.getenv("OPENAI_MODEL", coder.DEFAULT_MODEL),
                   help=f"Model (default {coder.DEFAULT_MODEL})")
    p.add_argument("--effort", default=os.getenv("OPENAI_REASONING_EFFORT") or None,
                   help="Reasoning effort to send (e.g. low, medium, high). Default: none sent, so the model "
                        "runs at its own default effort, the benchmarked setting")
    p.add_argument("--output-format", choices=coder.OUTPUT_FORMATS, default="text",
                   help="text (default, the benchmarked setting): JSON as instructed by the prompt; "
                        "json_schema: output constrained to a schema with the taxonomy's IDs (not benchmarked)")
    p.add_argument("--repeats", type=int, default=1, help="Independent calls per answer (single-answer mode)")
    p.add_argument("--batch", action="store_true", help="Use the OpenAI Batch API (CSV mode)")
    p.add_argument("--resume", metavar="BATCH_ID", default=None,
                   help="With --batch: collect the results of an already submitted batch instead of submitting")
    p.add_argument("--cache", metavar="FILE.jsonl", default=None,
                   help="CSV mode: reuse answers already coded under the same coding_version and append new ones")
    p.add_argument("--max-attempts", type=int, default=2,
                   help="Calls per answer when the API fails or the output cannot be parsed (default 2; sequential)")
    p.add_argument("--retry-invalid", action="store_true",
                   help="Also retry outputs with problems (unknown IDs, cycles, ...); by default they are kept "
                        "and reported in the 'problems' field (sequential)")
    p.set_defaults(func=_run_code)


def _run_code(args, parser) -> None:
    if args.resume and not args.batch:
        parser.error("--resume needs --batch")
    if args.cache and not args.input:
        parser.error("--cache needs --input (single-answer mode codes every call afresh)")
    try:
        inst = coder.Instrument.from_files(args.prompt, args.taxonomy, args.outcome, model=args.model,
                                           effort=args.effort, output_format=args.output_format)
    except FileNotFoundError as e:
        parser.error(str(e))
    v1 = f" (v1: {inst.coding_version_v1})" if inst.coding_version_v1 else ""
    print(f"model={inst.model} effort={inst.effort or 'model default'} output={inst.output_format} "
          f"coding_version={inst.coding_version}{v1}")

    if args.input:
        items = coder.load_csv(Path(args.input), args.delimiter)
        print(f"Loaded {len(items)} answers")
        results = coder.code_items(None, items, inst, batch=args.batch, cache_path=args.cache,
                                   resume=args.resume, max_attempts=args.max_attempts,
                                   retry_invalid=args.retry_invalid)
    else:
        client = coder.get_client()
        text = args.text if args.text is not None else Path(args.text_file).read_text(encoding="utf-8").strip()
        results = [inst.stamp({"participant_code": f"call_{k + 1}", "narrative": text,
                               **coder.code_one(client, inst, text, args.max_attempts, args.retry_invalid)})
                   for k in range(args.repeats)]

    out = json.dumps(results, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(out, encoding="utf-8")
        print(f"Saved {len(results)} records to {args.output}")
    else:
        print(out)


def _add_agree_parser(sub) -> None:
    p = sub.add_parser(
        "agree", help="Agreement on cause DAGs among raters (model runs, human coders).",
        description="Agreement on cause DAGs. Give two or more --rater NAME=FILE (any number of raters, "
                    "confidence intervals, per-factor tables; needs --taxonomy), or the three files of the "
                    "submitted version (--gpt-cause-json, --h1-cause, --h2-cause).")
    p.add_argument("--rater", action="append", default=[], metavar="NAME=FILE",
                   help="A rater and its coding: model output JSON (mindgraph code) or human CSV "
                        "(participant_code;source;target). Repeat for each rater")
    p.add_argument("--bootstrap", type=int, default=2000,
                   help="Resamples of answers for the confidence intervals (default 2000; 0 = none)")
    p.add_argument("--seed", type=int, default=0, help="Seed of the bootstrap (default 0)")
    p.add_argument("--level", type=float, default=0.95, help="Confidence level (default 0.95)")
    p.add_argument("--gpt-cause-json", help="Submitted version: model output JSON (mindgraph code)")
    p.add_argument("--h1-cause", help="Submitted version: H1 cause edges CSV")
    p.add_argument("--h2-cause", help="Submitted version: H2 cause edges CSV")
    p.add_argument("--h1-label", default="H1", help="Submitted version: label for H1 (default: H1)")
    p.add_argument("--h2-label", default="H2", help="Submitted version: label for H2 (default: H2)")
    p.add_argument("--out-dir", default="outputs/agreement")
    p.add_argument("--taxonomy", default=None,
                   help="Taxonomy .txt (path or built-in name): its factor IDs (#N) are the factors compared. "
                        "Required with --rater; for the submitted version the default is the 25 climate factors")
    p.set_defaults(func=_run_agree)


def _run_agree(args, parser) -> None:
    legacy = [args.gpt_cause_json, args.h1_cause, args.h2_cause]
    if args.rater and any(legacy):
        parser.error("use either --rater or --gpt-cause-json/--h1-cause/--h2-cause, not both")
    if not args.rater and not all(legacy):
        parser.error("give two or more --rater NAME=FILE, or all of --gpt-cause-json, --h1-cause, --h2-cause")
    taxonomy = None
    if args.taxonomy:
        try:
            taxonomy = str(resolve("taxonomies", args.taxonomy))
        except FileNotFoundError as e:
            parser.error(str(e))
    if args.rater:
        _run_raters(args, parser, taxonomy)
        return
    try:
        run_agreement(args.gpt_cause_json, args.h1_cause, args.h2_cause,
                      args.h1_label, args.h2_label, args.out_dir, taxonomy)
    except ValueError as e:
        parser.error(str(e))


def _run_raters(args, parser, taxonomy) -> None:
    if not taxonomy:
        parser.error("--rater needs --taxonomy")
    codings = {}
    for spec in args.rater:
        name, sep, path = spec.partition("=")
        if not sep or not name or not path:
            parser.error(f"--rater expects NAME=FILE, got {spec!r}")
        if name in codings:
            parser.error(f"rater {name!r} given twice")
        codings[name] = path
    try:
        res = agree(codings, taxonomy, bootstrap=args.bootstrap, seed=args.seed, level=args.level)
    except (ValueError, FileNotFoundError) as e:
        parser.error(str(e))
    out = res.to_csv(Path(args.out_dir) / datetime.date.today().strftime("%Y-%m-%d"))
    print(res.sample.to_string(index=False))
    ci = "" if not args.bootstrap else f", {args.level:.0%} bootstrap CI ({args.bootstrap} resamples)"
    print(f"\nAgreement on {res.sample['n_used'].iloc[0]} answers{ci}:")
    show = res.pairwise[res.pairwise["measure"].isin(["kappa", "PPA", "exact"])].copy()
    show["value"] = [f"{e:.3f}" + ("" if lo != lo else f" [{lo:.3f}, {hi:.3f}]")
                     for e, lo, hi in zip(show["estimate"], show["ci_low"], show["ci_high"])]
    print(show[["rater_a", "rater_b", "level", "measure", "value"]].to_string(index=False))
    for row in res.fleiss.itertuples():
        print(f"Fleiss' kappa, {row.level}: {row.estimate:.3f}")
    print(f"\nTables written to {out}")


def _add_list_parser(sub) -> None:
    p = sub.add_parser("list", help="List the built-in prompts and taxonomies.")
    p.set_defaults(func=_run_list)


def _run_list(args, parser) -> None:
    for kind in ("prompts", "taxonomies"):
        print(f"{kind}:")
        for name in list_builtin(kind):
            print(f"  {name}")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="mindgraph", description=__doc__.split("\n\n")[1].strip(),
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"mindgraph {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    _add_code_parser(sub)
    _add_agree_parser(sub)
    _add_list_parser(sub)
    args = parser.parse_args(argv)
    sub_parser = sub.choices[args.command]
    args.func(args, sub_parser)


if __name__ == "__main__":
    main()
