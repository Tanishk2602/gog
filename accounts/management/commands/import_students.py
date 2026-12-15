import csv
from django.core.management.base import BaseCommand, CommandError
from accounts.models import StudentRecord


class Command(BaseCommand):
    help = 'Import StudentRecord rows from a CSV file, skipping duplicates.'

    def add_arguments(self, parser):
        parser.add_argument('csv_file', type=str, help='Path to the CSV file')

    def handle(self, *args, **options):
        csv_path = options['csv_file']
        added_count = 0
        skipped_count = 0

        try:
            with open(csv_path, mode='r', encoding='utf-8-sig', newline='') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    enrollment_no = row['enrollment_no'].strip()
                    mobile = row['mobile'].strip() or None

                    # Skip if enrollment_no or mobile already exists
                    if StudentRecord.objects.filter(enrollment_no=enrollment_no).exists():
                        skipped_count += 1
                        continue
                    if mobile and StudentRecord.objects.filter(mobile=mobile).exists():
                        skipped_count += 1
                        continue

                    StudentRecord.objects.create(
                        enrollment_no=enrollment_no,
                        name=row['name'].strip(),
                        college_email=row['college_email'].strip(),
                        mobile=mobile,
                        role=row['role'].strip() or 'student',
                        department=row['department'].strip(),
                    )
                    added_count += 1
        except FileNotFoundError:
            raise CommandError(f'File not found: {csv_path}')

        self.stdout.write(
            self.style.SUCCESS(f'Done! Added {added_count} rows, skipped {skipped_count} duplicates.')
        )
