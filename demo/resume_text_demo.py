"""Run the production résumé parser and extractor as two local demo steps."""

import argparse
import json
from pathlib import Path
import sys

PIPELINE = Path(__file__).resolve().parents[1] / "internships" / "resume-pipeline"
EXTRACTED_FIELDS = ("skills", "education", "experience", "projects")


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    stages = cli.add_subparsers(dest="stage", required=True)
    parse = stages.add_parser("parse", help="Read a PDF and save its raw text")
    parse.add_argument("source", type=Path, metavar="PDF")
    parse.add_argument("output", type=Path, metavar="TEXT_OUTPUT")
    extract = stages.add_parser("extract", help="Read parsed text and save structured fields")
    extract.add_argument("source", type=Path, metavar="TEXT")
    extract.add_argument("output", type=Path, metavar="JSON_OUTPUT")
    args = cli.parse_args()

    if args.source.resolve() == args.output.resolve():
        cli.error("Choose a different path for the output.")

    sys.path[:0] = [str(PIPELINE / "resume-parser"), str(PIPELINE)]
    from exceptions import ResumeParserError
    from extraction import extract_resume_data
    from resume_parser import parse_resume_pdf, parse_resume_text

    try:
        if args.stage == "parse":
            result = parse_resume_pdf(args.source).raw_text
        else:
            resume = parse_resume_text(args.source.read_text(encoding="utf-8"))
            record = extract_resume_data(resume).to_dict()
            result = json.dumps(
                {field: record[field] for field in EXTRACTED_FIELDS},
                ensure_ascii=False,
                indent=2,
            )
        args.output.write_text(result + "\n", encoding="utf-8")
    except (OSError, UnicodeError, ResumeParserError) as error:
        cli.exit(1, f"{args.stage}: {error}\n")
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
