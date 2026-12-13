# Screenshots

The README and the [User Guide](../../USER_GUIDE.md) use the screenshots in this folder. They show a
**demo library**, never a real one: 18 computational-pathology papers (11 published, 7 made up with
invented authors and institutions), with illustrative summaries, digests, concepts, Key Labs, surveys,
a topic primer and one generated sample PDF.

## Pages

Each address opens the page directly; **Then** lists what to do before capturing (the capture script
runs these steps for you). Captured at 1440 × 900 in the light theme.

| File | Address | Then | Shows |
| :--- | :--- | :--- | :--- |
| 01-digest.png | `/` | | Digests: the latest briefing |
| 02-search-library.png | `/?tab=library` | | Search & Library: filters and results |
| 02-library-modal.png | `/?tab=library&paper=chen2024uni` | | A paper's page: topics, collections, concepts, takeaway |
| 03-pdf-reader.png | `/?tab=library&paper=chen2024uni` | `click 'Read PDF'; wait 4000; click 'Figs'; wait 2000` | The in-app PDF reader with its side panel |
| 04-topics-labs.png | `/?tab=topics` | `click 'Key Labs (3)'` | Topics & Plans with a topic's Key Labs |
| 05-concepts-graph.png | `/?concept=whole-slide-foundation-models` | `click 'Local Graph'` | A concept page with its local graph |
| 06-surveys.png | `/?tab=surveys` | | Living Surveys |
| 07-settings-sources.png | `/?tab=settings` | | Settings: tracked journals |
| 08-queue-health.png | `/?tab=queue` | | Queue & Health |
| 09-add-concept.png | `/?tab=library&paper=chen2024uni` | `click 'Add a concept to this paper'` | A paper's **+ Add** concept box with suggestions |
| 10-topic-primer.png | `/?tab=topics` | `click 'Primer'` | A topic primer |

The app opens a page from `?tab=` (`digests`, `library`, `concepts`, `topics`, `surveys`, `queue`,
`settings`), `?concept=<slug>` and `?paper=<slug>`, so any page here can be bookmarked.

## Updating them

From a worktree or checkout with the frontend built (`cd frontend && npm run build`):

```bash
.venv/bin/python scripts/demo/seed_demo.py
```

```bash
scripts/demo/serve_demo.sh
```

Then, in another terminal:

```bash
node scripts/demo/screenshots.mjs
```

- `seed_demo.py` rebuilds the demo library in a temporary folder (pass a path to put it elsewhere);
  it never reads or writes your own library. It computes the papers' local embeddings, so concept
  suggestions and semantic search work; the first run on a new machine downloads the embedding model.
- `serve_demo.sh` serves it on <http://127.0.0.1:8767> without your `.env` keys or backups.
- `screenshots.mjs` opens every row above in headless Chrome or Edge and overwrites the PNGs here.
  `--only 05` captures just the rows whose file starts with `05`; `--base` points it at another port
  (never 8765, your live app). It needs Node 22 or later.

To add a screenshot, add a row to the table (the script reads it from this file) and link the PNG
from the guide. A page that needs new demo content needs it in `scripts/demo/seed_demo.py` too.
