import os
from datetime import datetime
from django.utils import timezone

from django.core.cache import cache

from clients.models import Company
from clients.models import User

from chats.models import Context

from rest_framework.authtoken.models import Token

from django.core.management.base import BaseCommand

class Command(BaseCommand):
	def handle(self, *args, **options):
		self.stdout.write(self.style.SUCCESS('Successfully initiated Normalized Companies and Users'))
		campanies = Company.objects.filter(max_date_plan__lte=timezone.now())
		for c in campanies:
			c.active = False
			c.save()

			for u in User.objects.filter(company=c):
				u.is_active = False
				u.save()
				cache.delete(f"user.{u.pk}")

				for t in Token.objects.filter(user=u):
					t.delete()
			
		excluded_status = [1, 2, 3]
		leads = Context.objects.exclude(status__in=excluded_status)
		print (leads.count())

		for r in leads:
			print(r.pk)
			r.delete()
