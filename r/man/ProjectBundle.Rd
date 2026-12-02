\name{ProjectBundle}
\alias{ProjectBundle}
\title{Create, open, and import an inspectable project bundle}
\description{Native R facade for a versioned local project registry. Registration records declared provenance; it never runs analysis.}
\usage{ProjectBundle}
\format{A list with \code{create(name, project_dir, purpose = NULL, raw_dir = NULL, metadata = NULL)}, \code{open(project_dir)}, and \code{import_zip(path, project_dir)}. Each returns a bundle object with snake_case methods.}
\details{\code{require_approved_figures(reason)} enables a staged project policy, persisted by \code{save()}. \code{figure_policy()} returns \code{"unrestricted"} or \code{"approved_renderers_v1"}. Guarded projects reject direct \code{register_figure} and \code{save_figure} calls, including copies. Use \code{render_figure(renderer, data = NULL, plot_args = NULL, panels = NULL, analysis = NULL, name = NULL, format = "png", width = 6, height = 4, dpi = 300)} to invoke a fixed native renderer and stage an exact FIG reference. Renderers are \code{pca}, \code{umap_split}, \code{violin_qc}, \code{group_comparison}, \code{heatmap}, \code{volcano}, \code{ma}, or \code{compose}. Settings are a plain named list matching native renderer arguments; supplied data, matrices, axes, plots and callbacks cannot appear in \code{plot_args}. For \code{heatmap}, pass a numeric matrix as \code{data}; other renderers use a plain data frame. Composition accepts a nonempty unnamed list of panels with \code{renderer}, \code{data} and optional \code{plot_args}; nested composition and split UMAP panels are unsupported. Its layout uses native \code{ncol}, \code{widths}, \code{heights} and \code{labels}. Outputs use unique managed folders, with PNG/PDF/SVG devices, width/height in inches (positive and at most 100), positive finite dpi at most 2400 and at most 100 million pixels. Rendering does not save other staged changes. The library-managed \code{details$renderer_receipt} records observed invocation settings, exact \code{export_settings} (format, width, height, inches and dpi), and the exact output digest, not scientific validity or acceptance. Strict FIG corrections allow names, lifecycle status and presentation metadata; receipts are immutable. No ordinary API disables the policy. Opening a project does not load optional plotting dependencies. Guarded registries use schema 0.4.0; older closed-field clients refuse them. See RENDERER_GUARD.md for the cross-language contract. \code{register_comparison_plan(name, mode, original, intended, criteria, reason, ref = NULL)}, \code{record_comparison_assessment(plan_ref, candidate, observations, reason, ref = NULL)} and \code{get_comparison(ref, scientific_acceptance_ref = NULL)} retain bounded comparison evidence, never scientific approval. See installed COMPARISONS_V1.md. \code{execution_history(analysis_ref = NULL, protocol_ref = NULL, limit = 10, offset = 0)} retrieves bounded recorded runs with qualified pairwise timing evidence. \code{execution_history_summary} accepts the same arguments for compact text. Registration, execution, dependency and protocol orders remain separate. See installed CHRONOLOGY_V1.md. \code{register_protocol(name, steps, reason, ref = NULL)} stages an ordered protocol revision pinned to existing analyses. \code{get_protocol(ref)} retrieves an exact protocol; \code{compare_protocol(ref, executions, approval_ref = NULL)} compares selected execution evidence without running code. Approval uses an exact scientific decision and remains unauthenticated. See installed PROTOCOLS_V1.md for fixed/data-dependent parameters and unknown evidence. \code{related_work(input_ref = NULL, query = NULL, limit = 5)} retrieves bounded related analyses by exact input or topic metadata, with exact input/result/figure refs and qualified provenance. Text candidates never imply scientific equivalence. See installed RELATED_WORK_V1.md for search scope, limits and unknowns. \code{record_scientific_decision(text, reason, subjects, scientific_status, supporting = NULL, contradictory = NULL, ref = NULL)} stages an exact DEC identity or revision with declared scientific status and evidence. \code{get_decision(ref)} retrieves a typed or legacy decision; approval remains unauthenticated. See installed DECISIONS_V1.md. \code{run_analysis(analysis_ref, entry_point, outputs = list(), seeds = NULL, verify_inputs = TRUE, verify_code = TRUE, object_checks = list())} explicitly executes one snapshotted native function, with durable started and terminal analysis revisions. \code{get_execution(ref)} retrieves an exact recorded receipt; \code{execution_summary(ref)} formats bounded text. See installed EXECUTION_V1.md for required function arguments, output descriptors, failures and evidence limits. \code{register_result(source, analysis_ref, ref = NULL, embedding = NULL, copy = FALSE, hash = FALSE)} stages an existing derived artifact by reference, with explicit optional copying/hashing. \code{check_result(ref)} explicitly validates bounded CSV evidence; native embedding selectors remain unmeasured. \code{dependencies(ref, direction, depth = 1, limit = 20)} queries bounded exact upstream/downstream metadata. See installed RESULTS_V1.md. \code{export_graph(ref = NULL, direction = "upstream", depth = 3, limit = 100, format = "dot", filters = NULL, offset = 0, style = "detailed", lineage_roots = NULL)} exports a bounded project page or focused exact lineage as DOT text or a structured report without reading payloads. Use \code{style = "presentation"} for styled DOT and optionally pass a list of exact DATA references or a character vector of exact DATA revisions as lineage roots. See installed GRAPH_V1.md. \code{check_object(object, ref = NULL, purpose = NULL, assay = NULL, layer = NULL)} is an R-only read-only prototype for an already-loaded generic list or optional Seurat object. It compares sample-qualified cell membership, metadata and selected assay/layer with registered DATA/DES and CSV authority references. Required FAIL or UNKNOWN yields BLOCKED. Printing the report distinguishes observations from declarations and lists unverified object origin, matrix values and downstream use. See the installed OBJECT_CHECK_V1.md for the interface and language-neutral report contract. \code{create} requires an existing project directory and refuses an existing registry. \code{open} reads without mutation. The returned object provides \code{check_object}, \code{read_figure_source}, \code{check_context}, \code{resolve_figure}, \code{save_figure}, \code{set_data_scope}, \code{resolve_data}, \code{register_data}, \code{register_analysis}, \code{register_figure}, \code{get_data}, \code{get_analysis}, \code{get_figure}, \code{find_figures}, \code{set_design}, \code{get_design}, \code{get_condition}, \code{get_levels}, \code{get_selected_levels}, \code{get_reference_level}, \code{get_replicate}, \code{check_design_metadata}, \code{get_design_summary}, \code{summary_text}, \code{set_current}, \code{set_context}, \code{update_record}, \code{record_decision}, \code{rebind_external}, \code{save}, \code{check}, \code{summary}, \code{status}, \code{preview_export}, and \code{export_zip}. \code{set_design} records a versioned declared study design; optional in-memory metadata checks condition and replicate columns without reading a file. \code{get_design} returns the current or exact historical revision. \code{summary_text(purpose = NULL)} returns the technical card. Printing shows recent analysis registrations, their exact linked outputs, the project folder, current input selections, and the latest active figure by registration. \code{help()} prints common commands and the loaded package version, registry revision and unsaved state. \code{recent_figures(limit = 3L, structured = FALSE)} selects the latest revision of each figure ID and retains only active records. It shows them by newest UTC registration time, with exact references and full file and folder paths. Unknown times come last. Ties and unknown times follow reverse stored order in the loaded registry, including imported registries. A metadata edit can change registration recency. Generation dates come from recorded presentation metadata. Use a limit of 1--20. Both helpers return invisible \code{NULL} when printing. Set \code{structured = TRUE} to receive a list with \code{items}, \code{total}, and \code{omitted}. Each item includes \code{name}, \code{ref}, \code{recorded_at}, \code{generated_on}, \code{path}, \code{directory}, and \code{availability_checked}. The overview and helpers use loaded metadata and leave availability unchecked. \code{status(compact = TRUE)} returns a read-only, JSON-serializable status bounded to 4096 UTF-8 bytes. By default it returns metadata only. \code{check_files = TRUE} explicitly inspects at most 100 distinct relevant file/code locators; \code{missing$unchecked} counts the rest. Ordinary getters report unknown availability until explicitly checked. \code{get_figure} accepts exact references or an unambiguous asset_id/path selector and optional revision; bare IDs with multiple revisions reject. \code{compact = TRUE} returns a bounded figure-source report. \code{find_figures(query = NULL, type = NULL, limit = NULL, offset = 0)} preserves the full named-list result when limit is NULL. Supply limit 1--20 for compact cards in a 4096-byte JSON page with items, matched, returned, offset, next_offset, omitted and truncated. Continue using next_offset on unchanged state; exact refs are never shortened. An oversized identity may be omitted with the cursor advanced. Use get_figure for selected details. Optional \code{figure_sources} declarations keep rendering inputs separate from the exact analysis. \code{read_figure_source} returns at most 1 MiB of verified preserved bytes; recorded snapshots never fall back to changed originals. Dependency completeness and execution remain unknown. \code{resolve_data(ref = NULL, purpose = NULL, verify, expected_scope = NULL, require_membership = FALSE)} requires exactly one selector and \code{verify = "sha256"}; it streams the selected file and rejects missing baselines or mismatches. \code{set_data_scope(ref, scope, reason, design_ref = NULL)} creates a DATA revision without moving current. \code{register_analysis} and standalone figures accept exact \code{design_ref} and \code{input_mode = "separate"} or explicit \code{"combined"}. Omitted design pins the project default once; explicit NULL records unknown context. \code{check_context(ref)} checks declarations only. \code{resolve_figure(ref, verify = "sha256")} checks recorded bytes before returning a path. \code{save_figure(source, type = NULL, ref = NULL, ...)} copies one existing saved figure into an exclusive managed revision; it does not execute plotting code or copy data. With ref, exact context is retained and analytical overrides reject. New analysis/figure registration stages schema 0.4.0 and requires clients >=0.5.0. Scope/design data require schema 0.3.0; earlier schemas remain readable. \code{save_and_confirm()} saves all pending changes and returns previous/new committed revision, transaction ID, scope, registry_written and persisted/no_changes status. A clean receipt does not check freshness; errors propagate with pending edits retained. Persistence does not imply scientific approval. Clean save has no disk writes; meaningful saves preserve stale-write and atomic-publication checks. It does not hash payloads or probe URIs. \code{status(compact = FALSE)} is unsupported. Analysis and figure detail views expose \code{evidence} and missing execution evidence. Registration records declarations; hashes, snapshots and imports never establish observed execution. Compact status and summaries report this boundary without scanning records or reading payloads. R registry creation, changed saves and imports require macOS. Other-platform writes are unsupported; some staging methods can create files before save rejects.}
\section{Find and reuse a registered file}{
Use \code{p$find_data(filename = "takeaways.md")} for exact filename candidates,
or \code{p$find_data(path = "notes/takeaways.md")} for a recorded location.
Each candidate includes its exact reference and role. For a retryable ordinary
file registration use \code{p$ensure_data("notes/takeaways.md", "takeaways")}.
Reuse checks the declaration and file digest. Save newly staged records normally.
}
\section{Resume a saved task}{
Use \code{p$save(next_task = text, refs = list(figure_ref))} to record an agreed
task with other pending work. \code{save_and_confirm} takes the same arguments.
In a new session, \code{ProjectBundle$open(project_dir)$resume()} returns the
recorded purpose, next task and citations. It reads loaded project metadata.
A missing task is reported as \code{no_recorded_task}.
}
\section{Explicit ID comparison}{
\code{compare_sample_ids(expected_ids, observed_ids)} is read-only and compares supplied sample, library, donor, or other same-namespace character IDs. \code{NULL} is absent evidence and returns \code{"UNKNOWN"}; \code{character()} is supplied empty evidence. Duplicate, blank, non-character, missing, or leading/trailing ASCII-whitespace IDs (space, tab, carriage return, newline) return \code{"INVALID"}, with no missing/extra result. Otherwise it returns \code{"MATCH"} or \code{"MISMATCH"} with exact missing/extra IDs and counts. It does not read files or records, establish biological membership, scientific validity, execution, or scientific approval. The repository guide \code{docs/TICKET_PILOT.md} gives a worked example.
}

