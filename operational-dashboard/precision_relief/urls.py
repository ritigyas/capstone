from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView, TemplateView
from dispatch.assessment_views import demonstration_assessment
from dispatch.integrated_views import integrated_map, integrated_page, integrated_severity
from dispatch.report_pages import report_page
from dispatch.research_pages import research_page

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="command-dashboard-home")),
    path("command/objective-1/", TemplateView.as_view(template_name="dispatch/objective1.html"), name="objective-one"),
    path("admin/", admin.site.urls),
    path("api/", include("dispatch.urls")),
    path("command/", integrated_page, name="command-dashboard-home"),
    path("command/demo/<int:district_id>/data/", demonstration_assessment, name="demo-assessment"),
    path("command/<int:district_id>/", integrated_page, name="command-dashboard"),
    path("command/comparison/", report_page, {"page": "comparison"}, name="model-comparison"),
    path("command/accuracy/", report_page, {"page": "accuracy"}, name="model-accuracy"),
    path("command/research/", research_page, {"page": "research"}, name="research"),
    path("command/planning/", research_page, {"page": "planning"}, name="planning"),
    path("command/population/", integrated_page, {"page": "population"}, name="population-impact"),
    path("command/relief/", integrated_page, {"page": "relief"}, name="relief-demand"),
    path("command/route-optimization/", integrated_page, {"page": "routes"}, name="route-optimization"),
    path("command/validation/", integrated_page, {"page": "validation"}, name="integrated-validation"),
    path("api/integrated-assessment/<int:district_id>/map/", integrated_map, name="integrated-map"),
    path("api/integrated-assessment/<int:district_id>/severity.png", integrated_severity, name="integrated-severity"),
    path("command/references/", report_page, {"page": "references"}, name="model-references"),
]
