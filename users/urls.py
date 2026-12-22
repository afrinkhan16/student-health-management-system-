from django.urls import path
from . import views

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('login/', views.login_page, name='login'),
    path('student-portal/', views.student_auth, name='student_auth'),
    path('faculty-portal/', views.faculty_auth, name='faculty_auth'),
    path('health-center-portal/', views.health_center_auth, name='health_center_auth'),
    path('signup/', views.student_signup, name='student_signup'),
    path('dashboard/', views.dashboard, name='dashboard_alt'),
    path('logout/', views.logout_user, name='logout'),
    path('register-patient/', views.register_patient, name='register_patient'),
    path('book-appointment/', views.book_appointment, name='book_appointment'),
    path('book-appointment/<int:doctor_id>/', views.book_appointment, name='book_appointment_with_doc'),
    path('my-schedule/', views.my_schedule, name='my_schedule'),
    path('doctors/', views.doctors_list, name='doctors_list'),
    path('doctors/available/', views.available_doctors, name='available_doctors'),
    path('appointments/requested/', views.requested_appointments, name='requested_appointments'),
    path('appointments/accept/<int:appt_id>/', views.accept_appointment, name='accept_appointment'),
    path('appointments/reject/<int:appt_id>/', views.reject_appointment, name='reject_appointment'),
    path('teacher/', views.teacher_dashboard, name='teacher_dashboard'),
    path('notification/read/<int:notif_id>/', views.mark_notification_read, name='mark_notification_read'),
    path('notifications/read-all/', views.mark_all_notifications_read, name='mark_all_read'),
    path('api/notifications/', views.check_new_notifications, name='check_notifications'),

    # Three-panel dedicated routes
    path('student/', views.student_dashboard, name='student_dashboard'),
    path('student/support-request/', views.submit_support_request, name='submit_support_request'),
    path('student/teacher-request/', views.submit_teacher_request, name='submit_teacher_request'),
    path('student/emergency-request/', views.submit_emergency_request, name='submit_emergency_request'),
    path('prescription/<int:rx_id>/proof/', views.prescription_proof, name='prescription_proof'),
    path('health-center/', views.health_center_dashboard, name='health_center_dashboard'),
    path('health-center/issue-prescription/<int:appt_id>/', views.issue_prescription, name='issue_prescription'),
    path('health-center/toggle-doctor/<int:doc_id>/', views.toggle_doctor_availability, name='toggle_doctor_availability'),
    path('health-center/restock-medicine/<int:med_id>/', views.restock_medicine, name='restock_medicine'),
    path('faculty/', views.teacher_dashboard, name='faculty_dashboard'),
    path('faculty/review/<int:req_id>/', views.review_support_request, name='review_support_request'),
]
