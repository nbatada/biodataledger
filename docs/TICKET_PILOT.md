# Measure a scientific ticket

Use this pilot for one question: how much time, rework and review does it take to get a figure you can accept? A project manager or scientist records ticket dispatch. The implementer records source retrieval, measurements and deliveries. The scientist reviews the figure and records the disposition. A fresh process can continue the same ticket. Keep the ticket identifier anonymous if you expect to share results.

## First project

Install the pilot on the computer where the analysis runs. In the intended Python environment:

```sh
python -m pip install --upgrade "git+https://github.com/nbatada/biodataledger.git@main#subdirectory=python"
```

For a fixed version, replace `main` with the full commit SHA for 0.22.0. The pilot needs Python 3.9 or newer with BioDataLedger installed. Use a fresh environment for this optional command. Your existing R console can remain open and continue using its loaded objects. All examples below are terminal commands unless labelled R. Check your selected interpreter with:

```sh
python -c 'import biodataledger; print(biodataledger.__version__)'
python -m biodataledger.pilot --help
```

Start with three to five ordinary tickets covering a straightforward task and at least one figure revision. Let corrections occur naturally. Choose a new log path per ticket in a private directory **outside** any measured data or results folder. Use the same log for the entire ticket, including retries. A returned log can reveal the ticket ID, references, locations and user-entered text. Share a reviewed summary first.

## Record a ticket

From an existing project working directory, choose a private location for the log.
Use the same terminal variables in the commands below, or give their absolute
values to the agents. The analytics receipt is separate from the scientific registry.

```sh
mkdir -p "$HOME/bdl-ticket-pilot"
ticket="$HOME/bdl-ticket-pilot/T001.json"
python -m biodataledger.pilot start --path "$ticket" --ticket T001 --arm bdl
```

For a paired trial add `--pair redraw-01` at start in both arms and use
`--arm baseline` for the Git/manifest copy. For optional storage measurements
add `--disk /absolute/path/to/results` at start. Choose a stable directory that
already exists and excludes the ticket log. A large folder traversal takes time;
select the same scope and endpoint measurements in both arms.

Once the implementer has retrieved the requested source, and again when it delivers
the actual figure, record those milestones. Replace the illustration references.

```sh
python -m biodataledger.pilot locate --path "$ticket" --evidence 'FIG-001@1'
python -m biodataledger.pilot deliver --path "$ticket" --evidence 'FIG-001@2'
```

If you request a correction to the original brief, the implementer continues this ticket:

```sh
python -m biodataledger.pilot correct --path "$ticket" --reason 'Original request specified larger labels'
python -m biodataledger.pilot deliver --path "$ticket" --evidence 'FIG-001@3'
```

When you accept the latest delivery, record that decision immediately. Omit
`--active-review-seconds` if you did not time your active reading and review.
Record each measured amount once. Supply units in usage and cost labels, such
as `--usage input_tokens=5400` or `--cost USD=0.12`, only when the value is known.

```sh
python -m biodataledger.pilot accept --path "$ticket" --decision accepted --active-review-seconds 42
python -m biodataledger.pilot summary --path "$ticket"
python -m biodataledger.pilot_report "$ticket" --out "$HOME/bdl-ticket-pilot/T001-review.html"
```

Open the HTML in a browser. For a compact comparison, pass multiple ticket paths
to `pilot_report` before `--out`. Choose a new file name each time.

## Measure selected resources

**Rscript or Python batch.** For an already authorized analysis command, use
`measure` in place of the normal launch. This actually executes the command
once. Its stdout and stderr go to their usual destinations. Use an open ticket.

```sh
python -m biodataledger.pilot measure --path "$ticket" -- Rscript --vanilla analysis.R
```

The recorded interval is the selected command's elapsed time. Supported systems
also report OS-accounted child CPU time, peak resident memory and block operations.
The operating system determines the accounting for children and subprocesses.
Block operations have units of operations, not bytes. File cache, concurrency and
runtime startup affect comparisons. The ticket duration also includes time outside
the command. A failed command still counts toward the attempt.

**Existing R console.** Run `Sys.getpid()` in that console. From a terminal, take
an explicit reading before and after a selected operation; replace 12345 with
the reported PID and keep the ticket open:

