# Adventure generator

Plan a whole gamebook, then generate through any chosen scene or the entire outline. Each scene is one manuscript call, not one call per passage. Each saved manuscript supplies two independent extractions: a prose note and a Pydantic-validated memory index. Only the outline and memory use structured responses.

## Play or check an existing manuscript offline

From the project directory in PowerShell, run:

```powershell
python main.py --adventure tooth --play
python main.py --adventure tooth --play --debug
python main.py --adventure tooth --check
python main.py --adventure tooth --compile
python main.py --adventure tooth --graph
```

These commands need only Python: no SDK, configuration, API key or network. Play rereads the scene Markdown on launch, not a cached build. Choose by number; the reader decides which conditions apply. **B** retraces your actual route without changing notes. **N** shows the Adventure Sheet and lets you append or replace Markdown (finish with a line containing only a period). **S** saves, **L** loads, **R** restarts after confirmation, and **Q** quits. Save before quitting to keep your position. At an unwritten continuation your place saves automatically; after you add the destination, accept resume to enter it directly.

For Tooth, progress and notes live in `adventures/tooth/saves/progress.json` and `saves/sheet.md` under the same adventure. Check writes nothing and reports structural links only, not whether a reader satisfies a condition. Compile and graph atomically write `adventures/tooth/build/gamebook.json` and `adventures/tooth/build/gamebook.dot` respectively, without changing saves. In JSON format version 2, source fragments group prose by paragraph instead of emitting a record for every blank line. Each fragment records its starting source line; concatenating the raw fields still reproduces the exact manuscript. DOT needs no Graphviz installation.

## Playable print edition

Install the optional PDF dependency once, then export offline from the current Markdown:

```powershell
python -m pip install "PyMuPDF>=1.24"
python main.py --adventure tooth --pdf --seed 47
```

Open `adventures/tooth/build/gamebook.pdf`, or print it at actual size on 6 ? 9 inch paper. The cover counts as page 1. Each choice links to the same physical page number it prints. The seed (default 47) shuffles passages, not choices; the opening always starts on page 2. The same manuscript and seed give the same mapping with the same renderer. Editing prose can change pagination. Manuscripts, saves and the other exports are not modified. The print layout handles manuscript paragraphs and inline bold/italic, not arbitrary Markdown extensions.

## Cover, introduction and printable Adventure Sheet

Front matter is optional and independent of interior pictures. Install the generation and PDF dependencies below. To plan, inspect, generate both pictures and publish:

```powershell
python main.py --adventure tooth --plan-front
notepad adventures/tooth/front_matter/plan.json
notepad adventures/tooth/front_matter/how_to_play.md
python main.py --adventure tooth --generate-front-art
python main.py --adventure tooth --pdf --illustrated --front-matter
```

- **Plan (normally one text request):** The planner reads the whole opening, plot, outline, brief and passage-labelled examples of written mechanics. Review the hook, title, two art prompts, starting entries and space allocation before paying for art. In particular, a price is not cash on hand, and a conditional reward is not starting equipment. Use `--plan-front --title "My exact title"` to override the display title without renaming the adventure. An existing plan is reused, and that title override alone costs nothing. Edit the optional `subtitle`, `byline` and `running_title` in the plan. Leave a byline blank unless supplied by the author. Edit instructions only in `how_to_play.md`.
- **Artwork (normally two image requests):** To proof just one, use `--generate-front-art --only cover` or `--only sheet`. An interrupted run reuses the saved picture. The planner and independent art styles are editable in [front_plan.md](./prompts/front_plan.md), [front_cover.md](./prompts/art_styles/front_cover.md) and [front_sheet.md](./prompts/art_styles/front_sheet.md). The portrait settings in [config.py](./config.py) are copied into new plans. Changed art prompts, style text or settings mark a version stale; to replace explicitly use e.g. `--generate-front-art --only cover --regenerate`. Versioned images and exact requests stay in `front_matter/assets/cover/` and `front_matter/assets/sheet/`. To supply your own PNG, place `cover_art.png` or `sheet_art.png` directly in `front_matter/`; local overrides take precedence and are never overwritten.
- **Publish offline:** Run the last command again after edits. No API calls are made for typesetting, sheet composition or print. Missing or stale art gives a warning and a clean typographic fallback. Outputs under `build/`: `cover.pdf`, `adventure-sheet.png` (6 ? 9 inches, 300 ppi), `adventure-sheet.pdf` (centred at actual size for home printing) and `gamebook-illustrated-front.pdf`. Omit `--illustrated` for `gamebook-front.pdf` without interior pictures; earlier editions are untouched.
- **Reprint just the sheet:** `python main.py --adventure tooth --export-sheet`. Edit `areas` for section labels, relative weights and starting entries (one entry per line). Change `sheet_paper` from `A4` to `Letter` if desired. Print at actual size. If headings or entries overflow, shorten them or reduce the number of sections rather than sacrificing handwriting space.

