from django.urls import path

from . import views

urlpatterns = [
    path('', views.lead_list, name='lead_list'),
    path('new/', views.lead_create, name='lead_create'),
    path('<int:pk>/', views.lead_detail, name='lead_detail'),
    path('<int:pk>/emails/', views.lead_detail, {'tab': 'emails'}, name='lead_emails'),
    path('<int:pk>/emails/<int:message_pk>/', views.lead_detail, {'tab': 'emails'}, name='lead_email_open'),
    path('<int:pk>/estimates/', views.lead_detail, {'tab': 'estimates'}, name='lead_estimates'),
    path('<int:pk>/edit/', views.lead_edit, name='lead_edit'),
    path('<int:pk>/move/', views.lead_move, name='lead_move'),
    path('<int:pk>/notes/', views.lead_note_create, name='lead_note_create'),
    path('<int:pk>/notes/<int:note_pk>/delete/', views.lead_note_delete, name='lead_note_delete'),
    path('<int:pk>/convert/', views.lead_convert, name='lead_convert'),
    path('<int:pk>/delete/', views.lead_delete, name='lead_delete'),
    path('<int:pk>/email/', views.lead_email_new, name='lead_email_new'),
    path('<int:pk>/email/<int:message_pk>/', views.lead_email_save, name='lead_email_save'),
    path('<int:pk>/email/<int:message_pk>/template/', views.lead_email_template, name='lead_email_template'),
    path('<int:pk>/email/<int:message_pk>/<str:action>/', views.lead_email_action, name='lead_email_action'),
    path('<int:pk>/reply/', views.lead_reply, name='lead_reply'),
]