```sh
python -m biodataledger.pilot sample --path "$ticket" --pid 12345
```

The difference between readings includes other activity in that R process. A
sample can miss a transient peak. Keep the same R process throughout a ticket,
record its starting size and note other heavy applications. When the OS denies
a reading, retain the unknown. To investigate overall laptop pressure, attach a
separate observation of system memory pressure or swap from Activity Monitor.
The pilot does not estimate these quantities from RSS.

Use the JSON summary for resource details and the HTML table for a quick review.
Look at starting storage, ending storage and their signed difference. A growing
results directory can be desirable if keeping plotting inputs avoids expensive
recomputation. Logical file sizes do not measure physical disk allocation, total
I/O or exclusive ownership by the ticket.

## Count the agent's own work

Ticket milestones show elapsed time. The agent's session log shows where that
time and the tokens went. After the last delivery, point the ticket at the log:

```sh
bdl-pilot agent-log --path "$ticket" --log ~/.codex/sessions/2026/12/11/rollout-....jsonl
```

Codex rollouts and Claude Code transcripts (`~/.claude/projects/.../*.jsonl`) are
read. Subagent logs are found automatically. Only records between `start` and the
last `deliver` count. The ticket stores agent busy seconds, prompts, model
responses, input, cached input and output tokens, and tool calls by kind:
`search` (rg, grep, find, ls), `read` (cat, head, sed, tail), `run` (Rscript, R,
python), `edit`, `bdl` (any bdl command or ProjectBundle use), `agents`, `web` and
`other`. A command counts as `bdl` only when it runs a `bdl-*` program or
calls the BDL API from R or Python; searching for or reading BDL files does not. Command text is never stored. Run it again to replace the reading.
Without `--path` it prints the reading for any window (`--since`, `--until`),
which profiles past sessions.

Kinds come from the program name, so `python -c` that only reads a file counts as
`run`. Codex busy time is the part of each turn inside the window, so the turn in
which the agent delivers counts up to the delivery. Claude Code busy time runs
from each typed prompt to the last record before the next one.

BDL's cost is inside the BDL arm's numbers: its startup context, every `bdl` call
and every character it returns are counted like any other work. The paired table
in `pilot_report` therefore shows net change, after overhead, for agent time,
tokens, search and read calls, and time to accepted delivery.

## Review card

Put the revised figure or visual difference first. Keep the text below it short enough to support a decision.

| Show | Example of what to return |
| --- | --- |
| Result and change | Exact FIG revision; larger labels only |
| Retained input | Exact result-table revision and analysis or plotting source behind it |
| Scientific check | Approved and observed donor set, or the specific unverified step |
| Reuse | Plotting function and exact version; upstream computation rerun zero times if supported by evidence |
| Decision needed | Accept, request a correction to the original ticket, or open a new ticket for a change in preference |

The pilot records milestones. Use the ordinary BDL figure lookup, rendering sources, helper references and execution receipts for the scientific evidence. A manifest workflow can attach its own identifiers. A ticket marked accepted records a reviewer's decision. A missed donor or changed parameter can still require independent checking.

## Compare two workflows

For a project-information question, measure **time from dispatch to the first
correct, evidence-backed answer**. Before dispatch, write down what would settle
the question. For a figure, this might be the exact rendering table and its
verified digest. For a restart, it might be the saved next action, both file
checks and the receipt bound to the output. An evidence-backed “unknown” can
satisfy a question when the required evidence is absent. Keep lookup and restart
results separate.

Log each answer with `deliver --evidence`. Have a reviewer check the answer
against the agreed sources. Use `correct` for a missing check or a wrong answer
and keep the original clock running. Count deliveries from one. If delivery
two was the first to pass, save a scored summary with the reviewer's evidence
reference. Choose a new output filename for each review.

```sh
bdl-pilot summary --path "$ticket" --first-correct-delivery 2 \
  --review-evidence "review.md#checked-digest" > lookup-review.json
```

`time_to_first_correct_answer_seconds` measures dispatch to that delivery.
Use `--first-correct-delivery none` with the review reference if none passed.
The number stays unknown for an unresolved or unreviewed question. The score
records the reviewer's judgment in the returned summary. The original log
retains its delivery and acceptance history. In earlier installs, subtract the
`start` timestamp from the earliest passing `deliver` in the summary's `events`.

