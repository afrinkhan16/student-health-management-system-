import json
import re
from collections import Counter
from datetime import datetime

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt

from .models import (
    AcademicSupportRequest,
    Appointment,
    CourseClass,
    Doctor,
    Medicine,
    Notification,
    Patient,
    Prescription,
    Schedule,
    StudentCourseEnrollment,
    TeacherContactRequest,
    User,
)


def _is_class_ongoing(time_slot_str):
    """Return True if current local time falls within the class time_slot (and not Fri/Sat)."""
    now = timezone.localtime()
    if now.weekday() in (4, 5):  # Friday or Saturday
        return False
    if not time_slot_str or '-' not in time_slot_str:
        return False
    try:
        start_s, end_s = [p.strip() for p in time_slot_str.split('-', 1)]
        start_t = datetime.strptime(start_s, '%I:%M %p').time()
        end_t = datetime.strptime(end_s, '%I:%M %p').time()
        return start_t <= now.time() <= end_t
    except Exception:
        return False


def _ensure_seed_data():
    """Ensure default course classes exist, seed Bangladeshi teacher names,
    ensure all Patient rows have a student_id, and auto-enroll students."""

    # ── Seed CourseClass pool ─────────────────────────────────────────────
    COURSE_POOL = [
        dict(course_code='MTS 241', course_name='Mathematical Methods',
             instructor_name='Md.Mamun', venue='JAO 2 Lecture Theatre',
             time_slot='8:00 AM - 10:00 AM', schedule_note='4 hrs · Twice weekly',
             status_label='ONGOING NOW', accent_color='amber'),
        dict(course_code='CSC 261', course_name='Algorithms & Data Structures',
             instructor_name='Md.Ashik', venue='Multipurpose Building 2',
             time_slot='11:00 AM - 12:00 PM', schedule_note='3 hrs · Twice weekly',
             status_label='UP NEXT', accent_color='indigo'),
        dict(course_code='CSC 231', course_name='Neural Networks',
             instructor_name='Md.Ashraful', venue='AI Lab 304',
             time_slot='2:00 PM - 3:00 PM', schedule_note='3 hrs · Weekly',
             status_label='HAPPENING LATER TODAY', accent_color='blue'),
        dict(course_code='STA 211', course_name='Applied Statistics',
             instructor_name='Md.Rakib', venue='Science Annex 105',
             time_slot='3:30 PM - 4:30 PM', schedule_note='2 hrs · Twice weekly',
             status_label='HAPPENING LATER TODAY', accent_color='pink'),
        dict(course_code='PHY 101', course_name='Physics Fundamentals',
             instructor_name='Md.Bijon', venue='Physics Block 201',
             time_slot='9:00 AM - 10:30 AM', schedule_note='3 hrs · Weekly',
             status_label='UPCOMING', accent_color='green'),
        dict(course_code='ENG 112', course_name='Technical English',
             instructor_name='Md.Milon', venue='Arts Building 03',
             time_slot='1:00 PM - 2:00 PM', schedule_note='2 hrs · Twice weekly',
             status_label='UPCOMING', accent_color='rose'),
    ]
    if not CourseClass.objects.exists():
        CourseClass.objects.bulk_create([CourseClass(**c) for c in COURSE_POOL])

    # ── Fix teacher first_name to Bangladeshi style ───────────────────────
    BD_TEACHER_NAMES = [
        ('Korim', 'Mia'), ('Rohim', 'Khan'), ('Karim', 'Hossain'),
        ('Rahim', 'Ahmed'), ('Salam', 'Sheikh'), ('Nasrin', 'Begum'),
        ('Jalil', 'Sarker'), ('Mofiz', 'Uddin'),
    ]
    teachers = list(User.objects.filter(role='teacher').order_by('id'))
    for i, teacher in enumerate(teachers):
        if not teacher.first_name or teacher.first_name.lower() in ('', 'admin', 'teacher'):
            fn, ln = BD_TEACHER_NAMES[i % len(BD_TEACHER_NAMES)]
            teacher.first_name = fn
            teacher.last_name = ln
            teacher.save(update_fields=['first_name', 'last_name'])

    # ── Ensure all Patient rows have a student_id ─────────────────────────
    for pat in Patient.objects.filter(student_id__isnull=True):
        pat.save()
    for pat in Patient.objects.filter(student_id=''):
        pat.save()

    # ── Ensure 8:00 PM - 10:00 PM Online Class exists for all students ──
    online_cls, _ = CourseClass.objects.get_or_create(
        course_code='CSE 401',
        defaults=dict(
            course_name='Online Class (Software Engineering)',
            instructor_name='Md.Mamun',
            venue='Online (Zoom / Google Meet)',
            time_slot='8:00 PM - 10:00 PM',
            schedule_note='2 hrs · Online',
            status_label='ONGOING NOW',
            accent_color='green',
        ),
    )

    # ── Auto-enroll each student in 4 courses + the 8-10 PM Online Class ──
    all_courses = list(CourseClass.objects.all())
    if all_courses:
        for idx, pat in enumerate(Patient.objects.all()):
            if not pat.enrollments.exists():
                start = (idx * 2) % len(all_courses)
                assigned = [all_courses[(start + j) % len(all_courses)] for j in range(4)]
                for course in assigned:
                    StudentCourseEnrollment.objects.get_or_create(patient=pat, course=course)
            StudentCourseEnrollment.objects.get_or_create(patient=pat, course=online_cls)

    if not Medicine.objects.exists():
        Medicine.objects.bulk_create([
            Medicine(name='Napa Extra 500mg', stock=45, low_stock_threshold=10),
            Medicine(name='Seclo 20mg', stock=30, low_stock_threshold=10),
            Medicine(name='Azithromycin 500mg', stock=8, low_stock_threshold=10),
            Medicine(name='Fexo 120mg', stock=25, low_stock_threshold=10),
            Medicine(name='Alatrol 10mg', stock=40, low_stock_threshold=10),
            Medicine(name='Orsaline-N', stock=60, low_stock_threshold=15),
            Medicine(name='Ciprocin 500mg', stock=5, low_stock_threshold=10),
            Medicine(name='Tufnil 200mg', stock=20, low_stock_threshold=10),
            Medicine(name='Monas 10mg', stock=18, low_stock_threshold=10),
            Medicine(name='Sergel 20mg', stock=35, low_stock_threshold=10),
        ])


