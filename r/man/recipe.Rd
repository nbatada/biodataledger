\name{bdl_recipe}
\alias{bdl_recipe}
\alias{bdl_rerun_figure}
\title{Look Up and Rerun a Figure's Recorded Recipe}
\description{
Return everything needed to redraw a figure in one call, or rerun its stored
code with changed recorded parameters.
}
\usage{
bdl_recipe(project, ref)
bdl_rerun_figure(project, ref, set, object_checks = list())
}
\arguments{
\item{project}{An opened \code{ProjectBundle}.}
\item{ref}{Exact figure reference, such as \code{"FIG-012@1"}.}
\item{set}{Named list of recorded params to change.}
\item{object_checks}{Live-object checks passed to \code{run_analysis}. Required, with
\code{OBJECT_CHECKS_REQUIRED} otherwise, when the original run checked live objects.
Use the recorded input refs and assay and layer selectors. Older receipts preserve
the input refs.}
}
\value{
\code{bdl_recipe} returns the figure ref and path, \code{rerunnable} and
\code{reason}, language, entry point, template and run refs, params, seeds,
code path with its snapshot path and digest, input refs and paths, outputs,
\code{upstream_not_rerun}, \code{rerun_of} and \code{object_checks_required}.
\code{bdl_rerun_figure} returns the new figure ref and path, the previous
figure ref, the template and receipt refs, all outputs and
\code{upstream_not_rerun}.
}
\details{
A figure is rerunnable when it is a registered output of a succeeded
\code{run_analysis} receipt whose template records params. A rerun stages a
new template revision with the merged params and a \code{figure_rerun} detail
naming the previous figure, then calls \code{run_analysis} on the stored code
snapshot with the original seeds and new sibling output paths
(\code{name-r2.ext}, \code{name-r3.ext}). Only recorded param names can be set;
others fail with \code{PARAM_NOT_EXPOSED}. Upstream steps are not rerun; their
producer refs are listed in \code{upstream_not_rerun}. Like
\code{run_analysis}, a rerun saves all pending edits.
}
\examples{
\dontrun{
p <- ProjectBundle$open("/absolute/project")
bdl_recipe(p, "FIG-012@1")
bdl_rerun_figure(p, "FIG-012@1", list(legend.position = "bottom"))
}
}
