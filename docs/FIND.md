# Find data, script and params in one call

`bdl-find` exists so an agent never scans folders or greps scripts to work out
which data, code and parameters are the agreed ones. It reads the registry only,
never hashes data, and keeps its answers small.

## Two calls an agent needs

From the project directory:

```sh
bdl-find                     # startup brief, at most 2 KiB
bdl-find PCA for cohort B    # ranked matches, at most 4 KiB
```

In a live session use the open handle instead: `p.find()` and
`p.find("PCA for cohort B")` in Python, `p$find()` and
`p$find("PCA for cohort B")` in R. An R-only machine without the Python
client can run:

```sh
Rscript -e 'cat(jsonlite::toJSON(BioDataLedger::ProjectBundle$open(".")$find(commandArgs(TRUE)[1]), auto_unbox=TRUE, null="null"))' "PCA for cohort B"
```

### Startup brief (no query)

Returns the project name, purpose, saved next task, and one card for each
current dataset (`set_current` purpose, exact ref, path, file state). `changed`
lists up to 10 registered files that are missing, changed size or were modified
after they were recorded; `changed_total` counts all of them.

### Lookup (with a query)

Query words are matched against record names, roles, types, methods,
descriptions, paths, current purposes and recorded param names and values.
An exact purpose query returns its selected DATA revision first, including when a newer revision exists. Startup checks cover the latest active records and every exact DATA revision selected by purpose, counting each revision once. Remaining results rank by matched words, then figure before analysis before data, then
newest. Each item is a card with everything needed to run it:

| Field | Meaning |
| --- | --- |
| `ref` | exact `ID@revision` |
| `path`, `file` | the data or figure file and its state |
| `inputs` | exact input refs, paths and file states; null when inputs were never recorded, `[]` when declared empty |
| `rendering_inputs`, `rendering_relationship` | for figures, the recorded plotting tables with paths and file states (null when not recorded), and whether that link is `declared` or `unknown`; treat `unknown` tables as candidates, not confirmed |
| `generating_code` | for figures, the declared plotting script (path, snapshot, file state), or null |
| `dependencies` | for figures, declared files the script needs (`required_path`, exact ref, path, file state), or null |
| `code` | script path, retained snapshot path, and `match`, `changed` or `missing` against the recorded SHA-256 |
| `method`, `params` | as recorded on the analysis |
| `entry_point`, `seeds` | the function `run_analysis` called and the seeds it passed, when the record came from a run |
| `hits` | which query words matched |

`matched`, `omitted` and `truncated` show when there are more matches than
returned. If one card is too large for the budget, its `params` are dropped and
`params_omitted` is true; read them with `get_analysis(ref)`.

## What `file` means

`file_check` is `size_mtime`: a cheap check, not a hash. `unchanged` means the
size matches and the file was not modified after registration. `changed` means
the size differs. `modified_after_record` means the same size but a newer
modification time, which includes a harmless `touch`. Before a result depends on
the bytes, verify with `resolve_data(ref, verify="sha256")`. A stale entry is a
prompt to ask the scientist or register a new revision, not to go searching.

## Make BDL the first place the agent looks

Put this block in the analysis project's root instruction file. Posit Assistant
in Positron, Codex and VS Code Copilot read `AGENTS.md`; the older Positron
Assistant reads `agents.md` (the same file on macOS). For Claude Code, add a
`CLAUDE.md` containing `@AGENTS.md`.

```markdown
## Data and scripts: BioDataLedger first

- At the start of a chat run `bdl-find` once (in a live R or Python session,
  `p$find()` / `p.find()`). Use its current data refs and next task.
- Before starting any analysis or figure, run `bdl-find <plain words>` and use
  the returned data path, script, params and entry point as given.
- Do not search folders or read scripts to rediscover what bdl-find returned.
  Search only when bdl-find returns no match, or a file is `missing`/`changed`;
  then report that and ask before choosing other data.
- Do not call bdl-find every turn. Call it again only for a new task.
```

Claude Code can also inject the brief automatically with a SessionStart hook
in `.claude/settings.json`:

```json
{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo BioDataLedger brief:; bdl-find"}]}]}}
```

The leading `echo` matters: hook output that starts with `{` is read as hook
control JSON, not as context.

Other tools have no equivalent hook; the instruction file is the only lever.