@csrf_exempt
def student_auth(request):
    """Combined student login + signup page — always shown, never skipped."""
    # Don't auto-redirect even if already logged in; let student choose
    error_login = error_signup = None

    if request.method == 'POST':
        action = request.POST.get('action', 'login')

        if action == 'login':
            username = request.POST.get('username', '').strip()
            password = request.POST.get('password', '')
            user = authenticate(request, username=username, password=password)
            if user is not None:
                if user.role != 'patient' and not user.is_superuser:
                    error_login = 'Access denied: This account is not a Student account.'
                else:
                    login(request, user)
                    return redirect('student_dashboard')
            else:
                error_login = 'Invalid username or password.'

        elif action == 'signup':
            first_name = request.POST.get('first_name', '').strip()
            last_name  = request.POST.get('last_name', '').strip()
            username   = request.POST.get('reg_username', '').strip()
            password   = request.POST.get('reg_password', '')
            intake     = request.POST.get('intake', '').strip()
            section    = request.POST.get('section', '').strip()
            department = request.POST.get('department', '').strip()

            if not username or not password:
                error_signup = 'Username and password are required.'
            elif User.objects.filter(username__iexact=username).exists():
                error_signup = 'Username already taken.'
            else:
                # Log out current session before creating/logging in new student
                logout(request)
                user = User.objects.create_user(
                    username=username, password=password,
                    first_name=first_name, last_name=last_name, role='patient'
                )
                pat = Patient.objects.create(
                    user=user,
                    intake=intake,
                    section=section,
                    department=department,
                )
                pat.address = f"Intake: {intake} | Section: {section} | Dept: {department}"
                pat.save()
                login(request, user)
                return redirect('student_dashboard')

    return render(request, 'student_auth.html', {
        'error_login': error_login,
        'error_signup': error_signup,
    })


@csrf_exempt
def faculty_auth(request):
    """Combined faculty login + signup page."""
    error_login = error_signup = None

    if request.method == 'POST':
        action = request.POST.get('action', 'login')

        if action == 'login':
            username = request.POST.get('username', '').strip()
            password = request.POST.get('password', '')
            user = authenticate(request, username=username, password=password)
            if user is not None:
                if user.role not in ('teacher', 'admin') and not user.is_superuser:
                    error_login = 'Access denied: This account is not a Faculty account.'
                else:
                    login(request, user)
                    return redirect('faculty_dashboard')
            else:
                error_login = 'Invalid username or password.'

        elif action == 'signup':
            first_name = request.POST.get('first_name', '').strip()
            last_name  = request.POST.get('last_name', '').strip()
            username   = request.POST.get('reg_username', '').strip()
            password   = request.POST.get('reg_password', '')

            if not username or not password:
                error_signup = 'Username and password are required.'
            elif User.objects.filter(username__iexact=username).exists():
                error_signup = 'Username already taken.'
            else:
                logout(request)
                user = User.objects.create_user(
                    username=username, password=password,
                    first_name=first_name, last_name=last_name, role='teacher'
                )
                login(request, user)
                return redirect('faculty_dashboard')

    return render(request, 'faculty_auth.html', {
        'error_login': error_login,
        'error_signup': error_signup,
    })


@csrf_exempt
def health_center_auth(request):
    """Combined Health Center doctor/staff login + signup page."""
    error_login = error_signup = None

    if request.method == 'POST':
        action = request.POST.get('action', 'login')

        if action == 'login':
            username = request.POST.get('username', '').strip()
            password = request.POST.get('password', '')
            user = authenticate(request, username=username, password=password)
            if user is not None:
                if user.role not in ('doctor', 'admin') and not user.is_superuser:
                    error_login = 'Access denied: This account is not a Health Center Doctor/Staff account.'
                else:
                    login(request, user)
                    return redirect('health_center_dashboard')
            else:
                error_login = 'Invalid username or password.'

        elif action == 'signup':
            first_name = request.POST.get('first_name', '').strip()
            last_name  = request.POST.get('last_name', '').strip()
            username   = request.POST.get('reg_username', '').strip()
            password   = request.POST.get('reg_password', '')
            specialization = request.POST.get('specialization', '').strip() or 'General Physician'

            if not username or not password:
                error_signup = 'Username and password are required.'
            elif User.objects.filter(username__iexact=username).exists():
                error_signup = 'Username already taken.'
            else:
                logout(request)
                user = User.objects.create_user(
                    username=username, password=password,
                    first_name=first_name, last_name=last_name, role='doctor'
                )
                Doctor.objects.create(user=user, specialization=specialization, is_available=True)
                login(request, user)
                return redirect('health_center_dashboard')

    return render(request, 'health_center_auth.html', {
        'error_login': error_login,
        'error_signup': error_signup,
    })


