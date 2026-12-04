"""
Command-line interface.

    mindgraph code   code answers into DAGs (one answer, or a CSV of answers)
    mindgraph agree  agreement between the model and two human coders

--prompt and --taxonomy take a file path or the name of a built-in file
(`mindgraph list` shows them). Relative paths resolve against the current
working directory.

Examples:
    mindgraph code --prompt generic_cause_agent \\
        --taxonomy turnover_taxonomy_illustrative --outcome "employee turnover" \\
        --text-file examples/turnover/response.txt --repeats 3

    mindgraph agree \\
        --gpt-cause-json examples/turnover/agreement_demo/model.json \\
        --h1-cause examples/turnover/agreement_demo/coder_A.csv \\
        --h2-cause examples/turnover/agreement_demo/coder_B.csv \\
        --h1-label A --h2-label B --out-dir outputs/agreement_demo \\
        --taxonomy turnover_taxonomy_illustrative
"""

import argparse
import json
import os
from pathlib import Path

from . import __version__, coder
from .agreement import run_agreement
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
    p = sub.add_parser("agree", help="Three-way agreement on cause DAGs: model vs two human coders.",
                       description="Three-way annotation agreement on cause DAGs: GPT vs H1 vs H2.")
    p.add_argument("--gpt-cause-json", required=True, help="Model output JSON (mindgraph code)")
    p.add_argument("--h1-cause", required=True, help="H1 cause edges CSV")
    p.add_argument("--h2-cause", required=True, help="H2 cause edges CSV")
    p.add_argument("--h1-label", default="H1", help="Label for H1 (default: H1)")
    p.add_argument("--h2-label", default="H2", help="Label for H2 (default: H2)")
    p.add_argument("--out-dir", default="outputs/agreement")
    p.add_argument("--taxonomy", default=None,
                   help="Taxonomy .txt (path or built-in name); node universe = its factor IDs (#N). "
                        "Default: the 25 climate factors")
    p.set_defaults(func=_run_agree)


def _run_agree(args, parser) -> None:
    taxonomy = None
    if args.taxonomy:
        try:
            taxonomy = str(resolve("taxonomies", args.taxonomy))
        except FileNotFoundError as e:
            parser.error(str(e))
    try:
        run_agreement(args.gpt_cause_json, args.h1_cause, args.h2_cause,
                      args.h1_label, args.h2_label, args.out_dir, taxonomy)
    except ValueError as e:
        parser.error(str(e))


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