\section{Project timeline}{
\code{timeline(view = "registration", order = "oldest", limit = 10, cursor = NULL)}
returns a page of exact record revisions by registration time. Use
\code{view = "runs"} for recorded wrapper start times and \code{order = "newest"}
for descending time. \code{timeline_summary} accepts the same arguments and
returns readable text. Times are in UTC. Rows with unknown or unqualified times
come last. Continue with the returned \code{next_cursor} on the same unchanged
loaded object. See installed CHRONOLOGY_V1.md.
}
\section{Name and find retained outputs}{
After registering a saved DATA or FIG, use
\code{set_presentation(ref, primary_topic, description, generated_on, topics = NULL, questions = NULL, uses = NULL, title = NULL, subtitle = NULL, reason)}
to stage its supplied labels, questions and use links. Pass the returned exact
reference to \code{output_name(ref)}. The generation date is supplied by the
caller; a presentation revision does not regenerate the file.
\code{find_outputs(topic = NULL, question = NULL, query = NULL, kind = NULL, document_id = NULL, limit = 20, offset = 0, historical = FALSE)}
searches recorded presentation metadata.
\code{resolve_named_output(topic, description)} makes one loaded-metadata pass over active latest DATA records for exact recorded primary-topic and description equality, then verifies only the selected file against its registered SHA-256. It rejects no match, ambiguity, missing digest, or changed bytes without substituting a similarly named output. The result has the exact reference, verified path, observed digest, and the declared producer reference and full name; absent producer evidence is explicit as unknown. It does not establish execution, scientific validity, or approval.
\code{inspect_handoff(input_ref, output_ref)} reads full project next-task text and loaded registry state, then independently verifies two caller-selected exact DATA revisions. It reports explicit per-file failures, declared producer/input linkage, and only a terminal receipt bound to the exact producer run and output. It does not recover sessions, run work, establish input consumption, scientific validity, or approval.
\code{get_info(ref, limit = 20, offset = 0)} inspects exact recorded sources
and immediate outputs. These queries do not check file availability.
\code{export_named_output(ref, destination_dir)} optionally verifies and copies
one retained file into an existing directory without replacing an existing path.
See installed OUTPUT_DISCOVERY_V1.md for paired examples and exact scope.
}