## Optional illustrations: plan, proof, then print

Install the generation dependencies below (including Pillow for image validation) and the PDF dependency above. Only planning and explicitly generating art need the API key. An illustrated export works offline even with an incomplete set of pictures.

```powershell
python main.py --adventure tooth --plan-art --count 4 --style pen_ink
notepad adventures/tooth/illustrations/plan.json
python main.py --adventure tooth --generate-art --limit 1
python main.py --adventure tooth --pdf --illustrated
python main.py --adventure tooth --generate-art
python main.py --adventure tooth --pdf --illustrated
```

1. **Plan:** One text request normally selects up to four written passages across the book, not four per route. For oversized input the planner uses the full plot, available scene notes and complete ID index to shortlist, then receives the shortlisted passages verbatim. If even that context is too large, planning stops; nothing is silently truncated.
2. **Edit:** In the plan, change a subject (`prompt`) or move a placement to another written `passage_id`. Each ID must be unique. The editorial `reason` is not sent to the image API. [config.py](./config.py) sets the default count, style, text model and image settings (including landscape size and quality). New plans record these defaults; edit the saved plan to change its image settings. Presets: [pen and ink](./prompts/art_styles/pen_ink.md) and [muted watercolour](./prompts/art_styles/muted_watercolour.md). Consistent descriptive wording helps but cannot guarantee identical faces or spoiler-free illustrations: review prompts before spending.
3. **Proof:** The proof command spends at most one image request. Inspect the printed PNG path or open `adventures/tooth/build/gamebook-illustrated.pdf`. Missing or stale pictures are omitted without placeholders. `--pdf` alone still writes the separate plain edition. Both use the same optional `--seed`; page references are recomputed per edition.
4. **Finish or extend:** Repeating a complete plan or image run spends nothing. Later use `--plan-art --count 12` to retain existing placements and request the remaining slots. If there are too few suitable passages, the unfilled slots are reported. Lowering the count below the retained placements requires editing the plan or adding `--replan` to explicitly replace the selection. Previous program-written plan revisions are archived under `illustrations/history/`. No plan change deletes images.
5. **Revise one paid picture:** After editing its subject, style or settings, use `--generate-art --only S01_square --regenerate` (substitute a selected ID). Otherwise stale/corrupt assets are flagged, not automatically repurchased. Each version in `illustrations/assets/<passage_id>/` contains its PNG and exact image request. Image generation never automatically retries an ambiguous failure; inspect the reported error before rerunning. Use one process per adventure. Token usage is logged when reported, without assuming image prices.

## Windows PowerShell (generation)

