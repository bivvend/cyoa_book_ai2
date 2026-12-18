# Branching Gamebook Generator

Turn an author's brief into a branching gamebook you can edit in Markdown, play in a browser or terminal, or publish as a linked 6 × 9 inch PDF. Each **scene** contains several **passages**: the reader chooses where to turn, and different routes can lead to different discoveries or endings.

Writing, editorial review, and art generation use the OpenAI API. **Reading, checking links, and exporting a PDF work offline.** You can play or print a partial draft without generating the rest of the book.

## Quick start

Use Python 3.10 or later. The commands below use PowerShell from the repository root. If you already have a current build, install the dependencies and skip the API key setup.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$secret = Read-Host 'OpenAI API key' -AsSecureString
$env:OPENAI_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
Remove-Variable secret
```

Choose your text and image models in [config.py](./config.py). The text model must support background responses and structured output. The key stays in the shell environment; it does not belong in the configuration file.

Pick a name for your adventure. This example copies the [starter brief](./example_brief.md) so you can replace its premise, tone, and intended length **before** generating anything:

```powershell
$book = "my-gamebook"
$folder = New-Item -ItemType Directory -Path "adventures/$book" -ErrorAction Stop
Copy-Item example_brief.md "$folder/brief.md"
notepad "$folder/brief.md"
```

Then write and try the first scene:

```powershell
python main.py --adventure $book --until S01
python main.py --adventure $book --check
python main.py --adventure $book --play
```

Use the same `$book` value in the commands below. Each adventure has its own directory under `adventures/`. If you skip creating a brief, the first generation run copies the starter brief for you.

## Write, review, and resume

| Goal | Generation option |
|---|---|
| Write only the plot | `--until plot` |
| Review the plot before outlining | `--review-plot --until plot` |
| Plan the whole book without writing scenes | `--until outline` |
| Write through a specific scene | `--until S05` (use an ID from your outline) |
| Write the opening | No stage flag: the first three outlined scenes, or fewer for a shorter book |
| Finish the book | `--complete` |

**Decide on plot review before generating the outline.** On a fresh adventure, add `--review-plot` to your first command for one editorial pass. The original draft and edit report are saved beside the revised plot. Review is off by default; it will not rewrite a plot underneath existing scenes.

Each scene is written in one request, then gets an independent prose note and a structured memory of route-specific discoveries. After writing, the generator compiles the written scenes into mechanics and reviews boolean rules once. It then classifies all inventory IDs together, including those found only on optional routes. A fresh one-scene book with inventory normally uses eight text requests: plot, outline, manuscript, note, memory, state, review and item types. By default, the first manuscript build also requests one paid [browser emblem](#browser-cover). Set `EMBLEM_ENABLED = False` in [config.py](./config.py) to skip it. Reported usage goes to `usage.jsonl`; optional price estimates use your own rates in [config.py](./config.py).

Rerun a command after an interruption to pick up missing work. Existing manuscripts, including hand edits, are reused. After editing a scene, run `--refresh-memory S01` with its ID to rebuild only its note and memory; `--memory-only` fills missing records without writing fiction. Both use the API when extraction is needed. The default `--context-mode compact` gives the writer older notes and the previous scene; `--context-mode full` supplies all previous scenes instead.

**Optional paper rules:** Before writing the plot, add `combat.json` to the adventure directory, for example `{"target_fights": 6}`. This enables the shared [reader rulebook](./rules.md) and its printed score sheet fields. The number guides the author, not the player. Setup dice are rolled once per interactive run. Readers resolve fights and in-story dice tests themselves.

## Generate and verify in one command

Use a **new name** and a prose file. This runs the normal pipeline without buying artwork, then loads the actual output with the shared player. The example checks the minimum type counts expected from the [short sample brief](./tests/fixtures/ferry_brief.md). For your own brief, omit `--expect-types` or supply your own expectations.

```powershell
python main.py --adventure FerryTrial --brief tests/fixtures/ferry_brief.md --complete --no-art --verify --expect-types food weapon weapon armour currency plot
```

`--brief` only seeds an empty destination. To resume, omit that option and its path. Verification checks links and state references across all passages, compares the inventory with the reviewed input, and prints every classification. It tries a visible opening choice and available sheet actions, including save/reload in a temporary directory. It distinguishes observed actions from skips; it does not play every route. A failed check exits non-zero.

To **force a new item classification** without rewriting scenes or repeating the state review:

```powershell
python main.py --adventure FerryTrial --classify-items --verify --expect-types food weapon weapon armour currency plot
```

The [classifier](./item_plan.py) reads the reviewed equipment and balances in `build/mechanics.json`, not a player's inventory. It sends the model only IDs, labels and brief context. No request is made for empty or fully overridden inventories. Ordinary builds reuse classifications until the model, inputs, [instructions](./prompts/items.md) or overrides change. A malformed answer gets one retry for unresolved IDs. Failure leaves the previous `state.json` and all saves alone. Fix the issue and rerun the stage. If the manuscript changed, rerun normal generation instead.

Optional author settings go in `items.json` beside the adventure brief. Use actual IDs, not labels. Both keys are optional:

```json
{"types":{"walking_staff":"weapon","map":"plot"},"equipped":{"weapon":"walking_staff","armour":["coat","helm"]}}
```

Types are `food`, `weapon`, `armour`, `currency`, `plot` or `none`. Use IDs of items actually owned at the opening. Both the weapon ID and the list of distinct armour IDs are optional. Without them, nothing starts equipped. A type never grants an item, changes a narrative requirement or awards a combat bonus.

## Play and check

The build has one data flow: **brief → plot → outline with opening → Markdown scenes → parsed choices → reviewed mechanics → classified state**. The opening in `outline.json` describes the situation before the first action, including any fixed or rolled scores, limits, possessions, balances, notes and private facts. Empty inventories and statless books are supported. No combat file is needed.

Normal generation writes `state.json` after a partial or complete build. It uses the parsed passage and choice IDs to bind sparse conditions, numeric thresholds, one-off grants, costs and discoveries. Starting items are granted once. Both readers and the explicit PDF use the same definition. The terminal and browser never call the model. State is reused while its inputs match; after editing the manuscript or extending it, rerun the generation command for the desired stage. A failed compilation does not replace the last valid definition. Review diagnostics identify ambiguous mechanics for the author.

**Breaking change:** Build new books in fresh directories. Old outlines, state files and saves are not imported. Play requires a matching definition. Saves belong to a specific build; start a new run after the source changes. The optional `--review-state` command reviews boolean rules without rewriting the story.

In the terminal choose by number. **B** goes back, **N** edits your own notes, **S** saves, **L** loads, **R** restarts and **Q** quits. Terminal progress and personal notes live in the adventure's own `saves/` directory, separate from browser progress.

| Command option | Result |
|---|---|
| `--play --debug` | Show the current passage ID and manuscript location while playing |
| `--check` | Report broken links, unreachable passages, endings, and recognised unwritten continuations without changing the manuscript |
| `--compile` | Export the passages and ordered choices to `build/gamebook.json` |
| `--graph` | Export the links to `build/gamebook.dot` (Graphviz format) |

These commands work offline. To edit a branch, keep its passage heading stable (for example, `## S01_start`) and put choices at the end as `- Follow the path. -> S01_path`. A standalone **The End** in bold Markdown closes that passage, not the whole scene.