\section{Local browser snapshot}{
\code{view(path = NULL, open_browser = TRUE, limit = 5000L, preview_refs = NULL)}
writes a private local HTML file from loaded metadata and returns the path,
capture time, coverage, preview results, and any default browser launch error.
Omit the path for a private temporary file or choose a new path in an existing
directory. Relative paths are project-relative. Set \code{open_browser = FALSE}
to write the file without requesting a browser. The limit is 1--5000 exact
record revisions. An explicit list of up to 10 exact FIG refs enables bounded,
digest-verified previews. The snapshot can contain private metadata and image
bytes. Export leaves the registry and pending edits as they are. Writes are
supported on tested local macOS filesystems.

The Analysis log shows recorded analysis names, input and output filenames and
paths, with exact references available in provenance details. It captures newest
activity first and offers day, week (Monday start), and month grouping in the
viewing browser's local time zone. Registration time remains distinct from
recorded execution time; unknown times and omitted rows remain explicit.
Associated figures are not automatically observed execution outputs. File paths
are metadata, not an availability check. Figure previews remain opt-in.

The selected-analysis Dependencies view reuses bounded native upstream and
downstream graph reports. Names and safely encoded local file links expose
recorded inputs and related results, with exact revisions and typed relationship
qualifications retained. Qualified run receipts use their recorded producing-run
reference rather than a substituted latest revision. File availability and
integrity are unchecked; recorded graph relationships do not prove input
consumption, successful reproduction, or scientific acceptance.
}

