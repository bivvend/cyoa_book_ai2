import argparse
import os
from pathlib import Path



def main():
    parser = argparse.ArgumentParser(description="Generate or play a named gamebook.")
    parser.add_argument("--adventure", required=True, help="adventure name and directory under adventures/")
    parser.add_argument("--until", metavar="STAGE", help="plot, outline, a scene ID such as S06, or all; default: first three outlined scenes")
    parser.add_argument("--context-mode", choices=["compact", "full"], default=None)
    review = parser.add_mutually_exclusive_group()
    review.add_argument("--review-plot", dest="review", action="store_true", default=None)
    review.add_argument("--no-review-plot", dest="review", action="store_false")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--complete", action="store_true", help="generate through the final outlined scene")
    actions.add_argument("--memory-only", action="store_true", help="backfill existing scenes only")
    actions.add_argument("--refresh-memory", metavar="SCENE")
    for name in ("plan-art", "generate-art", "plan-front", "generate-front-art", "plan-state", "review-state"):
        actions.add_argument("--" + name, dest="art", action="store_const", const=name)
    parser.add_argument("--count", type=int)
    parser.add_argument("--style")
    parser.add_argument("--replan", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--only", metavar="PASSAGE")
    parser.add_argument("--regenerate", action="store_true")
    parser.add_argument("--front-matter", action="store_true")
    parser.add_argument("--title", help="use this exact display title when planning front matter")
    parser.add_argument("--illustrated", action="store_true")
    for name in ("check", "compile", "play", "serve", "graph", "pdf", "export-sheet"):
        actions.add_argument("--" + name, dest="offline", action="store_const", const=name)
    parser.add_argument("--debug", action="store_true", help="show player source locations")
    parser.add_argument("--seed", type=int, help="PDF passage shuffle seed (default: 47)")
    parser.add_argument("--pdf-state", choices=("standard", "explicit"), help="include compiled sheet and instructions (default: standard)")
    parser.add_argument("--pdf-quality", choices=("draft","digital","print","original"))
    parser.add_argument("--pdf-image-report", action="store_true")
    parser.add_argument("--pdf-lossless-interiors", action="store_true")
    parser.add_argument("--resume", action="store_true", help="start the local API from an existing save")
    args = parser.parse_args()
    if args.pdf_state and args.offline != "pdf":
        parser.error("--pdf-state requires --pdf")
    if args.resume and args.offline != "serve":
        parser.error("--resume requires --serve")
    if (args.pdf_quality or args.pdf_image_report or args.pdf_lossless_interiors) and args.offline != "pdf":
        parser.error("PDF image options require --pdf")
    if (args.review is not None or args.until == "plot") and (
            args.offline or args.art or args.memory_only or args.refresh_memory):
        parser.error("plot generation and review flags cannot be combined with these actions")
    if args.front_matter and args.offline != "pdf":
        parser.error("--front-matter requires --pdf")
    if args.title is not None and args.art != "plan-front":
        parser.error("--title requires --plan-front")
    if args.art == "generate-front-art" and args.only not in (None, "cover", "sheet"):
        parser.error("front artwork --only must be cover or sheet")
    if args.illustrated and args.offline != "pdf":
        parser.error("--illustrated requires --pdf")
    if (args.style or args.count is not None or args.replan) and args.art != "plan-art":
        parser.error("--count, --style and --replan require --plan-art")
    if (args.only or args.regenerate) and args.art not in ("generate-art", "generate-front-art"):
        parser.error("--only, --limit and --regenerate require --generate-art")
    if args.limit is not None and args.art != "generate-art":
        parser.error("--limit requires --generate-art")
    if args.regenerate and not args.only:
        parser.error("--regenerate requires --only PASSAGE")
    if args.art and (args.until or args.context_mode):
        parser.error("art commands do not accept generation stages or context modes")
    if args.complete and args.until is not None:
        parser.error("--complete cannot be combined with --until")
    if args.seed is not None and args.offline != "pdf":
        parser.error("--seed requires --pdf")
    if args.debug and args.offline != "play":
        parser.error("--debug requires --play")
    if args.offline and (args.until or args.context_mode):
        parser.error("offline actions do not take generation options")
    try:
        root = Path(__file__).resolve().parent
        if args.art in ("plan-state", "review-state"):
            from gamebook.cli import adventure_folder
            from gamebook.compiler import compile_book
            from state_plan import plan_state
            folder = adventure_folder(root, args.adventure)
            book, findings = compile_book(folder)
            errors = [str(f) for f in findings if f.severity == "error"]
            if errors:
                raise ValueError("\n".join(errors))
            plan_state(root, folder, book, review_existing=args.art == "review-state")
            return
        if args.art in ("plan-front", "generate-front-art"):
            from front_matter import front_command
            front_command(root, args)
            return
        if args.art:
            from illustrations import art_command
            art_command(root, args)
            return
        if args.offline:
            from gamebook.cli import offline
            offline(root, args.adventure, args.offline, args.debug, args.seed if args.seed is not None else 47, args.illustrated, args.front_matter,
                    args.pdf_quality, args.pdf_image_report, args.pdf_lossless_interiors, args.resume, args.pdf_state or "standard")
            return
        from ai import Author
        from config import MODEL_RATES, OPENAI_MODEL, PLOT_REVIEW_ENABLED, PLOT_REVIEW_MODEL
        from generation import run
        reviewer = os.environ.get("PLOT_REVIEW_MODEL") or PLOT_REVIEW_MODEL or OPENAI_MODEL
        run(root, args.adventure, "all" if args.complete else args.until,
            OPENAI_MODEL, Author(), context_mode=args.context_mode or "compact", memory_only=args.memory_only,
            refresh_memory=args.refresh_memory, rates=MODEL_RATES.get(OPENAI_MODEL),
            review_enabled=PLOT_REVIEW_ENABLED if args.review is None else args.review,
            explicit_review=args.review is True, bypass_review=args.review is False, reviewer=reviewer, reviewer_rates=MODEL_RATES.get(reviewer))
    except (ValueError, OSError, RuntimeError, ImportError) as exc:
        label = "Gamebook" if args.offline else "Generation stopped"
        parser.exit(1, f"{label}: {exc}\n")


if __name__ == "__main__":
    main()