def login_page(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect('dashboard')
        return render(request, 'index.html', {'error': 'Invalid username or password.'})
    return render(request, 'index.html')


def student_signup(request):
    if request.method == 'POST':
        first_name = request.POST.get('first_name', '').strip()
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        student_id = request.POST.get('student_id', '').strip() or None
        if not username or not password:
            return render(request, 'signup.html', {'error': 'Username and password are required.'})
        if User.objects.filter(username=username).exists():
            return render(request, 'signup.html', {'error': 'Username already exists.'})
        if student_id and Patient.objects.filter(student_id=student_id).exists():
            return render(request, 'signup.html', {'error': 'That Student ID is already registered.'})

        user = User.objects.create_user(
            username=username,
            password=password,
            first_name=first_name,
            role='patient',
        )
        Patient.objects.create(user=user, student_id=student_id)
        messages.success(request, 'Student account created successfully! Please log in.')
        return redirect('login')
    return render(request, 'signup.html')


def dashboard(request):
    """Panel selection landing page — public, no login required."""
    return render(request, 'panel_select.html', {
        'user': request.user,
    })


@login_required(login_url='student_auth')
def student_dashboard(request):
    _ensure_seed_data()
    patient, _ = Patient.objects.get_or_create(user=request.user)

    # Enrolled courses (this student's personal routine)
    enrollments = (
        StudentCourseEnrollment.objects
        .filter(patient=patient)
        .select_related('course')
        .order_by('id')
    )
    classes = [e.course for e in enrollments] if enrollments.exists() else list(CourseClass.objects.all()[:4])
    for cls in classes:
        cls.is_ongoing = _is_class_ongoing(cls.time_slot)

    doctors = Doctor.objects.filter(is_available=True).select_related('user').all()
    teachers = User.objects.filter(role='teacher').order_by('first_name')

    appointments = (
        Appointment.objects.filter(patient=patient)
        .select_related('doctor__user')
        .order_by('-date', '-time')
    )
    support_requests = (
        AcademicSupportRequest.objects.filter(patient=patient)
        .select_related('course_class', 'appointment__doctor__user', 'appointment__prescription')
        .order_by('-created_at')
    )
    prescriptions = (
        Prescription.objects.filter(appointment__patient=patient)
        .select_related('appointment__doctor__user', 'appointment__patient__user')
        .order_by('-created_at')
    )
    teacher_requests = (
        TeacherContactRequest.objects.filter(patient=patient)
        .select_related('teacher')
        .order_by('-created_at')
    )
    notifications = Notification.objects.filter(user=request.user).order_by('-created_at')[:8]
    unread_count = Notification.objects.filter(user=request.user, is_read=False).count()

    total_reqs = support_requests.count()
    approved_reqs = support_requests.filter(faculty_status='approved').count()
    sick_leave_days = support_requests.filter(faculty_status='approved').count()
    n_classes = len(classes) or 1
    attendance_rate = 100 if total_reqs == 0 else max(50, round(
        ((n_classes * 10 - (total_reqs - approved_reqs)) / (n_classes * 10)) * 100
    ))

    highlight_dates = sorted(
        {str(a.date) for a in appointments}
        | {str(r.absence_date) for r in support_requests}
    )

    return render(request, 'student_dashboard.html', {
        'patient': patient,
        'classes': classes,
        'doctors': doctors,
        'teachers': teachers,
        'appointments': appointments,
        'support_requests': support_requests,
        'prescriptions': prescriptions,
        'teacher_requests': teacher_requests,
        'notifications': notifications,
        'unread_count': unread_count,
        'attendance_rate': attendance_rate,
        'sick_leave_days': sick_leave_days,
        'total_reqs': total_reqs,
        'highlight_dates': highlight_dates,
        'default_statement': AcademicSupportRequest.DEFAULT_STATEMENT,
        'today_str': timezone.localdate().isoformat(),
    })


@csrf_exempt
@login_required(login_url='login')
def submit_support_request(request):
    _ensure_seed_data()
    if request.method != 'POST':
        return redirect('student_dashboard')

    patient, _ = Patient.objects.get_or_create(user=request.user)
    class_id = request.POST.get('course_class_id')
    absence_date = request.POST.get('absence_date') or timezone.localdate().isoformat()
    sickness_details = request.POST.get('sickness_details', '').strip()
    statement = request.POST.get('statement', '').strip() or AcademicSupportRequest.DEFAULT_STATEMENT
    existing_appt_id = request.POST.get('existing_appointment_id', '').strip()

    if not class_id or not sickness_details:
        messages.error(request, 'Please select a class and describe your health condition.')
        return redirect('student_dashboard')

    course_class = get_object_or_404(CourseClass, id=class_id)
    if not _is_class_ongoing(course_class.time_slot):
        messages.error(
            request,
            f"Requests for {course_class.course_code} can only be submitted during its scheduled class time ({course_class.time_slot}).",
        )
        return redirect('student_dashboard')
    appointment = None

    if existing_appt_id:
        appointment = get_object_or_404(Appointment, id=existing_appt_id, patient=patient)
    else:
        doctor_id = request.POST.get('doctor_id', '').strip()
        appt_date = request.POST.get('appt_date', '').strip() or absence_date
        appt_time = request.POST.get('appt_time', '').strip() or '09:00'
        is_emergency = request.POST.get('is_emergency') == 'on'
        if doctor_id:
            doctor = get_object_or_404(Doctor, id=doctor_id)
            if Appointment.objects.filter(doctor=doctor, date=appt_date, time=appt_time).exclude(status='cancelled').exists():
                messages.error(
                    request,
                    f"Dr. {doctor.user.first_name} {doctor.user.last_name} is already booked on {appt_date} at {appt_time}. Please choose another time slot.",
                )
                return redirect('student_dashboard')
            appointment = Appointment.objects.create(
                patient=patient,
                doctor=doctor,
                date=appt_date,
                time=appt_time,
                is_emergency=is_emergency,
                symptoms=sickness_details,
            )
            doc_label = f"Dr. {doctor.user.first_name} {doctor.user.last_name}".strip()
            student_label = patient.user.first_name or patient.user.username
            Notification.objects.create(
                user=doctor.user,
                message=f"Health Center Request from {student_label} ({patient.student_id}) on {appt_date} at {appt_time}. Symptoms: {sickness_details[:100]}",
            )
            messages.info(request, f"Appointment requested with {doc_label} at University Health Center.")

    faculty_id = request.POST.get('faculty_id', '').strip()
    target_faculty = User.objects.filter(id=faculty_id, role='teacher').first() if faculty_id else None
    if not target_faculty and course_class.instructor_name:
        def _norm(s):
            return re.sub(r'[\.\s_]+', '', (s or '').strip().lower())

        instr_norm = _norm(course_class.instructor_name)
        for t in User.objects.filter(role='teacher'):
            full_norm = _norm(f"{t.first_name} {t.last_name}")
            user_norm = _norm(t.username)
            if instr_norm and (instr_norm == full_norm or instr_norm == user_norm or instr_norm in full_norm):
                target_faculty = t
                break

    req = AcademicSupportRequest.objects.create(
        patient=patient,
        course_class=course_class,
        faculty=target_faculty,
        appointment=appointment,
        absence_date=absence_date,
        sickness_details=sickness_details,
        statement=statement,
    )

    student_label = patient.user.first_name or patient.user.username
    intake_info = f"Intake: {patient.intake or 'N/A'}, Sec: {patient.section or 'N/A'}"
    appt_summary = (
        f"Linked Doctor: Dr. {appointment.doctor.user.first_name} {appointment.doctor.user.last_name} ({appointment.date} at {appointment.time})"
        if appointment
        else "No doctor appointment attached yet"
    )
    faculty_recipients = [target_faculty] if target_faculty else list(User.objects.filter(role='teacher'))
    for faculty in faculty_recipients:
        Notification.objects.create(
            user=faculty,
            message=(
                f"Medical Absence Request from {student_label} (ID: {patient.student_id}, {intake_info}) for "
                f"{course_class.course_code} on {req.absence_date}. {appt_summary}."
            ),
        )

    messages.success(
        request,
        f"Your health-related academic support request for {course_class.course_code} has been sent to your Faculty Advisor.",
    )
    return redirect('student_dashboard')


@csrf_exempt
@login_required(login_url='student_auth')
def submit_teacher_request(request):
    """Student sends a direct contact request to a chosen teacher."""
    if request.method != 'POST':
        return redirect('student_dashboard')

    patient, _ = Patient.objects.get_or_create(user=request.user)
    teacher_id  = request.POST.get('teacher_id', '').strip()
    intake      = request.POST.get('intake', '').strip()
    section     = request.POST.get('section', '').strip()
    department  = request.POST.get('department', '').strip()
    msg_text    = request.POST.get('message', '').strip()

    if not teacher_id:
        messages.error(request, 'Please select a teacher.')
        return redirect('student_dashboard')

    teacher = get_object_or_404(User, id=teacher_id, role='teacher')

    tr = TeacherContactRequest.objects.create(
        patient=patient,
        teacher=teacher,
        student_id=patient.student_id or '',
        intake=intake,
        section=section,
        department=department,
        message=msg_text,
    )
    student_label = patient.user.first_name or patient.user.username
    Notification.objects.create(
        user=teacher,
        message=(
            f"Student Request from {student_label} (ID: {tr.student_id}, Intake: {intake}, "
            f"Section: {section}, Dept: {department}). Message: {msg_text[:150]}"
        ),
    )
    messages.success(request, f'Your request has been sent to {teacher.first_name} {teacher.last_name}.')
    return redirect('student_dashboard')


@csrf_exempt
@login_required(login_url='student_auth')
def submit_emergency_request(request):
    """Direct 1-click emergency medical request to University Health Center."""
    _ensure_seed_data()
    if request.method != 'POST':
        return redirect('student_dashboard')

    patient, _ = Patient.objects.get_or_create(user=request.user)
    doctor = Doctor.objects.filter(is_available=True).select_related('user').first() or Doctor.objects.select_related('user').first()
    if not doctor:
        messages.error(request, 'No Health Center doctor is currently available.')
        return redirect('student_dashboard')

    now = timezone.localtime()
    symptoms = request.POST.get('emergency_symptoms', '').strip() or 'URGENT EMERGENCY: Immediate medical attention requested by student.'
    appt = Appointment.objects.create(
        patient=patient,
        doctor=doctor,
        date=now.date(),
        time=now.time().replace(microsecond=0),
        is_emergency=True,
        symptoms=symptoms,
    )
    student_label = patient.user.first_name or patient.user.username
    time_str = now.strftime('%d %b %Y, %I:%M %p')
    for doc in Doctor.objects.select_related('user').all():
        Notification.objects.create(
            user=doc.user,
            message=f"EMERGENCY 🚨 from {student_label} (ID: {patient.student_id}, Intake: {patient.intake or 'N/A'}, Sec: {patient.section or 'N/A'}) at {time_str}. {symptoms[:120]}",
        )
    messages.success(
        request,
        f"🚨 Emergency Request sent at {time_str} to University Health Center (Assigned: Dr. {doctor.user.first_name} {doctor.user.last_name}).",
    )
    return redirect('student_dashboard')


@login_required(login_url='health_center_auth')
def health_center_dashboard(request):
    _ensure_seed_data()
    if request.user.role not in ('doctor', 'admin') and not request.user.is_superuser:
        return redirect('health_center_auth')

    appts_qs = (
        Appointment.objects.select_related('patient__user', 'doctor__user')
        .prefetch_related('support_requests__course_class')
        .order_by('-is_emergency', '-created_at')
    )
    if request.user.role == 'doctor':
        Doctor.objects.get_or_create(
            user=request.user,
            defaults={'specialization': 'General Physician', 'is_available': True},
        )
        appts_qs = appts_qs.filter(doctor__user=request.user)

    prescriptions = (
        Prescription.objects.select_related('appointment__patient__user', 'appointment__doctor__user')
        .order_by('-created_at')
    )
    if request.user.role == 'doctor':
        prescriptions = prescriptions.filter(appointment__doctor__user=request.user)

    # Schedule: all appointments grouped for display
    schedule_appts = (
        Appointment.objects.select_related('patient__user', 'doctor__user')
        .order_by('date', 'time')
    )
    if request.user.role == 'doctor':
        schedule_appts = schedule_appts.filter(doctor__user=request.user)

    MEDICINE_CATALOG = [
        'Napa Extra 500mg',
        'Seclo 20mg',
        'Azithromycin 500mg',
        'Fexo 120mg',
        'Alatrol 10mg',
        'Orsaline-N',
        'Ciprocin 500mg',
        'Tufnil 200mg',
        'Monas 10mg',
        'Sergel 20mg',
    ]

    med_counter = Counter()
    diag_counter = Counter()
    for rx in prescriptions:
        if rx.diagnosis:
            diag_counter[rx.diagnosis.strip().title()] += 1
        if rx.medicine_list:
            for item in rx.medicine_list.replace('\n', ',').split(','):
                name = item.strip()
                if name:
                    med_counter[name] += 1

    top_meds = med_counter.most_common(8)
    top_diags = diag_counter.most_common(8)

    medicines = Medicine.objects.all().order_by('stock', 'name')
    low_stock_medicines = [m for m in medicines if m.is_low_stock]

    return render(request, 'health_center_dashboard.html', {
        'appointments': appts_qs,
        'pending_count': appts_qs.filter(status='pending').count(),
        'accepted_count': appts_qs.filter(status='accepted').count(),
        'completed_count': appts_qs.filter(status='completed').count(),
        'prescriptions': prescriptions,
        'doctors': Doctor.objects.select_related('user').all(),
        'schedule_appts': schedule_appts,
        'medicine_catalog': [m.name for m in medicines],
        'medicines': medicines,
        'low_stock_medicines': low_stock_medicines,
        'med_labels_json': json.dumps([m[0] for m in top_meds]),
        'med_counts_json': json.dumps([m[1] for m in top_meds]),
        'diag_labels_json': json.dumps([d[0] for d in top_diags]),
        'diag_counts_json': json.dumps([d[1] for d in top_diags]),
    })


@csrf_exempt
@login_required(login_url='health_center_auth')
def issue_prescription(request, appt_id):
    if request.user.role not in ('doctor', 'admin') and not request.user.is_superuser:
        messages.error(request, 'Access denied: Only University Health Center doctors/staff can issue prescriptions.')
        return redirect('dashboard')
    appt = get_object_or_404(Appointment, id=appt_id)
    if request.user.role == 'doctor' and appt.doctor.user != request.user and not request.user.is_superuser:
        messages.error(request, 'Access denied: You can only issue prescriptions for your own patients.')
        return redirect('health_center_dashboard')
    if request.method == 'POST':
        diagnosis = request.POST.get('diagnosis', '').strip()
        medicine_list = request.POST.get('medicine_list', '').strip()
        doctor_notes = request.POST.get('doctor_notes', '').strip()

        if not diagnosis or not medicine_list:
            messages.error(request, 'Diagnosis and medicine list are required.')
            return redirect('health_center_dashboard')

        if not appt.patient.student_id:
            appt.patient.save()

        rx, _ = Prescription.objects.update_or_create(
            appointment=appt,
            defaults={
                'diagnosis': diagnosis,
                'medicine_list': medicine_list,
                'doctor_notes': doctor_notes,
                'student_id_snapshot': appt.patient.student_id,
            },
        )
        appt.status = 'completed'
        appt.save()

        # Decrement stock for prescribed medicines
        for item in medicine_list.replace('\n', ',').split(','):
            med_name = item.strip()
            if med_name:
                med_obj = Medicine.objects.filter(name__iexact=med_name).first()
                if med_obj and med_obj.stock > 0:
                    med_obj.stock -= 1
                    med_obj.save(update_fields=['stock'])

        doc_label = f"Dr. {appt.doctor.user.first_name} {appt.doctor.user.last_name}".strip()
        Notification.objects.create(
            user=appt.patient.user,
            message=(
                f"University Health Center approved your request & issued Prescription {rx.verification_code} "
                f"(Student ID: {rx.student_id_snapshot}) by {doc_label}. Keep this as official proof."
            ),
        )
        for faculty in User.objects.filter(role='teacher'):
            Notification.objects.create(
                user=faculty,
                message=(
                    f"Health Center Verified: {doc_label} approved & issued Prescription {rx.verification_code} "
                    f"for Student ID {rx.student_id_snapshot} ({appt.patient.user.first_name or appt.patient.user.username})."
                ),
            )
        messages.success(
            request,
            f"Request approved & Prescription {rx.verification_code} issued with Student ID {rx.student_id_snapshot}!",
        )
    return redirect('health_center_dashboard')


@login_required(login_url='login')
def toggle_doctor_availability(request, doc_id):
    if request.user.role not in ('doctor', 'admin') and not request.user.is_superuser:
        messages.error(request, 'Access denied.')
        return redirect('dashboard')
    doc = get_object_or_404(Doctor, id=doc_id)
    doc.is_available = not doc.is_available
    doc.save(update_fields=['is_available'])
    status_txt = 'Available' if doc.is_available else 'Unavailable'
    messages.success(request, f"Dr. {doc.user.first_name} {doc.user.last_name} is now {status_txt}.")
    return redirect('health_center_dashboard')


@login_required(login_url='login')
def restock_medicine(request, med_id):
    if request.user.role not in ('doctor', 'admin') and not request.user.is_superuser:
        messages.error(request, 'Access denied.')
        return redirect('dashboard')
    med = get_object_or_404(Medicine, id=med_id)
    med.stock += 20
    med.save(update_fields=['stock'])
    messages.success(request, f"Restocked {med.name} (+20). New stock: {med.stock}.")
    return redirect('health_center_dashboard')


@login_required(login_url='login')
def prescription_proof(request, rx_id):
    rx = get_object_or_404(
        Prescription.objects.select_related('appointment__patient__user', 'appointment__doctor__user'),
        id=rx_id,
    )
    is_owner = rx.appointment.patient.user_id == request.user.id
    is_staff_viewer = request.user.role in ('doctor', 'teacher', 'admin') or request.user.is_superuser
    if not (is_owner or is_staff_viewer):
        messages.error(request, 'You do not have permission to view this medical proof.')
        return redirect('dashboard')

    support_requests = rx.appointment.support_requests.select_related('course_class').all()
    return render(request, 'prescription_proof.html', {
        'rx': rx,
        'support_requests': support_requests,
    })


@csrf_exempt
@login_required(login_url='login')
def review_support_request(request, req_id):
    if request.user.role not in ('teacher', 'admin') and not request.user.is_superuser:
        messages.error(request, 'Only faculty members can approve or record excused absences.')
        return redirect('dashboard')

    req = get_object_or_404(AcademicSupportRequest, id=req_id)
    if req.faculty and req.faculty != request.user and not request.user.is_superuser and request.user.role != 'admin':
        messages.error(request, 'Access denied: You can only review requests assigned to your courses.')
        return redirect('teacher_dashboard')
    if request.method == 'POST':
        decision = request.POST.get('decision', 'approved')
        valid_reason = request.POST.get('faculty_valid_reason', '').strip()

        if decision == 'approved':
            if not valid_reason:
                valid_reason = 'Verified health-related absence supported by University Health Center appointment.'
            req.faculty_status = 'approved'
            req.faculty_valid_reason = valid_reason
            req.absence_recorded = True
            req.reviewed_by = request.user
            req.reviewed_at = timezone.now()
            req.save()

            Notification.objects.create(
                user=req.patient.user,
                message=(
                    f"Faculty Approved: Your absence for {req.course_class.course_code} on {req.absence_date} "
                    f"has been excused. Reason: {valid_reason}"
                ),
            )
            messages.success(
                request,
                f"Approved & recorded excused absence for {req.patient.student_id} ({req.course_class.course_code}).",
            )
        elif decision == 'rejected':
            req.faculty_status = 'rejected'
            req.faculty_valid_reason = valid_reason or 'Insufficient medical verification.'
            req.absence_recorded = False
            req.reviewed_by = request.user
            req.reviewed_at = timezone.now()
            req.save()

            Notification.objects.create(
                user=req.patient.user,
                message=(
                    f"Faculty Update: Your support request for {req.course_class.course_code} on {req.absence_date} "
                    f"was declined. Note: {req.faculty_valid_reason}"
                ),
            )
            messages.info(request, f"Support request for {req.patient.student_id} marked declined.")

    return redirect('teacher_dashboard')


def logout_user(request):
    logout(request)
    return redirect('dashboard')


def register_patient(request):
    _ensure_seed_data()
    patient_profile = None
    if request.user.is_authenticated and request.user.role == 'patient':
        patient_profile, _ = Patient.objects.get_or_create(user=request.user)

    if request.method == 'POST':
        if request.user.is_authenticated and request.user.role == 'patient':
            request.user.first_name = request.POST.get('first_name', request.user.first_name).strip()
            request.user.last_name = request.POST.get('last_name', request.user.last_name).strip()
            request.user.save()

            sid = request.POST.get('student_id', '').strip()
            if sid and sid != patient_profile.student_id and not Patient.objects.filter(student_id=sid).exists():
                patient_profile.student_id = sid
            age_val = request.POST.get('age', '').strip()
            patient_profile.age = int(age_val) if age_val.isdigit() else None
            patient_profile.gender = request.POST.get('gender') or None
            patient_profile.phone = request.POST.get('phone', '').strip() or None
            patient_profile.address = request.POST.get('address', '').strip() or None
            patient_profile.medical_history = request.POST.get('medical_history', '').strip() or None
            patient_profile.save()
            messages.success(request, 'Student profile updated successfully.')
            return redirect('register_patient')

        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        student_id = request.POST.get('student_id', '').strip() or None
        if not username or not password:
            messages.error(request, 'Username and password are required.')
            return redirect('register_patient')
        if User.objects.filter(username=username).exists():
            messages.error(request, 'That username is already taken.')
            return redirect('register_patient')
        if student_id and Patient.objects.filter(student_id=student_id).exists():
            messages.error(request, 'That Student ID is already registered.')
            return redirect('register_patient')

        user = User.objects.create_user(
            username=username,
            password=password,
            first_name=first_name,
            last_name=last_name,
            role='patient',
        )
        age_val = request.POST.get('age', '').strip()
        Patient.objects.create(
            user=user,
            student_id=student_id,
            age=int(age_val) if age_val.isdigit() else None,
            gender=request.POST.get('gender') or None,
            phone=request.POST.get('phone', '').strip() or None,
            address=request.POST.get('address', '').strip() or None,
            medical_history=request.POST.get('medical_history', '').strip() or None,
        )
        messages.success(request, f"Student '{username}' registered successfully.")
        if not request.user.is_authenticated:
            return redirect('login')
        return redirect('register_patient')

    students = (
        Patient.objects.select_related('user').all()
        if request.user.is_authenticated and (request.user.role in ('admin', 'teacher') or request.user.is_superuser)
        else []
    )
    return render(request, 'Student profile.html', {
        'patient_profile': patient_profile,
        'students': students,
    })


@login_required(login_url='login')
def book_appointment(request, doctor_id=None):
    """Appointment booking is now handled inside student_dashboard modal.
    Redirect to appropriate panel."""
    if request.method == 'POST':
        # Handle legacy POST (from old form)
        doc_id = request.POST.get('doctor') or doctor_id
        date_val = request.POST.get('date')
        time_val = request.POST.get('time')
        symptoms = request.POST.get('symptoms', '').strip()
        is_emergency = request.POST.get('is_emergency') == 'on'

        if doc_id and date_val and time_val:
            doctor = get_object_or_404(Doctor, id=doc_id)
            patient_id = request.POST.get('patient_id')
            if patient_id and (request.user.role in ('admin', 'teacher') or request.user.is_superuser):
                patient = get_object_or_404(Patient, id=patient_id)
            else:
                patient, _ = Patient.objects.get_or_create(user=request.user)

            appt = Appointment.objects.create(
                patient=patient,
                doctor=doctor,
                date=date_val,
                time=time_val,
                is_emergency=is_emergency,
                symptoms=symptoms,
            )
            student_label = patient.user.first_name or patient.user.username
            doc_label = f"Dr. {doctor.user.first_name} {doctor.user.last_name}".strip()
            prefix = 'EMERGENCY: ' if is_emergency else ''
            for teacher in User.objects.filter(role='teacher'):
                Notification.objects.create(
                    user=teacher,
                    message=f"{prefix}Student '{student_label}' ({patient.student_id}) booked an appointment with {doc_label}. Status: Pending.",
                )
            Notification.objects.create(
                user=doctor.user,
                message=f"{prefix}New appointment request from {student_label} ({patient.student_id}) on {appt.date} at {appt.time}.",
            )
            messages.success(request, 'Appointment requested at University Health Center.')

    return redirect('health_center_dashboard')


@login_required(login_url='login')
def my_schedule(request):
    """Redirects to the appropriate panel instead of showing old standalone page."""
    if request.user.role == 'teacher':
        return redirect('faculty_dashboard')
    return redirect('health_center_dashboard')


@login_required(login_url='login')
def doctors_list(request):
    """Redirects to health center panel."""
    return redirect('health_center_dashboard')


@login_required(login_url='login')
def available_doctors(request):
    """Redirects to health center panel."""
    return redirect('health_center_dashboard')


@login_required(login_url='login')
def requested_appointments(request):
    """Redirects to health center panel."""
    return redirect('health_center_dashboard')


@login_required(login_url='login')
def accept_appointment(request, appt_id):
    if request.user.role not in ('doctor', 'admin') and not request.user.is_superuser:
        messages.error(request, 'Access denied: Only University Health Center doctors/staff can approve appointments.')
        return redirect('dashboard')
    appt = get_object_or_404(Appointment, id=appt_id)
    appt.status = 'accepted'
    appt.save()

    student_label = appt.patient.user.first_name or appt.patient.user.username
    doc_label = f"Dr. {appt.doctor.user.first_name} {appt.doctor.user.last_name}".strip()
    for teacher in User.objects.filter(role='teacher'):
        Notification.objects.create(
            user=teacher,
            message=f"Health Center Approved: {doc_label} approved appointment for '{student_label}' ({appt.patient.student_id}) on {appt.date} at {appt.time}.",
        )
    Notification.objects.create(
        user=appt.patient.user,
        message=f"Your University Health Center appointment with {doc_label} on {appt.date} at {appt.time} has been approved.",
    )
    messages.success(request, 'Appointment approved by University Health Center!')
    return redirect('health_center_dashboard')


@login_required(login_url='login')
def reject_appointment(request, appt_id):
    if request.user.role not in ('doctor', 'admin') and not request.user.is_superuser:
        messages.error(request, 'Access denied: Only University Health Center doctors/staff can reject appointments.')
        return redirect('dashboard')
    appt = get_object_or_404(Appointment, id=appt_id)
    appt.status = 'cancelled'
    appt.save()

    student_label = appt.patient.user.first_name or appt.patient.user.username
    doc_label = f"Dr. {appt.doctor.user.first_name} {appt.doctor.user.last_name}".strip()
    for teacher in User.objects.filter(role='teacher'):
        Notification.objects.create(
            user=teacher,
            message=f"Health Center Rejected: {doc_label} rejected appointment for '{student_label}' ({appt.patient.student_id}) on {appt.date}.",
        )
    Notification.objects.create(
        user=appt.patient.user,
        message=f"Your University Health Center appointment with {doc_label} on {appt.date} was rejected.",
    )
    messages.info(request, 'Appointment rejected by University Health Center.')
    return redirect('health_center_dashboard')


@login_required(login_url='faculty_auth')
def teacher_dashboard(request):
    _ensure_seed_data()
    if request.user.role not in ('teacher', 'admin') and not request.user.is_superuser:
        return redirect('faculty_auth')

    notifications = Notification.objects.filter(user=request.user).order_by('-created_at')
    unread_count = notifications.filter(is_read=False).count()
    pending_appointments = Appointment.objects.filter(status='pending').select_related('patient__user', 'doctor__user').order_by('-date', '-time')
    accepted_appointments = Appointment.objects.filter(status='accepted').select_related('patient__user', 'doctor__user').order_by('-date', '-time')

    support_requests = (
        AcademicSupportRequest.objects.select_related(
            'patient__user',
            'course_class',
            'appointment__doctor__user',
            'appointment__prescription',
        )
        .order_by('-created_at')
    )
    if request.user.role == 'teacher' and not request.user.is_superuser:
        support_requests = support_requests.filter(Q(faculty=request.user) | Q(faculty__isnull=True))
    pending_support = support_requests.filter(faculty_status='pending')
    approved_absences = support_requests.filter(faculty_status='approved', absence_recorded=True)
    students = Patient.objects.select_related('user').order_by('student_id')
    teacher_requests = TeacherContactRequest.objects.select_related('patient__user', 'teacher').order_by('-created_at')

    return render(request, 'teacher_dashboard.html', {
        'notifications': notifications,
        'unread_count': unread_count,
        'pending_appointments': pending_appointments,
        'accepted_appointments': accepted_appointments,
        'pending_support': pending_support,
        'approved_absences': approved_absences,
        'all_support_requests': support_requests,
        'students': students,
        'teacher_requests': teacher_requests,
    })


@login_required(login_url='login')
def mark_notification_read(request, notif_id):
    notif = get_object_or_404(Notification, id=notif_id, user=request.user)
    notif.is_read = True
    notif.save()
    # Redirect back to whichever panel is appropriate
    if request.user.role == 'patient':
        return redirect('student_dashboard')
    if request.user.role == 'doctor':
        return redirect('health_center_dashboard')
    return redirect('faculty_dashboard')


@login_required(login_url='login')
def mark_all_notifications_read(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    if request.user.role == 'patient':
        return redirect('student_dashboard')
    if request.user.role == 'doctor':
        return redirect('health_center_dashboard')
    return redirect('faculty_dashboard')


@login_required(login_url='login')
def check_new_notifications(request):
    since_str = request.GET.get('since')
    qs = Notification.objects.filter(user=request.user, is_read=False).order_by('created_at')
    if since_str:
        since_dt = parse_datetime(since_str)
        if since_dt is not None:
            if timezone.is_naive(since_dt):
                since_dt = timezone.make_aware(since_dt, timezone.get_current_timezone())
            qs = qs.filter(created_at__gt=since_dt)

    unread_count = Notification.objects.filter(user=request.user, is_read=False).count()
    return JsonResponse({
        'notifications': [
            {
                'id': n.id,
                'message': n.message,
                'created_at': n.created_at.isoformat(),
            }
            for n in qs
        ],
        'unread_count': unread_count,
        'server_time': timezone.now().isoformat(),
    })
