import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create the initial LabOps administrator when bootstrap credentials are configured."

    def handle(self, *args, **options):
        username = os.environ.get("LABOPS_ADMIN_USERNAME", "").strip()
        password = os.environ.get("LABOPS_ADMIN_PASSWORD", "")
        if not username and not password:
            return
        if not username or not password:
            raise CommandError("Both LABOPS_ADMIN_USERNAME and LABOPS_ADMIN_PASSWORD are required.")

        email = os.environ.get("LABOPS_ADMIN_EMAIL", "")
        user_model = get_user_model()
        user, created = user_model.objects.get_or_create(
            username=username,
            defaults={"email": email},
        )
        if created:
            user.is_staff = True
            user.is_superuser = True
            user.set_password(password)
            user.save()
            self.stdout.write("Created initial LabOps administrator.")
        elif not user.is_staff or not user.is_superuser:
            raise CommandError("The configured bootstrap account exists but is not an administrator.")
        elif email and user.email != email:
            user.email = email
            user.save(update_fields=("email",))