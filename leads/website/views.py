import pytz

from datetime import datetime, timedelta

from django.core.cache import cache
from django.contrib.auth.models import Group
from rest_framework.response import Response
from rest_framework.decorators import api_view

from clients.models import User
from clients.models import Central
from clients.models import Company

from website.tasks import create_dynamic_lead
from website.validators import CreateCompanyValidator

@api_view(["POST"])
def create_company(request):
    serializer = CreateCompanyValidator(data=request.data)
    if serializer.is_valid(raise_exception=True):
        name = serializer.data["name"]
        phone = serializer.data["phone"]
        email = serializer.data["email"]
        email = email.lower().strip()
        phone = phone.replace("(", "").replace(")", "").replace("-", "").replace(".", "").replace(" ", "").strip()
        password = serializer.data["password"]
        source = serializer.data["source"]
        create_dynamic_lead.delay(name, phone, email, source)

        if User.objects.filter(username=email).exists():
            return Response(status=404)
        
        max_date = datetime.strptime('2021-06-09 23:59:00' , '%Y-%m-%d %H:%M:%S')
        
        central = Central.get_proxia()
        company = Company(central=central, name=name, max_user=int(1), max_date_plan=max_date, is_subscriber=False, active=True)
        company.save()
        
        user = User(central=central, company=company, first_name=name, username=email, password=password)
        user.save()

        permission = Group.objects.get(name="clientes")
        user.groups.add(permission)

        return Response(status=200)