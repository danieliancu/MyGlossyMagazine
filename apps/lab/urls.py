from django.urls import path

from . import views

urlpatterns = [
    path("", views.page, name="lab"),
    path("designs.json", views.designs, name="lab_designs"),
    path("example/<slug:look>/<str:name>", views.example, name="lab_example"),
    path("example/<slug:look>/", views.upload, name="lab_upload"),
    path("propose/<slug:look>/<str:name>", views.propose, name="lab_propose"),
    path("layout/<slug:template_id>.json", views.layout, name="lab_layout"),
    path("draft/<slug:design>/<slug:name>.json", views.draft, name="lab_draft"),
    path("align/", views.align, name="lab_align"),
    path("preview/", views.preview, name="lab_preview"),
    path("save/", views.save, name="lab_save"),
    path("rules/", views.general, name="lab_rules"),
    path("collection/<slug:look>/", views.collection, name="lab_collection"),
    path("audit/<slug:look>/", views.audit, name="lab_audit"),
    path("specimen/<slug:look>/", views.specimen, name="lab_specimen"),
]