1. Give both arms the same model and effort, skill, plan, selected data and parameter requirements, plotting library, saved tables and validation checks. Record model/version and process mode with your evaluation notes. Arm A uses Git plus a manifest. Arm B adds the ledger. Run the pilot in both.
2. Try a fresh-chat lookup starting from a figure, a cosmetic redraw, then a theme change affecting two related figures and leaving a third figure alone. Use matched project copies and alternate the order across repeated trials. Check the exact source and output, correct first delivery, unexpected reruns, wrapper use and unaffected output. Include one deliberate mismatch only in a separate synthetic control.
3. Compare lookup and resumption times using the evidence check above. For a redraw or other production ticket, also compare time to the delivery ultimately accepted, time to the decision, corrections and active review time. Include rejected, open and unresolved tickets in the denominator with their status. If a preference changes after delivery, start another ticket.
4. Include the cost of retaining the inputs, code and results at the outset. Record one-time setup separately, as well as the number of revisions over which that setup pays off. Compare wall time while waiting for the agent separately from human active minutes and cloud bills. Use provider-reported tokens and cost if available. Mark missing metrics unknown.

### What to return

For each ticket, share the summary, anonymous task label, workflow arm, model and effort, fresh/live process mode, expected and actual changed outputs, upstream rerun count if known, and a short note on your review or any error. Include the original acceptance conditions and how you checked them. If possible, include both an easy ticket and a correction or unresolved ticket. Review all paths, text and scientific identifiers before sharing. Raw data and full chats are unnecessary for the first assessment. With one observational arm we can identify delay or rework; a matched comparison is needed to attribute a saving to BDL.

## Use this with the agents

For a saved figure, give the implementer a starting point at dispatch. In the
BDL arm, paste the following read-only lookup into the brief with the actual
project folder and the full reference returned when the figure was registered.
Use the Python environment with BioDataLedger installed. The exact reference
also checks that the recipient opened the intended project. In the baseline
arm, supply the matching project folder, figure path and manifest or receipt
path. Include preparation time when comparing the two handoffs.

```python
from biodataledger import ProjectBundle

p = ProjectBundle.open(project_dir="[absolute project folder]")
print(p.status())
figure_ref = {"project_id": "[project UUID]", "id": "[figure ID]", "revision": 1}
figure = p.get_figure(figure_ref, compact=True)
print(figure)
for input_ref in figure["analytical_inputs"]:
    print(input_ref, p.get_data(ref=input_ref).path)
```

Replace all three reference fields, including the example revision. If lookup
fails, report the error before drawing conclusions about the figure.
For a dataset-version question, compare the version required by the study with
the version recorded in the source data tied to the figure. For example, check
the input file against the run receipt and inspect its `dataset_revision`
column when present. A ledger revision
such as `DATA-001@1` identifies a registry record. If the source version cannot
be established, report it as unknown.

### Check which samples contributed to a figure

For each comparison, take the expected IDs from the scientist's approved
comparison manifest. Take the observed IDs from the exact plotting input or
analysis output that records the libraries contributing to that panel. Use one
ID per library on each side. A project-wide sample sheet alone cannot establish
either list. An aggregate plot table may need a linked membership manifest.

With a local build that includes `compare_sample_ids`, compare the two lists
in the loaded project. Supply the exact DATA refs for the two retained CSVs
as `comparison_ref` and `panel_membership_ref`. Each CSV in this example has
one row per library and a `library_id` column.

```python
import csv

expected_path = p.resolve_data(ref=comparison_ref, verify="sha256").path
observed_path = p.resolve_data(ref=panel_membership_ref, verify="sha256").path

def read_library_ids(path):
    with path.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        if (reader.fieldnames or []).count("library_id") != 1:
            raise ValueError("Expected one library_id column")
        return [row["library_id"] for row in reader]

expected = read_library_ids(expected_path)
observed = read_library_ids(observed_path)
print(p.compare_sample_ids(expected_ids=expected, observed_ids=observed))
```

