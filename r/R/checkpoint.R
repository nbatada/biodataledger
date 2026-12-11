# Per-step checkpoints and restore of saved objects into a new, empty R console.
.checkpoint_key <- "session_object"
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
.checkpoint <- function(state, project, event, step, objects, next_task, refs) {
  if (!.design_text(step)) .fail("Step text required")
  if (!is.list(objects) || length(objects) && (is.null(names(objects)) || !identical(names(objects), make.names(names(objects), unique = TRUE))))
    .fail("objects must be a named list with unique syntactic names")
  folder <- project$get_output_dir("objects"); dir.create(folder, recursive = TRUE, showWarnings = FALSE)
  latest <- .checkpoint_latest(state, "rds")
  kept <- lapply(names(objects), function(name) {
    temp <- tempfile("object-", tmpdir = folder)
    saveRDS(objects[[name]], temp, compress = FALSE)
    digest <- .hash(temp)
    path <- file.path(folder, sprintf("%s-%s.rds", name, substr(digest, 1L, 12L)))
    if (!file.rename(temp, path)) .fail("Cannot publish checkpoint object")
    previous <- latest[[name]]
    ref <- if (!is.null(previous) && identical(previous$status, "active") && identical(previous$sha256, digest) &&
                identical(previous$locator, list(kind = "project", value = paste0("results/objects/", basename(path))))) .make_ref(state, previous) else
      do.call(project$register_data, c(list(path, .checkpoint_key, name = name, hash = TRUE),
                                       stats::setNames(list(list(name = name, format = "rds")), .checkpoint_key)))
    list(name = name, ref = ref, path = path)
  })
  event("checkpoint", reason = step)
  saved <- project$save(next_task = next_task, refs = refs)
  list(step = step, objects = kept, state_revision = saved$state_revision)
}
.checkpoint_restore <- function(state, resolve_data, envir) {
  if (isTRUE(state$imported)) .fail("IMPORTED_OBJECTS: restore loads only objects checkpointed in this project, not an imported archive")
  latest <- .checkpoint_latest(state, "rds")
  for (name in names(latest))
    assign(name, readRDS(resolve_data(ref = .make_ref(state, latest[[name]]), verify = "sha256")$path), envir = envir)
  invisible(names(latest))
}
