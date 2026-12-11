.bdl_lib_fields <- c("PURPOSE", "INPUTS", "OUTPUTS", "LIMITATIONS", "PARAMS")
.bdl_plot_table_tag <- "bdl-plot-table-output-2"

.bdl_lib_root <- function(library) {
  if (is.null(library) || !nzchar(library)) library <- Sys.getenv("BDL_SCRIPT_LIBRARY")
  if (!nzchar(library)) .fail("no script library: pass library or set BDL_SCRIPT_LIBRARY")
  normalizePath(path.expand(library), mustWork = TRUE)
}

.bdl_lib_scripts <- function(state, language = NULL) {
  latest <- attr(state, "record_index")$latest
  out <- list()
  for (rec in state$records) {
    if (rec$kind != "decision" || rec$revision != state$records[[get(rec$id, latest)]]$revision || !identical(rec$status, "active")) next
    h <- .helper_for_record(state, rec)$helper
    if (!is.null(h) && "bdl-script" %in% unlist(h$tags) && (is.null(language) || identical(h$language, language)))
      out[[paste(rec$name, h$language)]] <- list(rec = rec, helper = h)
  }
  out[sort(as.character(names(out)))]
}

.bdl_lib_state <- function(root) .validate(.read_json(file.path(root, ".nb_project_bundle", "project.json")))

bdl_scripts <- function(library = NULL, language = NULL) {
  unname(lapply(.bdl_lib_scripts(.bdl_lib_state(.bdl_lib_root(library)), language), function(x)
    list(name = x$rec$name, version = x$rec$revision, language = x$helper$language, purpose = x$helper$purpose,
         inputs = x$helper$contract$inputs, outputs = x$helper$contract$outputs,
         params = jsonlite::fromJSON(x$helper$contract$parameters, simplifyVector = FALSE), last_change = x$rec$details$reason)))
}

bdl_run_script <- function(project, name, inputs, params = list(), outputs = NULL, seeds = NULL, library = NULL) {
  parts <- strsplit(name, "@", fixed = TRUE)[[1L]]; name <- parts[[1L]]
  root <- .bdl_lib_root(library); raw <- .read_bounded(file.path(root, ".nb_project_bundle", "project.json"), .metadata_limit, "Library registry exceeds limit")
  lib <- .validate(.parse_json_bytes(raw))
  found <- .bdl_lib_scripts(lib, "R")[[paste(name, "R")]]
  if (is.null(found)) .fail(paste0("SCRIPT_NOT_FOUND: ", name, " (R); list with bdl_scripts()"))
  rec <- found$rec; h <- found$helper
  if (length(parts) > 1L) {
    rec <- .lookup_record(lib, .obj(project_id = lib$project$id, id = rec$id, revision = as.integer(parts[[2L]])))
    if (is.null(rec)) .fail("SCRIPT_NOT_FOUND: no such version"); h <- .helper_for_record(lib, rec)$helper
  }
  defaults <- jsonlite::fromJSON(h$contract$parameters, simplifyVector = FALSE)
  unknown <- sort(setdiff(names(params), names(defaults)))
  if (length(unknown)) .fail(paste0("PARAM_NOT_EXPOSED: ", paste(unknown, collapse = ", "), "; params: ", paste(sort(names(defaults)), collapse = ", ")))
  helper <- project$register_helper_from(list(ref = .make_ref(lib, rec), source_project = list(id = lib$project$id, location = root, current = FALSE),
                                               snapshot = list(revision = lib$state_revision, sha256 = .hash_raw(raw), imported = lib$imported)))
  project$save_and_confirm()
  snapshot <- project$get_helper(helper, verify = "snapshot")$verification
  if (!identical(snapshot$status, "pass")) .fail("retained script snapshot failed verification")
  label <- paste0(name, "@", rec$revision)
  refs <- lapply(inputs, function(x) if (is.list(x) || grepl("^[A-Z]+-[0-9]+@[0-9]+$", x)) project$get_data(ref = x)$ref else project$get_data(purpose = x)$ref)
  analysis <- project$register_analysis(label, refs, code = snapshot$files[[1L]]$path, method = label,
                                        params = replace(defaults, names(params), params), helper_refs = list(helper))
  if (is.null(outputs)) outputs <- list(list(path = paste0(name, ".pdf"), kind = "figure", type = name))
  if (.bdl_plot_table_tag %in% unlist(h$tags) && length(outputs) >= 2L &&
      all(vapply(outputs[1:2], .is_obj, logical(1))) &&
      identical(outputs[[1L]]$kind, "figure") && identical(outputs[[2L]]$kind, "result") &&
      !any(c("figure_sources", "rendering_output") %in% names(outputs[[1L]])))
    outputs[[1L]]$rendering_output <- 2L
  project$run_analysis(analysis, "run", outputs, seeds)
}

