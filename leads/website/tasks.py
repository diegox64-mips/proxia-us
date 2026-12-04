from leads.celery import app
from celery import shared_task

import os
import redis
import requests
import simplejson as json

from clients.awshelper import DynamoHelper

@shared_task
def create_dynamic_lead(name, phone, email, source):
    dynamo = DynamoHelper()
    dynamo.create_user_registry(name, phone, email, source)
