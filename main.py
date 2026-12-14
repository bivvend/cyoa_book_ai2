import argparse
from pathlib import Path



def main():
    parser = argparse.ArgumentParser(description="Generate or play a named gamebook.")
    parser.add_argument("--adventure", required=True, help="adventure name and directory under adventures/")
    parser.add_argument("--until", metavar="STAGE", help="outline, a scene ID such as S06, or all; default: first three outlined scenes")
    parser.add_argument("--context-mode", choices=["compact", "full"], default=None)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--complete", action="store_true", help="generate through the final outlined scene")
    actions.add_argument("--memory-only", action="store_true", help="backfill existing scenes only")
    actions.add_argument("--refresh-memory", metavar="SCENE")
    for name in ("check", "compile", "play", "graph", "pdf"):
        actions.add_argument("--" + name, dest="offline", action="store_const", const=name)
    parser.add_argument("--debug", action="store_true", help="show player source locations")
    parser.add_argument("--seed", type=int, help="PDF passage shuffle seed (default: 47)")
    args = parser.parse_args()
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
        if args.offline:
            from gamebook.cli import offline
            offline(root, args.adventure, args.offline, args.debug, args.seed if args.seed is not None else 47)
            return
        from ai import Author
        from config import MODEL_RATES, OPENAI_MODEL
        from generation import run
        run(root, args.adventure, "all" if args.complete else args.until,
            OPENAI_MODEL, Author(), context_mode=args.context_mode or "compact", memory_only=args.memory_only,
            refresh_memory=args.refresh_memory, rates=MODEL_RATES.get(OPENAI_MODEL))
    except (ValueError, OSError, RuntimeError, ImportError) as exc:
        label = "Gamebook" if args.offline else "Generation stopped"
        parser.exit(1, f"{label}: {exc}\n")


if __name__ == "__main__":
    main()
