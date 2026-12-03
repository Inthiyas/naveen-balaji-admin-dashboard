import re
from datetime import date

from django import forms

from .models import Admission, Course, Payment, Student

PHONE_RE = re.compile(r"[+0-9()\-\s]{7,20}")
DATE = {"type": "date"}


class StyledForm(forms.Form):
    full_width = {"address", "description", "notes"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")


def clean_phone_value(value, required=True):
    value = (value or "").strip()
    if not value and not required:
        return value
    if not PHONE_RE.fullmatch(value) or len(re.sub(r"\D", "", value)) < 7:
        raise forms.ValidationError("Enter a valid phone number (at least 7 digits).")
    return value


class StudentForm(StyledForm):
    full_name = forms.CharField(max_length=120)
    email = forms.EmailField()
    phone = forms.CharField(max_length=20)
    date_of_birth = forms.DateField(widget=forms.DateInput(attrs=DATE), required=False)
    gender = forms.ChoiceField(choices=[(x, x) for x in ("Female", "Male", "Other", "Prefer not to say")])
    guardian_name = forms.CharField(max_length=120, required=False, label="Parent / guardian name")
    guardian_phone = forms.CharField(max_length=20, required=False, label="Parent / guardian phone")
    city = forms.CharField(max_length=60, required=False)
    address = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False)
    course_id = forms.ChoiceField(label="Course")
    admission_date = forms.DateField(widget=forms.DateInput(attrs=DATE), initial=date.today)
    course_fee = forms.DecimalField(min_value=0, max_digits=12, decimal_places=2,
                                    help_text="Filled from the course. Lower it to give a discount or scholarship.")
    status = forms.ChoiceField(choices=[(x, x) for x in ("Active", "Inactive", "Completed", "Dropped")])
    initial_payment = forms.DecimalField(min_value=0, max_digits=12, decimal_places=2, initial=0, required=False,
                                         label="Initial payment (optional)")
    initial_method = forms.ChoiceField(choices=[(m, m) for m in Payment.METHODS], label="Initial payment method")

    def __init__(self, *args, editing=False, **kwargs):
        super().__init__(*args, **kwargs)
        courses = Course.all()
        self.fields["course_id"].choices = [("", "Select a course…")] + [
            (c["course_id"], f"{c['course_name']} ({c['course_id']}){'' if c['status'] == 'Active' else ' · inactive'}")
            for c in courses]
        # Fees are exposed to JS so choosing a course fills in its fee.
        self.fields["course_id"].widget.attrs["data-course-fees"] = "|".join(
            f"{c['course_id']}={c['course_fee']}" for c in courses)
        if editing:
            # Payments are managed in the ledger, not by editing the student.
            del self.fields["initial_payment"], self.fields["initial_method"]

    def clean_phone(self):
        return clean_phone_value(self.cleaned_data["phone"])

    def clean_guardian_phone(self):
        return clean_phone_value(self.cleaned_data.get("guardian_phone"), required=False)

    def clean_full_name(self):
        return " ".join(self.cleaned_data["full_name"].split())

    def clean_date_of_birth(self):
        dob = self.cleaned_data.get("date_of_birth")
        if dob and dob >= date.today():
            raise forms.ValidationError("Date of birth must be in the past.")
        return dob

    def clean(self):
        data = super().clean()
        fee, paid = data.get("course_fee"), data.get("initial_payment") or 0
        if "initial_payment" in self.fields and fee is not None and paid > fee:
            self.add_error("initial_payment", "Initial payment cannot exceed the course fee.")
        return data


class CourseForm(StyledForm):
    course_name = forms.CharField(max_length=120)
    duration = forms.CharField(max_length=80, help_text="For example: 6 months, 1 year")
    course_fee = forms.DecimalField(min_value=0, max_digits=12, decimal_places=2)
    capacity = forms.IntegerField(min_value=1, required=False, help_text="Maximum seats. Leave empty for unlimited.")
    instructor = forms.CharField(max_length=120, required=False)
    schedule = forms.CharField(max_length=120, required=False, help_text="For example: Mon–Fri, 9:00–11:00 AM")
    status = forms.ChoiceField(choices=[("Active", "Active"), ("Inactive", "Inactive")])
    description = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False)


class AdmissionForm(StyledForm):
    student_id = forms.ChoiceField(label="Student")
    course_id = forms.ChoiceField(label="Course")
    admission_date = forms.DateField(widget=forms.DateInput(attrs=DATE), initial=date.today)
    course_fee = forms.DecimalField(min_value=0, max_digits=12, decimal_places=2, label="Fee at admission")
    status = forms.ChoiceField(choices=[(x, x) for x in Admission.STATUSES])
    notes = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        courses = Course.all(active_only=True)
        self.fields["student_id"].choices = [("", "Select a student…")] + Student.choices()
        self.fields["course_id"].choices = [("", "Select a course…")] + [
            (c["course_id"], f"{c['course_name']} ({c['course_id']})") for c in courses]
        self.fields["course_id"].widget.attrs["data-course-fees"] = "|".join(
            f"{c['course_id']}={c['course_fee']}" for c in courses)


class PaymentForm(StyledForm):
    student_id = forms.ChoiceField(label="Student")
    amount = forms.DecimalField(min_value=0.01, max_digits=12, decimal_places=2)
    payment_date = forms.DateField(widget=forms.DateInput(attrs=DATE), initial=date.today)
    method = forms.ChoiceField(choices=[(m, m) for m in Payment.METHODS])
    reference = forms.CharField(max_length=100, required=False, help_text="UPI / transaction / cheque number")
    notes = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["student_id"].choices = [("", "Select a student…")] + Student.choices()

    def clean_payment_date(self):
        d = self.cleaned_data["payment_date"]
        if d > date.today():
            raise forms.ValidationError("Payment date cannot be in the future.")
        return d
