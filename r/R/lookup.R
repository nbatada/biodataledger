# One-call lookup: the startup brief and a ranked search returning data, script and params together.
.lookup_kinds <- c(figure = 0L, analysis = 1L, data = 2L)
.lookup_words <- function(x) unique(stringi::stri_extract_all_regex(stringi::stri_trans_casefold(x), "[a-z0-9]+", omit_no_match = TRUE)[[1]])
.lookup_file <- function(root, state, loc, size, created_at) {
  if (is.null(loc) || identical(loc$kind, "uri") && is.null(state$bindings[[paste0(loc$kind, ":", loc$value)]])) return("not_local")
  path <- tryCatch(.resolve(root, state, loc), error = function(e) NULL)
  info <- if (is.null(path)) NULL else file.info(path, extra_cols = FALSE)
  if (is.null(info) || is.na(info$size)) return("missing")
  if (!is.null(size) && info$size != size) return("changed")
  if (floor(as.numeric(info$mtime)) > as.numeric(as.POSIXct(created_at, format = "%Y-%m-%dT%H:%M:%SZ", tz = "UTC"))) "modified_after_record" else "unchanged"
}
.lookup_path <- function(root, state, rec) {
  path <- tryCatch(.resolve(root, state, rec$locator), error = function(e) NULL)
  if (is.null(path)) rec$locator$value else path
}
.lookup_input <- function(root, state, ref) {
  item <- .record(state, ref)
  .obj(ref = .ref_text(item), path = .lookup_path(root, state, item),
       file = .lookup_file(root, state, item$locator, item$size, item$created_at))
}
.lookup_code <- function(root, state, entry) {
  path <- tryCatch(.resolve(root, state, entry$locator), error = function(e) NULL)
  status <- if (is.null(path) || !file.exists(path) || dir.exists(path)) "missing" else if (identical(.hash(path), entry$sha256)) "match" else "changed"
  .obj(path = if (is.null(path)) entry$locator$value else path,
       snapshot = if (is.null(entry$snapshot)) NULL else file.path(root, entry$snapshot), file = status)
}
.lookup_card <- function(root, state, rec, purposes) {
  ref <- .ref_text(rec)
  card <- .obj(ref = ref, kind = rec$kind, name = rec$name)
  if (!identical(rec$kind, "analysis")) {
    card$path <- .lookup_path(root, state, rec)
    card$file <- .lookup_file(root, state, rec$locator, rec$size, rec$created_at)
  }
  if (identical(rec$kind, "data")) {
    producer <- rec$scope$transformation_ref
    card$role <- rec$role
    card$current_for <- .arr(purposes[[ref]])
    card["produced_by"] <- list(if (is.null(producer)) NULL else .ref_text(producer))
    return(card)
  }
  source <- if (identical(rec$kind, "figure") && !is.null(rec$analysis)) .record(state, rec$analysis) else rec
  if (identical(rec$kind, "figure")) {
    card["type"] <- list(rec$type)
    card["analysis"] <- list(if (is.null(rec$analysis)) NULL else .ref_text(rec$analysis))
  }
  card["method"] <- list(source$method)
  card["params"] <- list(source$params)
  card["inputs"] <- list(if (is.null(source$inputs)) NULL else .arr(lapply(source$inputs, function(x) .lookup_input(root, state, x))))
  card$code <- .arr(lapply(source$code, function(entry) .lookup_code(root, state, entry)))
  if (identical(rec$kind, "figure")) {
    sources <- rec$details[[.figure_sources_key]]
    declared <- if (.sources_known(sources)) sources$rendering_inputs else NULL
    card["rendering_inputs"] <- list(if (is.null(declared)) NULL else .arr(lapply(declared, function(x) .lookup_input(root, state, x))))
    card$rendering_relationship <- if (.sources_known(sources) && !is.null(sources$relationship)) sources$relationship else "unknown"
    selector <- if (.sources_known(sources)) sources$generating_code else NULL
    card["generating_code"] <- list(if (is.null(selector)) NULL else .lookup_code(root, state, .record(state, selector$record)$code[[selector$index + 1L]]))
    dependencies <- if (.sources_known(sources)) sources$dependencies else NULL
    card["dependencies"] <- list(if (is.null(dependencies)) NULL else .arr(lapply(dependencies, function(x) {
      item <- .lookup_input(root, state, x$ref); item$required_path <- x$path; item
    })))
  }
  if (!is.null(source$details$execution_receipt)) {
    card$entry_point <- source$details$execution_receipt$entry_point
    card["seeds"] <- list(source$details$execution_receipt$seeds)
  }
  card
}
.lookup_haystack <- function(state, rec, purposes) {
  fields <- list(rec$name, rec$role, rec$type, rec$method, rec$details$description, rec$locator$value)
  fields <- c(fields, as.list(purposes[[.ref_text(rec)]]))
  params <- rec$params
  if (identical(rec$kind, "figure") && !is.null(rec$analysis)) {
    a <- .record(state, rec$analysis)
    fields <- c(fields, list(a$name, a$method, a$details$description))
    params <- a$params
  }
  for (key in names(params)) {
    value <- params[[key]]
    fields <- c(fields, list(key, if (is.character(value) && length(value) == 1L) value else if (is.numeric(value) && length(value) == 1L) as.character(value)))
  }
  fields <- Filter(function(x) is.character(x) && length(x) == 1L && !is.na(x), fields)
  unique(unlist(lapply(fields, .lookup_words), use.names = FALSE))
}
.lookup_fit <- function(report, key, cards, budget) {
  fits <- function(r) nchar(.json(r), type = "bytes") <= budget
  report$omitted <- 999999L
  for (card in cards) {
    trial <- report; trial[[key]] <- .arr(c(report[[key]], list(card)))
    if (fits(trial)) { report <- trial; next }
    if (!is.null(card$params) && !length(report[[key]])) {
      card["params"] <- list(NULL); card$params_omitted <- TRUE
      trial[[key]] <- .arr(list(card))
      if (fits(trial)) { report <- trial; next }
    }
    report$truncated <- TRUE
  }
  report$omitted <- length(cards) - length(report[[key]])
  if (!fits(report)) .fail("lookup report exceeds its byte budget")
  report
}
.lookup_find <- function(root, state, dirty, query = NULL, limit = 5L) {
  if (!is.null(query) && !(is.character(query) && length(query) == 1L && !is.na(query) && nchar(query) <= 200L)) .fail("query must be text of at most 200 characters")
  if (!.is_int(limit, TRUE) || limit > 20L) .fail("limit must be an integer from 1 to 20")
  current <- state$current[sort(names(state$current), method = "radix")]
  purposes <- list()
  for (purpose in names(current)) {
    ref <- .ref_text(current[[purpose]]); purposes[[ref]] <- c(purposes[[ref]], purpose)
  }
  index <- attr(state, "record_index")$latest
  latest <- lapply(sort(ls(index), method = "radix"), function(id) state$records[[get(id, index, inherits = FALSE)]])
  latest <- Filter(function(r) r$kind %in% names(.lookup_kinds) && identical(r$status, "active") &&
                     is.null(r$details[[.helper_key]]) && is.null(r$details$execution_receipt), latest)
  extra_refs <- sort(setdiff(as.character(names(purposes)), vapply(latest, .ref_text, character(1))), method = "radix")
  candidates <- c(latest, lapply(extra_refs, function(ref) .record(state, ref)))
  if (is.null(query) || !nzchar(trimws(query))) {
    located <- Filter(function(r) !is.null(r$locator), candidates)
    changed <- list()
    for (r in located) {
      status <- .lookup_file(root, state, r$locator, r$size, r$created_at)
      if (status %in% c("missing", "changed", "modified_after_record")) changed[[length(changed) + 1L]] <- .obj(ref = .ref_text(r), file = status)
    }
    name <- .related_clip(state$project$name, 80L); purpose <- .related_clip(state$project$purpose, 300L); task <- .related_clip(state$project$next_task, 300L)
    text <- function(x) if (is.null(x$value) || !nzchar(x$value)) NULL else x$value
    report <- .obj(project = name$value, purpose = text(purpose),
                   next_task = text(task), registry_revision = state$state_revision,
                   unsaved = dirty, file_check = "size_mtime", checked = length(located), changed_total = length(changed),
                   changed = .arr(utils::head(changed, 10L)), current = .arr(),
                   truncated = name$clipped || purpose$clipped || task$clipped)
    cards <- lapply(names(current), function(purpose) {
      card <- .lookup_card(root, state, .record(state, current[[purpose]]), purposes); card$purpose <- purpose; card
    })
    return(.lookup_fit(report, "current", cards, 2048L))
  }
  terms <- sort(.lookup_words(query), method = "radix")
  scored <- list()
  selected <- current[[trimws(query)]]
  selected_ref <- if (is.null(selected)) NULL else .ref_text(selected)
  for (r in candidates) {
    words <- .lookup_haystack(state, r, purposes)
    hits <- Filter(function(t) t %in% words || nchar(t) >= 3L && any(startsWith(words, t)), terms)
    if (length(hits) || identical(.ref_text(r), selected_ref)) scored[[length(scored) + 1L]] <- list(rec = r, hits = hits)
  }
  if (length(scored)) {
    field <- function(f) vapply(scored, f, if (is.character(f(scored[[1]]))) character(1) else numeric(1))
    scored <- scored[order(vapply(scored, function(s) !identical(.ref_text(s$rec), selected_ref), logical(1)),
                           -field(function(s) length(s$hits)), field(function(s) .lookup_kinds[[s$rec$kind]]),
                           field(function(s) s$rec$created_at), field(function(s) s$rec$id), field(function(s) s$rec$revision),
                           decreasing = c(FALSE, FALSE, FALSE, TRUE, TRUE, TRUE), method = "radix")]
  }
  report <- .obj(query = query, terms = .arr(terms), matched = length(scored), file_check = "size_mtime", items = .arr(), truncated = FALSE)
  cards <- lapply(utils::head(scored, limit), function(s) {
    card <- .lookup_card(root, state, s$rec, purposes); card$hits <- .arr(s$hits); card
  })
  report <- .lookup_fit(report, "items", cards, 4096L)
  report$omitted <- length(scored) - length(report$items)
  report$truncated <- report$truncated || report$omitted > 0L
  if (nchar(.json(report), type = "bytes") > 4096L) .fail("lookup report exceeds its byte budget")
  report
}
