# Resume a saved project

In a new chat opened in the analysis project, ask:

```text
Load BioDataLedger from this project and tell me where we left off.
```

From the project directory, the agent can read the saved handoff in one command
with the updated Python client installed:

```sh
bdl-resume
```

Pass a project path to run it from elsewhere. The command prints JSON using
the same read-only lookup available in the native clients. For an existing live analysis, reuse its project
handle. The handoff reports the recorded purpose, the agreed next task and the
exact records cited for it. If the task is missing, ask the scientist what to
do next. A request for a summary only calls for reading.

```python
from biodataledger import ProjectBundle
p = ProjectBundle.open(project_dir)
print(p.resume())
```

```r
p <- BioDataLedger::ProjectBundle$open(project_dir)
p$resume()
```

Project instructions still apply. For example, Codex can load a project's
`AGENTS.md` at startup. If it names a study plan, follow that plan for the
scientific question and rationale when needed. Opening a BDL registry from a
path reads saved registry metadata. A project can have a saved next task even
when nobody has recorded its broader purpose.

## Resume after a crashed chat

A dead chat loses its context and its R or Python console. Record each step as
it finishes, so a new chat with an empty console can continue in one command.

After each step, pass the objects you want to recover together. Include any
object from an earlier step that the next task still needs. This replaces
separate `register_data` and `save` calls.

```r
p$checkpoint("Ran DESeq on the approved cohort", objects = list(dds = dds, res = res),
             next_task = "Volcano plot of res with padj < 0.05")
```

```python
p.checkpoint("Filtered low-count genes", objects={"counts": counts}, next_task="Normalize counts")
```

In the new chat run:

```sh
bdl-resume --session
```

The JSON reports recent steps and their IDs, current data, the selected
checkpoint, its saved objects and a restore script for each applicable language.
The checkpoint's task source shows whether the caller supplied the task or
carried an earlier task forward. The top-level task comes from the current
project registry. If a concurrent save conflicts, the open handle retains the
pending checkpoint. Reopen the project separately to see what was saved.
Reconcile the conflict before saving the original handle or retrying the step.

Run the script in the console, or call
`ProjectBundle$open(project_dir)$restore()` in R or
`ProjectBundle.open(project_dir).restore(globals())` in Python for the latest
checkpoint. Use an empty console to recover that set of objects on its own.
Restore verifies and loads all selected files before replacing any destination
bindings. Objects kept only in memory are lost with the console and must be
recomputed.

Use `bdl-resume --session --checkpoint CHECKPOINT_ID` to select an earlier step.
Use `bdl-resume --session --cumulative` to deliberately recover the latest
object of each name across steps. Older projects may report
`legacy_membership_unknown` when their history lacks exact checkpoint
membership. Cumulative recovery is available for these projects. Use the
reported revisions to check whether cumulative objects belong together.

## Retrieve the figure's verified plotting table

If the saved task cites one exact figure and asks about its plotting table, run
this from the project directory:

```sh
bdl-resume --figure-table
```

The JSON includes the figure revision, its single declared rendering-table
revision, path, recorded row unit, declared producer and both the registered and
observed SHA-256. A small UTF-8 CSV (up to 8 KiB) appears in
`figure_table.inline_csv.text`. For other formats or larger tables, check
`inline_csv.reason` and use the verified path if needed. The command also returns
the text, rationale and recorded status of explicitly cited decisions, including
superseded status and any unknowns or omissions.
It checks table bytes; the figure-to-table link and decision text are recorded
project claims.

For a calculation, call the command from the calculation itself. This example
runs it once and passes the verified data directly to Python's CSV reader.

```python
import csv
import io
import json
import subprocess

report = json.loads(subprocess.check_output(["bdl-resume", "--figure-table", project_dir]))
table = report["figure_table"]
if table["inline_csv"]["status"] == "included":
    rows = csv.DictReader(io.StringIO(table["inline_csv"]["text"]))
    # Calculate the requested quantity from rows here.
```

