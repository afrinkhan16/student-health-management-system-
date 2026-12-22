from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    ROLE_CHOICES = [
        ('admin', 'Admin'),
        ('doctor', 'Doctor'),
        ('patient', 'Patient'),
        ('accountant', 'Accountant'),
        ('teacher', 'Teacher'),
    ]
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='patient')

    def __str__(self):
        return self.username


class Patient(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='patient_profile')
    student_id = models.CharField(max_length=30, unique=True, null=True, blank=True)
    intake = models.CharField(max_length=20, blank=True, default='')
    section = models.CharField(max_length=20, blank=True, default='')
    department = models.CharField(max_length=80, blank=True, default='')
    age = models.PositiveIntegerField(null=True, blank=True)
    gender = models.CharField(max_length=10, choices=[('male', 'Male'), ('female', 'Female'), ('other', 'Other')], null=True, blank=True)
    phone = models.CharField(max_length=15, null=True, blank=True)
    address = models.TextField(null=True, blank=True)
    medical_history = models.TextField(null=True, blank=True)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.student_id:
            self.student_id = f"STU-2026-{self.id:04d}"
            Patient.objects.filter(pk=self.pk).update(student_id=self.student_id)

    def __str__(self):
        sid = self.student_id or f"STU-{self.id}"
        return f"{self.user.first_name} {self.user.last_name} ({sid})"


class Doctor(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='doctor_profile')
    specialization = models.CharField(max_length=100)
    is_available = models.BooleanField(default=True)

    def __str__(self):
        return f"Dr. {self.user.first_name} {self.user.last_name}"


class Schedule(models.Model):
    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name='schedules')
    day_of_week = models.CharField(max_length=20, choices=[
        ('monday', 'Monday'), ('tuesday', 'Tuesday'), ('wednesday', 'Wednesday'),
        ('thursday', 'Thursday'), ('friday', 'Friday'), ('saturday', 'Saturday'), ('sunday', 'Sunday')
    ])
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_available = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.doctor.user.username} - {self.day_of_week} ({self.start_time} to {self.end_time})"


class Appointment(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled')
    ]
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='appointments')
    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name='appointments')
    date = models.DateField()
    time = models.TimeField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    is_emergency = models.BooleanField(default=False)
    symptoms = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.patient.user.username} with {self.doctor.user.username} on {self.date} at {self.time}"


class Prescription(models.Model):
    appointment = models.OneToOneField(Appointment, on_delete=models.CASCADE, related_name='prescription')
    medicine_list = models.TextField()
    diagnosis = models.TextField()
    doctor_notes = models.TextField(null=True, blank=True)
    student_id_snapshot = models.CharField(max_length=30, blank=True, default='')
    verification_code = models.CharField(max_length=40, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.student_id_snapshot and self.appointment_id:
            self.student_id_snapshot = self.appointment.patient.student_id or f"STU-2026-{self.appointment.patient.id:04d}"
        super().save(*args, **kwargs)
        if not self.verification_code:
            self.verification_code = f"UHC-RX-2026-{self.id:04d}"
            Prescription.objects.filter(pk=self.pk).update(verification_code=self.verification_code)

    def __str__(self):
        return f"Prescription {self.verification_code or self.id} for {self.student_id_snapshot or self.appointment.patient.user.username}"


class CourseClass(models.Model):
    course_code = models.CharField(max_length=20)
    course_name = models.CharField(max_length=120)
    instructor_name = models.CharField(max_length=100)
    venue = models.CharField(max_length=120)
    time_slot = models.CharField(max_length=50)
    schedule_note = models.CharField(max_length=80, blank=True, default='Twice weekly')
    status_label = models.CharField(max_length=40, blank=True, default='ONGOING NOW')
    accent_color = models.CharField(max_length=20, blank=True, default='amber')

    def __str__(self):
        return f"{self.course_code} - {self.course_name}"


class AcademicSupportRequest(models.Model):
    FACULTY_STATUS_CHOICES = [
        ('pending', 'Pending Faculty Review'),
        ('approved', 'Approved (Excused Absence)'),
        ('rejected', 'Declined'),
    ]
    DEFAULT_STATEMENT = (
        "I want to notify my authorized academic advisor about my health-related academic support request."
    )

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='support_requests')
    course_class = models.ForeignKey(CourseClass, on_delete=models.CASCADE, related_name='support_requests')
    faculty = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='assigned_support_requests', limit_choices_to={'role': 'teacher'}
    )
    appointment = models.ForeignKey(
        Appointment, on_delete=models.SET_NULL, null=True, blank=True, related_name='support_requests'
    )
    absence_date = models.DateField()
    sickness_details = models.TextField()
    statement = models.TextField(default=DEFAULT_STATEMENT)
    faculty_status = models.CharField(max_length=20, choices=FACULTY_STATUS_CHOICES, default='pending')
    faculty_valid_reason = models.TextField(blank=True, default='')
    absence_recorded = models.BooleanField(default=False)
    reviewed_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='reviewed_support_requests'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.patient.student_id or self.patient.user.username} - {self.course_class.course_code} ({self.faculty_status})"


class StudentCourseEnrollment(models.Model):
    """Links a specific student to specific courses — their personal routine."""
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='enrollments')
    course = models.ForeignKey(CourseClass, on_delete=models.CASCADE, related_name='enrollments')
    enrolled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('patient', 'course')

    def __str__(self):
        return f"{self.patient.student_id} → {self.course.course_code}"


class TeacherContactRequest(models.Model):
    """Student sends a contact/support request directly to a chosen teacher."""
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('seen', 'Seen'),
        ('responded', 'Responded'),
    ]
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='teacher_requests')
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_requests',
                                limit_choices_to={'role': 'teacher'})
    student_id = models.CharField(max_length=30, blank=True)
    intake = models.CharField(max_length=20, blank=True)
    section = models.CharField(max_length=10, blank=True)
    department = models.CharField(max_length=80, blank=True)
    message = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.student_id} → {self.teacher.get_full_name()} ({self.status})"


class Medicine(models.Model):
    name = models.CharField(max_length=120, unique=True)
    stock = models.PositiveIntegerField(default=50)
    low_stock_threshold = models.PositiveIntegerField(default=10)

    @property
    def is_low_stock(self):
        return self.stock <= self.low_stock_threshold

    def __str__(self):
        return f"{self.name} ({self.stock})"


class Bill(models.Model):
    appointment = models.OneToOneField(Appointment, on_delete=models.CASCADE, related_name='bill')
    consultation_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    medicine_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    payment_status = models.CharField(max_length=20, choices=[
        ('pending', 'Pending'),
        ('paid', 'Paid')
    ], default='pending')

    def save(self, *args, **kwargs):
        self.total_amount = self.consultation_fee + self.medicine_cost
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Bill for {self.appointment.patient.user.username} - {self.payment_status}"


class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Notification for {self.user.username}"