## Play in a browser

The optional server runs one local game session and also serves an independent browser preview. Neither mode calls a model.

```powershell
python -m pip install -r requirements-api.txt
python main.py --adventure $book --serve
```

**Live book:** Open [http://127.0.0.1:8000/play](http://127.0.0.1:8000/play). Click, tap or keyboard-activate the ruby on the [closed cover](./docs/preview/closed-cover.png). The [title spread](./docs/preview/title-spread.png) waits for **Begin the adventure** or **Continue the adventure**. Begin rolls the character and saves the opening position once. Continue restores your last position without replaying it. Once reading, refreshing the same tab skips the opening for this server session. [Watch the opening](./docs/preview/book-opening.mp4).

Scroll inside the left page to reach choices in longer passages. Click, tap, or use Tab and Enter to choose. On the right, **Character** shows current and initial scores, equipment and balances. Switch to **Notes** with a click, tap or the arrow keys on a tab. Each list scrolls independently. Turning a page keeps your selected tab and scroll positions; switching tabs never advances the story. Refreshing shows the current passage without making a move. If disconnected, **Retry** reads the current view without resubmitting your choice.

**Character actions:** On the [Character tab](./docs/preview/sheet-armour.png), a burgundy sprig marks what you have equipped. Click a name or its gripping hand to equip it. The open hand takes it off without discarding it. You can carry one weapon ready and wear any number of different armour items. Choose a loaf to [preview the recovery](./docs/preview/sheet-food.png), or select an adjustable handwritten score to [deduct points](./docs/preview/sheet-reduce.png). Cancel or press Escape to leave it unchanged. Successful actions save your current position, replacing the previous save. The Rules spread is read-only.

**Game bookmark:** The [royal-blue ribbon](./docs/preview/bookmarks-reading.png) opens [three manual bookmarks](./docs/preview/bookmarks-empty.png) beside a read-only Adventure Sheet. Choose **Save here** and name the bookmark. Each [saved row](./docs/preview/bookmarks-populated.png) shows its own page, local time and available scores. **Load** replaces current progress without changing that bookmark. **Erase** deletes just that row. **Return** takes you back to the title or your exact reading position. [Begin again](./docs/preview/bookmarks-restart.png) discards current progress only. You can still load a bookmark from the title before starting over.

**Local progress:** Every successful choice and sheet action saves automatically, including endings. Close the browser or stop the server with Ctrl+C; run the same command again and choose **Continue the adventure**. No `--resume` flag is needed. The default directory is `saves/<adventure>/` at the project root, not inside the manuscript. Set `SAVE_ROOT` in [config.py](./config.py) to an absolute path or a project-relative directory. Back up `autosave.json` and `slot_01.json` through `slot_03.json` together. Keep the same adventure folder name. Browser saves are separate from terminal saves; there is no automatic migration. Use one server per adventure and save location.

A damaged or incompatible bookmark is marked unavailable; other bookmarks still work. If current progress cannot be read, back up the file first, then use **Game** to load a healthy bookmark or confirm **Begin again**. Changing presentation artwork does not invalidate saves. Changing mechanics or passage links can.

**Rules bookmark:** Adventures with `combat.json` have an [emerald ribbon](./docs/preview/rules-title.png) from the title page onwards. Select **Rules** to read the [shared rulebook](./rules.md) beside the [Adventure Sheet](./docs/preview/rules-open.png). Scroll the left page independently [to the end](./docs/preview/rules-end.png). Opening the rules before play leaves unrolled scores blank. **Return** always goes to the title; **Continue the adventure** restores your place.

After editing the shared rulebook, restart the server and reopen the book. No regeneration is needed. Keep `build/browser-source.txt` with the adventure: it lets browser play distinguish a rulebook edit from a changed manuscript. For older builds without this file, serve once with the original rules before editing them.

All tabs and the interactive API docs share one session. If another tab moves first, the book refreshes instead of applying an outdated choice.

**Open-book preview:** Go to [http://127.0.0.1:8000/preview](http://127.0.0.1:8000/preview). From section 17, follow the miner for a longer text-only passage or ask the innkeeper to see the sheet change. Click or tap a choice, or use Tab and Enter. Each choice [turns the page](./docs/preview/innkeeper-turn.mp4) from right to left, including the return to section 17. The sheet updates when the page lands. Enable reduced motion on your device to skip the animation. This is a fixed sample regardless of the adventure you serve: it never reads or advances the game, or writes a save. All artwork and fonts are local; no frontend build is required.

**Inspect the session:** Open [interactive API docs](http://127.0.0.1:8000/docs). Execute **GET /api/game**. If `started` is false and there is no storage problem, send **POST /api/begin** with the returned `revision` as the only JSON field. From the active view, copy a visible choice's `id` and the view's `revision`, then execute **POST /api/choice** with `{"choice_id":"S01_start:2","revision":0}`, substituting your actual values. Read the new passage and Adventure Sheet in the response. A stale revision returns HTTP 409; refresh the view before submitting again. Unavailable choices return HTTP 400.

### Character actions in /docs

Start with **GET /api/game**. `character.items` lists held IDs, labels, types and quantities, including tracked zero balances. `character.equipped` contains an optional `weapon` ID and an optional sorted `armour` array. Each item also reports its own `equipped` status. `character.actions` lists currently valid requests with deduction limits, destination slots or the actual capped recovery. Send **one** example at a time to **POST /api/action**, substituting the IDs and latest revision returned by your game:

```json
{"action":"reduce","id":"endurance","amount":4,"revision":0}
{"action":"consume","id":"rye_loaves","revision":1}
{"action":"equip","id":"hunting_knife","revision":2}
{"action":"unequip","id":"hunting_knife","revision":3}
```

Only reduction takes an amount. Each successful move increments the revision once and returns the refreshed view. Revisions are live concurrency tokens, not page numbers or saved move counts. Always copy the latest value.

### Bookmarks in /docs

**GET /api/bookmarks** returns `continuation`, any storage `problem`, the current `revision` and three manual slots. For each bookmark POST, send that revision, the integer `slot` (1 to 3) and its exact `token`, including for an empty slot.

| POST | Additional JSON fields |
| --- | --- |
| `/api/bookmarks/save` | `"name": "At the gate"` (1 to 48 characters); add `"replace": true` to overwrite |
| `/api/bookmarks/load` | `"confirm": true`; returns the restored game view |
| `/api/bookmarks/erase` | `"confirm": true`; returns the updated list |
| `/api/restart` | Send **only** `revision` and `"confirm": true`. Returns to the unstarted title. |

After a conflict or a lost reply, read both the game and bookmarks again before deciding what to do. Do not automatically repeat a write.

[Sheet rules](./gamebook/action_rules.py) use score IDs. Defaults allow lowering Endurance and Fortune to their minimum (zero if unspecified). At zero Endurance play ends; zero Fortune does not end play. Food restores up to four Endurance, never above the initial score. No target or no room means no consumption. Switching weapons leaves armour alone. Losing the last copy of an equipped item removes only that item from the loadout.

## Publish a PDF

Install the publishing dependencies once, then build from the current manuscript:

```powershell
python -m pip install "PyMuPDF>=1.24" "Pillow>=10"
python main.py --adventure $book --pdf
```

The default `--pdf-state standard` exports the authored manuscript to `adventures/<name>/build/gamebook.pdf` without adding mechanics. For a self-contained paper game, use:

```powershell
python main.py --adventure $book --pdf --pdf-state explicit
```

This produces `build/gamebook-explicit.pdf` with a setup sheet, the actual roll rules, separate amounts, arrival instructions, branch costs and requirements. Pencil marks called seals track visits, private conditions and one-time events. It never reads a player's save or rolls dice. With `--front-matter`, the generated setup replaces the decorative sheet in this edition only.

In either edition, each printed choice is also a clickable link. The exporter shuffles passages reproducibly (`--seed 47` by default), keeps the opening first in the story, and recalculates page references when the layout changes. No separate compile step is needed.

Digital quality is the default. Use `--pdf-quality draft` for a small proof, `--pdf-quality print` for higher resolution, or `--pdf-quality original` to keep source image resolution and encoding. An explicit profile adds its name to the output filename. Use `--pdf-lossless-interiors` for fine line work or `--pdf-image-report` to inspect embedded image sizes.

### Browser cover

The outline planner chooses the book title and a spoiler-free object from your brief. To review or change them before any image request, stop at `--until outline`, then edit `illustrations/cover.json` in the adventure directory. For example:

```json
{
  "title": "The Silent Harbour",
  "motif": "a weathered ship’s bell",
  "teaser": "The tide has turned."
}
```

The [inside front cover](./docs/preview/illustrated-endpaper.png) displays the unlettered painting from `--generate-front-art`, framed without cropping. You can also supply `front_matter/cover_art.png` directly. Without usable cover art, the book shows a rosette and monogram instead.

The teaser is optional. A title in the print front plan takes precedence; absent both, the reader uses the brief’s first top-level heading or the adventure name. To supply your own transparent PNG, place it in `illustrations/` and add `"image": "bell.png"` to the cover plan. Restart the server after editing.

The first manuscript build requests one square transparent emblem using the configured image model and quality, independently of interior slots. It caches the attempt under `illustrations/emblems/` by motif, including failures, so extending the book does not automatically retry a potentially charged request. A new motif can incur a new charge. Disable generation with `EMBLEM_ENABLED = False` or `ART_COUNT = 0`. Missing artwork uses a gilt monogram. Opening, refreshing and playing never call a model.

### Optional illustrations, cover, and Adventure Sheet

Plan art **after writing passages** so pictures can be anchored to actual scenes. Planning uses text requests; generating pictures is a separate paid step. Review the subject prompts in `illustrations/plan.json` before spending on images.

```powershell
python main.py --adventure $book --plan-art --count 4 --style pen_ink
python main.py --adventure $book --generate-art --limit 1
python main.py --adventure $book --pdf --illustrated
```

If the proof works, run `--generate-art` without a limit to fill the missing slots. Matching images are reused; replacing a paid illustration requires an explicit `--only PASSAGE_ID --regenerate`. The [style presets](./prompts/art_styles/) are editable.

Front pages are independent of interior art:

```powershell
python main.py --adventure $book --plan-front
# Inspect front_matter/plan.json and front_matter/how_to_play.md before generating art.
python main.py --adventure $book --generate-front-art
python main.py --adventure $book --pdf --illustrated --front-matter
python main.py --adventure $book --export-sheet
```

The finished edition is `build/gamebook-illustrated-front.pdf`; the standalone sheet is `build/adventure-sheet.pdf`. Edit the display title, byline, starting items, and writing areas in the front plan. You can skip front artwork and publish with a typographic cover and clean sheet. Reprinting, editing lettering, and rebuilding the PDF make no API calls.

## Reference

- [Configuration](./config.py): model selection, plot review, art defaults, and optional cost estimates.
- [Author prompts](./prompts/): editable instructions for planning, writing, and extraction.
- `python main.py --help`: all command-line options.
- `python -B -m unittest discover -s tests -p test_bookmarks.py`: check save compatibility, rollback, stale requests, branching and restart in temporary storage.
- `python -B tests/sheet_build.py tests/bookmarks.cjs`: test the Game ribbon in Chrome with a disposable local server. Set `SHEET_SHOTS` to capture the four bookmark screenshots.
- `python tests/sheet_build.py`: build a disposable book with offline author responses and test the interactive sheet against the real local API. Requires the API dependencies, Chrome, Node.js and `playwright-core` (install with `npm install --no-save playwright-core`). Set `SHEET_SHOTS` to a directory to capture the three example views.
- `python -m unittest discover -s tests -p test_items.py -v`: run the clean CLI pipeline with offline model responses, forced classification, action, save and API checks.
- `python -m unittest discover -s tests -p test_adventure_build.py -v`: exercise fresh builds, both routes, statless play and explicit PDF export with deterministic model responses.