A missing or ambiguous figure, an unconfirmed rendering relationship, or failed
byte verification produces an error. Plain `bdl-resume` still reads metadata only.

## Save one agreed next task

When the scientist decides what comes next, include the task in the ordinary
save for the work already in progress. Here `figure_ref` is the exact reference
returned for the saved figure. The result and task share one transaction.

```python
p.save(next_task="Increase the axis labels. Keep the approved cohort and model.", refs=[figure_ref])
```

```r
p$save(next_task = "Increase the axis labels. Keep the approved cohort and model.", refs = list(figure_ref))
```

Use `save_and_confirm` with the same arguments if you need a write receipt.
An ordinary save without a new task preserves the recorded task.

BDL formats the citations and later resolves them in this project. If a
scientific decision has its own record, its exact ref can go in the same
list. Verify the evidence needed for the current task before using the file.
The saved project task describes intended work. An interrupted run has its own
execution evidence.

## Inspect a known input and output

With a client that provides `inspect_handoff`, open the saved project once.
Pass the exact DATA references from the handoff. From a designated live R
session, use its existing project handle.

```python
report = p.inspect_handoff(input_ref, output_ref)
```

```r
report <- p$inspect_handoff(input_ref, output_ref)
```

Read the verification status of each file before using it. A partial output
can still match its registered bytes after a failed run. Check
`execution_evidence.status` for the outcome recorded for that output and
`input_linkage.status` for the selected input's declared relationship.
The next task belongs to the project. Confirm that it applies to the ticket
being resumed. Earlier clients can use the procedure below.

For imported projects, receipt outcomes carry `untrusted_imported_claim`.
Preserve that qualifier when reporting a recorded start or terminal outcome.

## Earlier clients and live sessions

1. If the original R or Python kernel still runs, keep its live handles and
   unsaved scientific objects. Check the registry once with `status()`; do not
   restart the kernel, reload modules, or replace those handles merely to inspect
   the registry. That handle can contain pending edits or be stale after another
   writer saves; it is not a fresh inspection of saved state.
2. Before an intentional handoff, record an authorized next task with
   `set_context()` and, only when a real decision was made, `record_decision()`
   against its exact target refs. Save that meaningful batch once. These calls do
   not run automatically or capture an interrupted analysis.
3. In a new process, reopen the explicit project root and inspect `status()`.
   Earlier clients can read the full task with `p.summary()["next_task"]` in
   Python or `p$summary()$next_task` in R. Recover only the exact saved DATA, FIG, ANA, or DEC references needed for the
   saved next task. If an exact execution receipt exists, inspect it. A started
   or incomplete receipt leaves completion ambiguous; otherwise continue the
   authorized next task. Load scientific objects with their native loader after
   resolving the selected input; the registry does not serialize large live objects.

Python:

```python
from biodataledger import ProjectBundle

p = ProjectBundle.open(project_dir="[absolute project folder]")
print(p.status())
input_record = p.get_data(ref="[exact DATA ref]")
decision = p.get_decision("[exact DEC ref]")  # if relevant to the next task
# At an authorized handoff only:
# p.set_context({"next_task": "[specific next task]"})
# p.record_decision("[actual decision]", "[reason]", [input_record.ref])
# p.save_and_confirm()
```

R:

```r
library(BioDataLedger)

p <- ProjectBundle$open(project_dir = "[absolute project folder]")
print(p$status())
input_record <- p$get_data(ref = "[exact DATA ref]")
decision <- p$get_decision("[exact DEC ref]") # if relevant to the next task
# At an authorized handoff only:
# p$set_context(list(next_task = "[specific next task]"))
# p$record_decision("[actual decision]", "[reason]", list(input_record$ref))
# p$save_and_confirm()
```

`status()` describes the loaded registry handle, including unsaved registry
changes. It does not report arbitrary live objects in an R/Python kernel. Do not
call `save_and_confirm()` to make an interrupted run look complete: it commits all
pending registry edits on that handle.
