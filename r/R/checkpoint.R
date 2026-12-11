# Per-step checkpoints and restore of saved objects into a new, empty R console.
.checkpoint_key <- "session_object"
.checkpoint_manifest <- "checkpoint_manifest"
.checkpoint_latest <- function(state, format) {
  latest <- list(); revised <- list()
  for (rec in state$records) {
    info <- rec$details[[.checkpoint_key]]
    if (identical(rec$kind, "data") && is.list(info) && identical(info$format, format)) {
      revised[[rec$id]] <- rec
      if (rec$revision == 1L) latest[[info$name]] <- rec$id
    }
  }
  lapply(latest, function(id) revised[[id]])
}
.checkpoint <- function(state, project, event, task_text, step, objects, next_task, refs) {
  if (!.design_text(step)) .fail("Step text required")
  step <- iconv(step, to = "UTF-8")
  if (is.na(step)) .fail("Step must be valid UTF-8")
  if (is.null(next_task) && !is.null(refs)) .fail("refs require next_task")
  task <- if (is.null(next_task)) state$project$next_task else task_text(next_task, refs)
  if (!is.list(objects) || length(objects) && (is.null(names(objects)) || !identical(names(objects), make.names(names(objects), unique = TRUE))))
    .fail("objects must be a named list with unique syntactic names")
  folder <- project$get_output_dir("objects"); dir.create(folder, recursive = TRUE, showWarnings = FALSE)
  latest <- .checkpoint_latest(state, "rds")
  scratch <- tempfile("checkpoint-", tmpdir = folder)
  if (!dir.create(scratch)) .fail("Cannot create checkpoint staging directory")
  on.exit(unlink(scratch, recursive = TRUE), add = TRUE)
  payloads <- lapply(names(objects), function(name) {
    temp <- tempfile("object-", tmpdir = scratch)
    saveRDS(objects[[name]], temp, compress = FALSE)
    digest <- .hash(temp)
    path <- file.path(folder, sprintf("%s-%s.rds", name, substr(digest, 1L, 12L)))
    list(temp = temp, path = path, name = name, digest = digest)
  })
  for (object in payloads)
    if (!file.rename(object$temp, object$path)) .fail("Cannot publish checkpoint object")
  kept <- lapply(payloads, function(object) {
    name <- object$name
    path <- object$path
    digest <- object$digest
    previous <- latest[[name]]
    ref <- if (!is.null(previous) && identical(previous$status, "active") && identical(previous$sha256, digest) &&
                identical(previous$locator, list(kind = "project", value = paste0("results/objects/", basename(path))))) .make_ref(state, previous) else
      do.call(project$register_data, c(list(path, .checkpoint_key, name = name, hash = TRUE),
                                       stats::setNames(list(list(name = name, format = "rds")), .checkpoint_key)))
    list(name = name, ref = ref, path = path)
  })
  if (!is.null(next_task)) project$set_context(.obj(next_task = task))
  manifest <- .obj(checkpoint_id = .uuid(), step = step,
                   objects = .arr(lapply(kept, function(item) item[c("name", "ref")])),
                   next_task = task,
                   task_source = if (is.null(next_task)) "carried_forward" else "supplied")
  # Commit the manifest with the objects in the existing append-only history.
  event(.checkpoint_manifest, reason = .json(manifest))
  saved <- project$save()
  list(checkpoint_id = manifest$checkpoint_id, step = step, objects = kept, state_revision = saved$state_revision)
}

.checkpoint_records <- function(state, checkpoint_id, cumulative) {
  if (!is.logical(cumulative) || length(cumulative) != 1L || is.na(cumulative))
    .fail("cumulative must be boolean")
  if (cumulative) {
    if (!is.null(checkpoint_id)) .fail("checkpoint_id and cumulative are mutually exclusive")
    return(.checkpoint_latest(state, "rds"))
  }
  if (!is.null(checkpoint_id) && !.is_uuid(checkpoint_id)) .fail("checkpoint_id must be a UUID")
  for (entry in rev(state$history)) {
    if (identical(entry$action, "checkpoint") && is.null(checkpoint_id))
      .fail("CHECKPOINT_MEMBERSHIP_UNKNOWN: use cumulative = TRUE to recover legacy objects")
    if (!identical(entry$action, .checkpoint_manifest)) next
    manifest <- jsonlite::fromJSON(entry$reason, simplifyVector = FALSE)
    if (!.is_uuid(manifest$checkpoint_id) || !is.list(manifest$objects) ||
        !is.null(names(manifest$objects))) .fail("Invalid checkpoint manifest")
    if (!is.null(checkpoint_id) && !identical(manifest$checkpoint_id, checkpoint_id)) next
    records <- list()
    object_names <- character()
    for (item in manifest$objects) {
      if (!.design_text(item$name) || item$name %in% object_names || is.null(item$ref))
        .fail("Invalid checkpoint object")
      object_names <- c(object_names, item$name)
      record <- .record(state, item$ref)
      info <- record$details[[.checkpoint_key]]
      if (!identical(record$kind, "data") || !identical(info$name, item$name) ||
          !identical(info$format, "pickle") && !identical(info$format, "rds"))
        .fail("Invalid checkpoint object reference")
      if (identical(info$format, "rds")) records[[item$name]] <- record
    }
    return(records)
  }
  if (!is.null(checkpoint_id)) .fail("Unknown checkpoint_id")
  list()
}

.checkpoint_restore <- function(state, resolve_data, envir, checkpoint_id, cumulative) {
  if (isTRUE(state$imported)) .fail("IMPORTED_OBJECTS: restore loads only objects checkpointed in this project, not an imported archive")
  if (!is.environment(envir)) .fail("Restore requires an environment destination")
  records <- .checkpoint_records(state, checkpoint_id, cumulative)
  for (name in names(records)) {
    present <- exists(name, envir = envir, inherits = FALSE)
    if ((present && (bindingIsActive(name, envir) || bindingIsLocked(name, envir))) ||
        (!present && environmentIsLocked(envir)))
      .fail(paste("Cannot restore into destination binding", name))
  }
  loaded <- lapply(records, function(rec) {
    path <- resolve_data(ref = .make_ref(state, rec), verify = "sha256")$path
    readRDS(path)
  })
  if (length(loaded)) list2env(loaded, envir = envir)
  invisible(names(records))
}