In an existing R session, use its project handle (for example,
`p <- session$project()`). Read both ID columns as character to preserve
leading zeros.

```r
read_library_ids <- function(ref) {
  path <- p$resolve_data(ref = ref, verify = "sha256")$path
  table <- read.csv(path, colClasses = "character", na.strings = character(),
                    check.names = FALSE)
  stopifnot(sum(names(table) == "library_id") == 1L)
  table[["library_id"]]
}
p$compare_sample_ids(read_library_ids(comparison_ref),
                     read_library_ids(panel_membership_ref))
```

If a source is unavailable, pass
`None` or `NULL` for that side. Include the two source references with the
comparison on the review card. Matching IDs establish agreement between those
lists. The link from each list to the requested ticket and figure still needs
its own evidence.

Give the same brief instructions to the manager and implementer. Set the ticket path and acceptance conditions for this task first.

```text
The scientist has enabled ticket timing for this task. The manager starts the
ticket at dispatch. Reuse the same local ticket path in the implementer chat.
For a saved figure, start with the exact lookup or manifest path supplied with
this brief. Report lookup errors and check the source evidence for the question.
Record lookup when you identify the requested exact source. Record delivery
when the figure and review card reach the scientist. Keep each correction on
the same ticket. Leave the decision open until the scientist gives it.
Preserve the intended data, plot-input revision and helper version. For a
cosmetic change, count any upstream rerun and explain why it was necessary.
Return the figure first and the short review card beneath it.
```

## Reading the measurements

- A ticket without a scientist disposition remains open. Rejection and an unknown final assessment should remain visible when comparing arms. The event times reflect when someone recorded the milestone. Record them immediately and use the same clock for the ticket.
- The final delivery-to-acceptance interval may include waiting, scheduling and other work. For active review, use a timer or a reported estimate labelled as such. Human attention, discomfort or frustration cannot be inferred from token count.
- Record known token counts and costs as **increments** at start or disposition. If you have a cumulative total, enter it only once. Use distinct labels for input/output tokens and currency. Leave them absent when your provider supplies no reliable totals.
- Start and finish disk snapshots capture totals for the chosen scope. A delta combines changes by every writer to that directory. Use comparable quiet folders. Do not sum overlapping scopes. OS accounting may report zero block operations when files were cached.
- A visual improvement is a measured outcome only when reviewed. A review card claiming zero upstream reruns or use of a trusted function needs corresponding evidence from a controlled command, harness or selected native receipt. Mark unavailable evidence unknown.

## Install from a local build

In a new Python environment (or in the terminal already prepared for the pilot),
install the wheel with `python -m pip install /absolute/path/to/biodataledger-0.22.0-py3-none-any.whl`.
The installed `bdl-pilot` and `bdl-pilot-report` commands are short forms of
the Python module commands above. R analyses can use the same terminal pilot without
any modification to the R package or live objects. To use the accompanying R client,
install its tarball into your chosen project library and check the loaded namespace
in a fresh R process. Keep live sessions with pending work open during installation.

Ticket files stay on the machine running the pilot until you explicitly transfer them.
On a headless server, copy the generated HTML to your laptop to open it offline.
Use server-local storage for ticket writes. Shared network-volume locking and concurrent writes across hosts are unqualified.
The standalone pilot can surround an Rscript command on Linux. The native R registry still requires macOS for create, changed save and import.

## If a measurement was interrupted

Inspect the ticket summary before doing anything else. A measurement reservation
with no result means the instrument has no confirmed exit status or resource
totals. Check that the original measurement and any child command have stopped.
Then run `bdl-pilot abandon-measure --path "$ticket" --reason "Confirmed stopped" --confirmed-stopped`. A known live measurement owner on the same host blocks recovery.
Never retry the scientific command merely to repair the log. A stale ticket-write
lock should be inspected by the operator after confirming that no writer is active.
Missing measurements stay unknown.

For cost and timing comparisons, use one machine clock per ticket. Backward clock
steps invalidate affected intervals; forward adjustments can inflate durations.
Use matched machines and comparable cache/load conditions. Child process elapsed
time uses a monotonic clock. Disk measurements count logical bytes at two selected
endpoints and can miss temporary files that appear and disappear between them.
