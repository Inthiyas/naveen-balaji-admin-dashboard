from django.urls import path

from core import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("reports/", views.reports, name="reports"),
    path("activity/", views.activity, name="activity"),
    path("students/", views.students, name="students"),
    path("students/export/", views.students_export, name="students_export"),
    path("students/add/", views.student_add, name="student_add"),
    path("students/<str:student_id>/", views.student_detail, name="student_detail"),
    path("students/<str:student_id>/card/", views.student_card, name="student_card"),
    path("students/<str:student_id>/edit/", views.student_edit, name="student_edit"),
    path("students/<str:student_id>/delete/", views.student_delete, name="student_delete"),
    path("courses/", views.courses, name="courses"),
    path("courses/add/", views.course_add, name="course_add"),
    path("courses/<str:course_id>/", views.course_detail, name="course_detail"),
    path("courses/<str:course_id>/edit/", views.course_edit, name="course_edit"),
    path("courses/<str:course_id>/delete/", views.course_delete, name="course_delete"),
    path("admissions/", views.admissions, name="admissions"),
    path("admissions/add/", views.admission_add, name="admission_add"),
    path("admissions/<str:number>/status/", views.admission_status, name="admission_status"),
    path("payments/", views.payments, name="payments"),
    path("payments/export/", views.payments_export, name="payments_export"),
    path("payments/add/", views.payment_add, name="payment_add"),
    path("payments/<str:payment_id>/receipt/", views.receipt, name="receipt"),
]
