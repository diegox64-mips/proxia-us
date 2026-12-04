# -*- coding: utf-8 -*-

import uuid
from datetime import datetime, timedelta
from django.utils import timezone

from django.contrib import messages
from django.core.cache import cache
from django.shortcuts import redirect
from django.contrib.auth import authenticate, login, logout
from pages.tasks import reset_user_password

from clients.awshelper import SESHelper

from clients.models import User
from clients.models import Central, Company

def login_auth(request):
    logout(request)
    username = password = ''
    if request.POST:
        username = request.POST['username']
        password = request.POST['password']

        user = authenticate(username=username, password=password)
        if user and user.is_active:
            user = User.objects.select_related("central", "company").get(username=user.username)
            if user.central.active and not user.tester:
                cache.set(f"user.{user.pk}", user, timeout=None)
                if user.role == "centrais":
                    login(request, user)
                    return redirect('/')
                elif user.role == "recepcionistas":
                    if user.company and user.company.active:
                        login(request, user)
                        return redirect('/schedules/')
                elif user.role == "credito":
                    login(request, user)
                    return redirect('/salesmanagement/credit/analysis/')
                elif user.role == "contrato":
                    login(request, user)
                    return redirect('/salesmanagement/contract/')
                elif user.role == "vendas":
                    login(request, user)
                    return redirect('/settings/central/empreendimentos/')
                else:
                    if user.company.active:
                        if user.is_proxia_user:
                            if user.company.max_date_plan > timezone.now():
                                login(request, user)
                                return redirect('/blog/')
                        else:
                            login(request, user)
                            return redirect('/blog/')
    messages.warning(request, 'Usuario ou senha incorreta!!')
    logout(request)
    return redirect('/login/')

def logout_auth(request):
    logout(request)
    return redirect('/login/')

def recover(request):
    if request.POST:
        username = request.POST.get('username')
        user = User.objects.filter(central__active=True, username=username, is_active=True).first()
        if user:
            token = str(uuid.uuid4()).replace("-", "")
            if user.recover_token:
                token = user.recover_token
            user.recover_token = token
            user.save()

            reset_user_password.delay(user.username, token)
        messages.warning(request, 'sended')
    
    return redirect('/login/recover/')