\section{Chronological analysis inputs and outputs}{
\code{timeline(view = "analyses", order = "oldest", limit = 10L, cursor = NULL)}
returns a bounded page of exact analysis revisions and their named inputs,
outputs and downstream data consumers. Ordinary registrations and qualified
wrapper start times are labeled separately; unqualified run times remain unknown.
\code{timeline_summary(view = "analyses")} formats the same page. Default
\code{print(p)} shows the first four oldest entries, current selections and
figure location. Artifact timestamps are UTC registration times, not inferred
generation dates. Existing registration and runs views remain available.
See installed CHRONOLOGY_V1.md for bounds, exact refs and cursor behavior.
}

\section{Reusable helpers}{
\code{register_helper} records a reusable helper as a typed DEC revision. Source helpers pin one to 20 explicit source files and digests; package helpers pin package, version and function without source bytes. \code{find_helpers(query, sources = list(...))} searches the current ledger plus only explicitly named saved project registries, reports per-source coverage, and never executes or imports helpers. \code{register_helper_from(candidate)} validates the selected saved registry token and stages one local helper pin with declared \code{helper_origin} provenance; it never saves, merges or changes the source project. \code{get_helper(ref, verify = "none")} never executes code; \code{verify = "sha256"} checks current source bytes, \code{verify = "snapshot"} checks retained saved snapshots and returns their paths, and \code{verify = "identity"} checks an R package's loaded namespace or selected installed DESCRIPTION. \code{register_analysis(..., helper_refs = list(...))} preserves exact historical helper revisions as declared use. Generic updates may only change a typed helper's lifecycle status.
}

\section{Plotting table row units}{
Use \code{register_result(..., observation_unit = "cell")} to record a known row unit.
For a figure, \code{get_info(figure_ref)$rendering_inputs$items} lists the table
name, exact DATA reference and recorded unit for each rendering input. Missing units
are reported as unknown. See the installed RESULTS_V1.md and OUTPUT_DISCOVERY_V1.md.
}

\seealso{\code{\link{continuous_metadata}} for versioned sample-to-analysis metadata tables and checks.}
