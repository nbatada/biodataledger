# Disposable native R checkpoint; invoke create and resume in separate Rscript processes.
main <- function() {
  args <- commandArgs(trailingOnly = TRUE)
  if (length(args) != 2L || !args[[1]] %in% c("create", "resume"))
    stop("Usage: Rscript examples/five_minute.R create|resume PROJECT")
  root <- path.expand(args[[2]])
  if (args[[1]] == "create") {
    if (file.exists(root) || !dir.create(root)) stop("Choose a new project directory with an existing parent")
    writeLines(c("sample,value", "S1,2", "S2,4"), file.path(root, "input.csv"))
    writeLines(c(
      "calculate <- function(inputs, params, seeds, outputs) {",
      "  DF_input <- read.csv(inputs[[1]])",
      "  total <- sum(DF_input$value)",
      "  writeLines(c('metric,value', paste0('total,', total)), outputs[[1]])",
      "  writeLines(paste0('<svg xmlns=\"http://www.w3.org/2000/svg\"><text x=\"10\" y=\"40\">Total: ', total, '</text></svg>'), outputs[[2]])",
      "}"), file.path(root, "analysis.R"))
    p <- BioDataLedger::ProjectBundle$create("Synthetic R checkpoint", root)
    input <- p$register_data("input.csv", "input", hash = TRUE)
    analysis <- p$register_analysis("Sum synthetic values", list(input), code = "analysis.R")
    receipt <- p$run_analysis(analysis, "calculate", outputs = list(
      list(path = "table-v1.csv", kind = "result"),
      list(path = "figure.svg", kind = "figure", type = "summary")))
    table <- receipt$outputs[[1]]$record_ref
    figure <- p$update_record(receipt$outputs[[2]]$record_ref,
      list(figure_sources = list(rendering_inputs = list(table), relationship = "declared")),
      "Record the table used for this display")
    writeLines(c("metric,value", "total,99"), file.path(root, "table-v2.csv"))
    p$register_result("table-v2.csv", receipt$run_ref, ref = table, hash = TRUE)
    p$save(next_task = "Review the saved total of 6 before changing the display.", refs = list(figure, input))
    print(p$resume())
  } else {
    p <- BioDataLedger::ProjectBundle$open(root)
    task <- p$resume()
    figure <- task$citations[[1]]$ref
    table <- p$get_info(figure)$rendering_inputs$items[[1]]$ref
    handoff <- p$inspect_handoff(task$citations[[2]]$ref, table)
    selected <- p$resolve_data(ref = table, verify = "sha256")
    stopifnot(table$revision == 1L, read.csv(selected$path)$value == 6,
              handoff$execution_evidence$status == "succeeded",
              handoff$execution_evidence$input_consumption == "unknown")
    print(task)
    print(handoff)
    cat(rawToChar(p$read_figure_source(figure)$content))
  }
}
main()
