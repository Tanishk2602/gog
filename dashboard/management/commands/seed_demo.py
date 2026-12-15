import random
from datetime import timedelta

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone
from faker import Faker

from accounts.models import StudentRecord, User
from incidents.models import Category, Incident, Location, STATUS_CHOICES, StatusLog
from incidents.services import route_and_prioritize_incident


class Command(BaseCommand):
    help = 'Seed 6 demo users and 80 incidents over the last 30 days (safe to run twice).'

    def handle(self, *args, **options):
        fake = Faker()

        if Category.objects.count() == 0 or Location.objects.count() == 0:
            call_command('loaddata', 'initial_data')

        demo_profiles = [
            ('DEMO_STU1', 'Aarav Demo', 'demo_stu1@college.edu', 'student', 'CSE', False),
            ('DEMO_STU2', 'Priya Demo', 'demo_stu2@college.edu', 'student', 'ECE', False),
            ('DEMO_FAC1', 'Dr. Mehta Demo', 'demo_fac1@college.edu', 'faculty', 'Electrical', False),
            ('DEMO_SEC1', 'Vikram Security', 'demo_sec1@college.edu', 'security', 'Security', False),
            ('DEMO_COM1', 'Dr. Rao Committee', 'demo_com1@college.edu', 'committee', 'Committee', False),
            ('DEMO_ADM1', 'Campus Admin', 'demo_adm1@college.edu', 'admin', 'Admin', True),
        ]

        users = {}
        for enroll, name, email, role, dept, is_staff in demo_profiles:
            StudentRecord.objects.get_or_create(
                enrollment_no=enroll,
                defaults={
                    'name': name,
                    'college_email': email,
                    'role': role,
                    'department': dept,
                },
            )
            user, _ = User.objects.get_or_create(
                enrollment_no=enroll,
                defaults={
                    'email': email,
                    'first_name': name,
                    'role': role,
                    'department': dept,
                    'is_staff': is_staff,
                },
            )
            default_passwords = {
                'DEMO_ADM1': 'Admin@123',
                'DEMO_FAC1': 'Faculty@123',
                'DEMO_STU1': 'Student@123',
            }
            if enroll in default_passwords and not user.has_usable_password():
                user.set_password(default_passwords[enroll])
                user.save(update_fields=['password'])
            users[role if role != 'student' else enroll] = user

        existing_demo_count = Incident.objects.filter(
            reporter__enrollment_no__startswith='DEMO_'
        ).count()
        if existing_demo_count >= 80:
            self.stdout.write(
                self.style.WARNING(f'Demo data already seeded ({existing_demo_count} incidents). Skipping.')
            )
            return

        categories = list(Category.objects.all())
        locations = list(Location.objects.all())
        statuses = [s[0] for s in STATUS_CHOICES]
        reporters = [users['DEMO_STU1'], users['DEMO_STU2']]
        now = timezone.now()

        created_count = 0
        logs_to_create = []
        to_seed = 80 - existing_demo_count

        for _ in range(to_seed):
            days_ago = random.randint(0, 29)
            created_dt = now - timedelta(days=days_ago, hours=random.randint(0, 23))
            cat = random.choice(categories)
            loc = random.choice(locations)
            reporter = random.choice(reporters)
            status = random.choice(statuses)
            is_emerg = (cat.name == 'Medical Emergency') or (random.random() < 0.1)

            inc = Incident(
                reporter=reporter,
                category=cat,
                location=loc,
                description=fake.paragraph(nb_sentences=2),
                status=status,
                is_emergency=is_emerg,
            )
            route_and_prioritize_incident(inc)

            # Generate ticket_id using the backdated date
            date_str = created_dt.strftime('%Y%m%d')
            prefix = f"CMP-{date_str}-"
            last_inc = Incident.objects.filter(ticket_id__startswith=prefix).order_by('-ticket_id').first()
            next_num = int(last_inc.ticket_id.split('-')[-1]) + 1 if last_inc else 1
            inc.ticket_id = f"{prefix}{next_num:04d}"

            if status in ('resolved', 'closed'):
                inc.resolved_at = created_dt + timedelta(hours=random.randint(1, 48))

            inc.save()
            Incident.objects.filter(pk=inc.pk).update(created_at=created_dt)

            logs_to_create.append(
                StatusLog(
                    incident=inc,
                    old_status='',
                    new_status='submitted',
                    changed_by=reporter,
                    remark='Demo seeded report.',
                )
            )
            if status != 'submitted':
                logs_to_create.append(
                    StatusLog(
                        incident=inc,
                        old_status='submitted',
                        new_status=status,
                        changed_by=users['admin'],
                        remark=f'Demo status set to {status}.',
                    )
                )
            created_count += 1

        StatusLog.objects.bulk_create(logs_to_create)
        self.stdout.write(self.style.SUCCESS(f'Successfully seeded 6 demo users and {created_count} incidents.'))