From this project directory, with Python 3.10+ installed:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$secret = Read-Host 'OpenAI API key' -AsSecureString
$env:OPENAI_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
Remove-Variable secret
```

To change the model, edit `OPENAI_MODEL` in [config.py](./config.py). Use a model supporting Responses API background mode and structured outputs. Each generation request prints its initial status, then polls the same response every 15 seconds while queued or in progress. The final status is printed too. The key is needed only for live generation. Close the shell or run `Remove-Item Env:OPENAI_API_KEY` when done.

```powershell
python main.py --adventure tooth --until outline
python main.py --adventure tooth --until S01
python main.py --adventure tooth --until S03
python -m unittest discover -s tests
```

Ordinary generation stops after the first three outlined scenes (or fewer for a shorter book). Use `--until` for an inclusive stop in outline order, or explicitly request the final scene with `--complete` (alias: `--until all`). For example:

```powershell
python main.py --adventure "Glass Harbour" --until outline
python main.py --adventure "Glass Harbour" --until S06
python main.py --adventure "Glass Harbour" --complete
```

The name selects an independent adventure directory. For your own story, put a UTF-8 brief at `adventures/Glass Harbour/brief.md` before the first command; otherwise the example brief is copied. Choose a scene ID from your outline. A fresh run uses two planning requests plus three per written scene. Resuming skips completed work. Use one generating process per adventure.

## Optional plot review (before the outline)

Plot review is off by default. For a **fresh adventure** (provide its brief first), run:

```powershell
# Optional: otherwise the reviewer uses OPENAI_MODEL from config.py.
$env:PLOT_REVIEW_MODEL = "your-review-model"
python main.py --adventure "Glass Harbour" --review-plot --until plot
python main.py --adventure "Glass Harbour" --until outline
```

Between the commands, inspect `plot.original.md` (unaltered draft), `plot.review.md` (reviewer, reasons, before/after and skipped edits) and `plot.md` (canonical treatment). Only the canonical plot is used downstream. You can edit it before continuing; a completed review, even one accepting zero edits, is not repeated.

The same `--review-plot` flag works with a scene stop or `--complete` without pausing at the plot. To enable by default, set `PLOT_REVIEW_ENABLED = True` in [config.py](./config.py). The environment override for the reviewer takes precedence over `PLOT_REVIEW_MODEL` in that file; if neither is set the normal text model is used. Other stages keep their usual model. Use `--no-review-plot` to bypass the review, or `--no-review-plot --until plot` to stop with an unreviewed draft.

One structured request supplies at most five local changes using the [editable editorial prompt](./prompts/review_plot.md). Python applies exact, unique, non-overlapping anchors, preserving headings and surrounding text. No rewrite request is made. If the review fails or is truncated, the draft remains usable: explicitly retry with `--review-plot` or bypass with `--no-review-plot`. Do not run two generators concurrently on the same adventure.

A global review setting has no retroactive effect once an outline or scenes exist. For a comparison, use **two new adventure directories** with identical copies of the same brief, unreviewed plot and optional combat setting; do not copy an outline, review report or manuscripts. Enable review in one and bypass it in the other.

## Wyrm's Tooth: try S04 before finishing

```powershell
python main.py --adventure tooth --until S04
python main.py --adventure tooth --check
python main.py --adventure tooth --play
```

With the existing opening intact, the first command needs only three generation requests: S04, its note and its memory. Read S04 before deciding to continue. Was the risk tempting and recognisable on the route that faced it? Does the surviving route read naturally? No deaths in S04 is a valid outcome.

When ready, run `python main.py --adventure tooth --complete`. The final scene resolves the objective instead of promising another scene. Generation retains the manuscript and reports graph findings for human review; it never repairs it. A standalone **The End** closes an individual passage with no choices, not its scene. The offline check counts all endings (not deaths), ignoring conditions; it does not judge fairness or literary quality.

## Existing adventures and manual edits

```powershell
python main.py --adventure tooth --memory-only
python main.py --adventure tooth --until S03 --context-mode compact
python main.py --adventure tooth --until S03 --context-mode full
python main.py --adventure tooth --refresh-memory S01
```

For the existing Phase 1 Tooth opening, start with the first command. It uses live calls only for missing notes and memory, writes no fiction, and skips absent scenes. Normal generation also backfills automatically. To start a different adventure with a custom brief, create `adventures/<name>/brief.md` in UTF-8 first. Otherwise the generator copies the [editable example](./example_brief.md). Author instructions live in [prompts](./prompts).

Every adventure keeps its original brief, plot, outline and playable `scenes/Sxx.md`. Legacy `summaries/` are never read or changed. New `scene_notes/Sxx.md` and `memory/Sxx.json` each describe only the matching manuscript. Rerun after an interruption to generate only missing outputs. After a manual manuscript edit, refresh its two derived files explicitly. Refresh validates both new responses before replacing either; it reports later scenes for human review rather than rewriting them.

## Comparing S03

Compact (default) supplies older independent notes plus the last complete scene. Full supplies all earlier manuscripts verbatim instead. Both supply the same brief, plot, outline, current scene description and source-labelled earlier memory. S02 has identical history in either mode. Changing modes never overwrites an existing manuscript. If full exceeds the model context, retry explicitly in compact mode; nothing is silently shortened.

Generate the common opening once, then use **two new directories**. This PowerShell recipe also works if the original already contains S03: it copies only the shared inputs, not S03, logs or legacy summaries.

```powershell
python main.py --adventure tooth --until S02
if ($LASTEXITCODE -ne 0) { throw "Common opening is incomplete" }
$copies = 'tooth-compact', 'tooth-full'
foreach ($name in $copies) {
    if (Test-Path "adventures/$name") { throw "Choose a new destination: $name" }
}
foreach ($name in $copies) {
    $dest = New-Item -ItemType Directory -Path "adventures/$name" -ErrorAction Stop
    foreach ($file in 'brief.md','plot.md','outline.json') {
        Copy-Item "adventures/tooth/$file" $dest -ErrorAction Stop
    }
    foreach ($dir in 'scenes','scene_notes','memory') {
        $sub = New-Item -ItemType Directory -Path "$dest/$dir" -ErrorAction Stop
        $ext = if ($dir -eq 'memory') { 'json' } else { 'md' }
        foreach ($id in 'S01','S02') {
            Copy-Item "adventures/tooth/$dir/$id.$ext" $sub -ErrorAction Stop
        }
    }
    if (Test-Path "$dest/scenes/S03.md") { throw "S03 must be absent" }
}
python main.py --adventure tooth-compact --until S03 --context-mode compact
python main.py --adventure tooth-full --until S03 --context-mode full
```

## Usage and estimates

Each adventure appends request metadata to `usage.jsonl`: UTC time, stage, scene, mode, model, status and reported token counts. Background status polls are labelled separately; only generation rows carry token usage. The run summary separates planning, scene writing and extraction. Compare **scene writing** between the two S03 runs. Unknown counts and costs are not treated as zero.

Optionally set `MODEL_RATES` in [config.py](./config.py) with the exact model ID as key and a dictionary of `currency`, `input`, `cached_input`, and `output` prices per million tokens. Estimates charge uncached input at the input rate, cached input at its own rate, and output at the output rate. No prices are fetched or assumed.

## Verification and reading trial

After installing dependencies, run `python -m unittest discover -s tests -v`. Tests use a scripted client and temporary adventures, not a key or live API. They verify request counts, context assembly, legacy backfill, interruption, refresh, polling and usage accounting. They do not establish that a model will obey a conditional choice.

Read both S03 versions blind. Try a shrine route and a straight-to-the-inn route. Check who could know about the caravan, what Dorrin actually promised, and whether S02 taught a signal or supplied a sketch. Record the first implausible moment, strongest delayed payoff, which version you would keep reading and the extra input cost. If no earlier choice gets a chance to matter, call the comparison inconclusive.

## Optional pencil-and-paper rules

The original `tooth` stays playable as before. `tooth_combat` is already initialised with just its brief and author setting. To initialise **another fresh name** from the same brief in PowerShell (do not copy generated files):

```powershell
$dest = New-Item -ItemType Directory -Path adventures/my_new_book -ErrorAction Stop
Copy-Item adventures/tooth/brief.md $dest
Set-Content -Encoding ascii -Path "$dest/combat.json" -Value '{"target_fights": 6}'
```

The presence of `combat.json` opts in. An empty object uses six distinct fight opportunities across the whole book; zero is valid. This is an author preference, not a minimum and not the number a reader must face. All enabled adventures use the same project [rules.md](./rules.md), even if an old folder also contains a reference copy. Theme opponents, resources, language and art via the adventure brief; do not change the mechanics. The [author guidance](./prompts/combat_author.md) is never printed. Dice, scores, possessions, timing and recovery stay entirely with the reader.

```powershell
python main.py --adventure tooth_combat --until outline
python main.py --adventure tooth_combat --until S03
python main.py --adventure tooth_combat --check
python main.py --adventure tooth_combat --play
python main.py --adventure tooth_combat --complete
python main.py --adventure tooth_combat --plan-front
python main.py --adventure tooth_combat --pdf --front-matter
python main.py --adventure tooth_combat --export-sheet
```

After planning, read the outline and replace S03 above with the ID of the first planned fight; no particular scene is guaranteed a fight. At the terminal, read the shared rulebook alongside the story. All PDF editions of enabled books include the rules. The front edition includes the introduction and writable Adventure Sheet; add `--illustrated` to include available interior pictures. The existing optional front-art and interior-art commands work with the new adventure name. Planning, writing and generating artwork use the API; play, checks and exports do not.

For the first human playtest: did the fight belong there, did an earlier decision help, and was there a reasonable opportunity to recover before the next serious danger? The software does not simulate or score balance.
