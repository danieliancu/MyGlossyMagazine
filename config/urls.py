from django.urls import path

from apps.access import views as access
from apps.jobs import views as jobs
from apps.magazines import views

urlpatterns = [
    path("", views.home, name="home"),
    path("new/", views.new, name="new"),
    path("new/create/", views.create, name="create"),
    path("help/", views.help_page, name="help"),
    path("magazines/", views.all_magazines, name="all_magazines"),
    path("magazines/for/<slug:who>/", views.someone_shelf, name="someone"),
    path("magazines/<slug:slug>/", views.collection, name="collection"),
    path("example/<slug:design>/<str:name>", views.example, name="example"),
    path("magazine/<uuid:pk>/", views.magazine, name="magazine"),
    path("magazine/<uuid:pk>/upload/", views.upload, name="upload"),
    path("magazine/<uuid:pk>/build/", views.build, name="build"),
    path("magazine/<uuid:pk>/story/", views.story, name="story"),
    path("magazine/<uuid:pk>/choose/", views.choose, name="choose"),
    path("magazine/<uuid:pk>/photos/", views.photos, name="photos"),
    path("magazine/<uuid:pk>/photos/<uuid:photo_pk>.jpg", views.photo_image, name="photo_image"),
    path("magazine/<uuid:pk>/analysis.json", views.analysis, name="analysis"),
    path("magazine/<uuid:pk>/text/<uuid:unit_pk>/", views.text, name="text"),
    path("magazine/<uuid:pk>/rewrite/<uuid:unit_pk>/", views.rewrite, name="rewrite"),
    path("magazine/<uuid:pk>/barcode/<uuid:unit_pk>/", views.barcode, name="barcode"),
    path("magazine/<uuid:pk>/photo/<uuid:unit_pk>/", views.photo, name="photo"),
    path("magazine/<uuid:pk>/page/<uuid:unit_pk>-<int:half>-<slug:key>.jpg", views.page_image, name="page_image"),
    path("magazine/<uuid:pk>/above/<uuid:unit_pk>-<int:half>-<slug:key>.png", views.above, name="above"),
    path("magazine/<uuid:pk>/delete/", views.delete, name="delete"),
    path("magazine/<uuid:pk>/undo/", views.undo, name="undo"),
    path("magazine/<uuid:pk>/unlock/", access.unlock, name="unlock"),
    path("magazine/<uuid:pk>/pdf/", views.make_pdf, name="make_pdf"),
    path("pdf/<uuid:pk>/", views.pdf_file, name="pdf_file"),
    path("job/<uuid:pk>/", jobs.status, name="job"),
    path("sign-in/", access.sign_in, name="sign_in"),
    path("sign-up/", access.sign_up, name="sign_up"),
    path("sign-out/", access.sign_out, name="sign_out"),
    path("human/", access.human, name="human"),
]