bdl_publish_script <- function(path, note, library = NULL) {
  path <- normalizePath(path, mustWork = TRUE)
  if (!grepl("\\.[Rr]$", path)) .fail("publish Python scripts with bdl-scripts publish")
  if (!is.character(note) || !nzchar(trimws(note))) .fail("a change note is required")
  root <- .bdl_lib_root(library)
  script <- new.env(parent = globalenv()); sys.source(path, envir = script)
  if (!all(vapply(c(.bdl_lib_fields, "run", "test"), exists, logical(1), envir = script, inherits = FALSE)))
    .fail(paste("script must define", paste(.bdl_lib_fields, collapse = ", "), ", run and test"))
  plot_table <- script$PLOT_TABLE_OUTPUT
  if (!is.null(plot_table) && (!.is_int(plot_table) || plot_table != 2L)) .fail("PLOT_TABLE_OUTPUT must be 2")
  work <- tempfile("bdl-script-test-"); dir.create(work); on.exit(unlink(work, recursive = TRUE), add = TRUE)
  tryCatch(script$test(work), error = function(e) .fail(paste0("TEST_FAILED: ", basename(path), ": ", conditionMessage(e))))
  lib <- if (dir.exists(file.path(root, ".nb_project_bundle"))) ProjectBundle$open(root) else ProjectBundle$create("Script library", root)
  target <- file.path(root, basename(path))
  if (!identical(normalizePath(target, mustWork = FALSE), path)) file.copy(path, target, overwrite = TRUE)
  name <- sub("\\.[Rr]$", "", basename(path))
  prior <- .bdl_lib_scripts(.bdl_lib_state(root), "R")[[paste(name, "R")]]
  contract <- list(inputs = script$INPUTS, parameters = as.character(jsonlite::toJSON(script$PARAMS, auto_unbox = TRUE, null = "null", digits = NA)),
                   outputs = script$OUTPUTS, example = paste0("bdl_run_script(project, '", name, "', list(REF), list(NAME = VALUE))"),
                   limitations = script$LIMITATIONS)
  ref <- lib$register_helper(name, language = "R", purpose = script$PURPOSE, contract = contract, source = basename(path),
                             function_name = "run", tags = if (is.null(plot_table)) list("bdl-script") else list("bdl-script", .bdl_plot_table_tag),
                             ref = if (is.null(prior)) NULL else .make_ref(.bdl_lib_state(root), prior$rec), reason = note)
  lib$save_and_confirm()
  list(name = name, version = ref$revision, language = "R", note = note)
}

bdl_outdated_scripts <- function(project, library = NULL) {
  lib <- .bdl_lib_state(.bdl_lib_root(library))
  current <- list(); for (x in .bdl_lib_scripts(lib)) current[[x$rec$id]] <- x$rec$revision
  state <- environment(project$save)$state; latest <- attr(state, "record_index")$latest
  recs <- Filter(function(r) r$revision == state$records[[get(r$id, latest)]]$revision, state$records)
  out <- list()
  for (rec in Filter(function(r) r$kind == "decision", recs)) {
    origin <- Filter(function(x) identical(x$kind, "helper_origin") && identical(x$ref$project_id, lib$project$id), rec$foreign_refs)
    if (!length(origin)) next
    o <- origin[[1L]]$ref
    if (is.null(current[[o$id]]) || o$revision >= current[[o$id]]) next
    runs <- vapply(Filter(function(a) a$kind == "analysis" && any(vapply(a$details$bl_helper_refs, function(h) identical(h$id, rec$id), logical(1))), recs), `[[`, "", "id")
    figures <- vapply(Filter(function(f) f$kind == "figure" && !is.null(f$analysis) && f$analysis$id %in% runs, recs),
                      function(f) paste0(f$id, "@", f$revision), "")
    out[[length(out) + 1L]] <- list(name = rec$name, used = o$revision, current = current[[o$id]], figures = as.list(figures))
  }
  out
}
