# -*- coding: utf-8 -*-

import boto3
import os
import sys
import time
import pytz
import tempfile
import uuid
import requests
import json
import base64

from django.core.cache import cache
import logging

logger = logging.getLogger(__name__)

class AuthProvider:
    def __init__(self):
        self.url = os.environ.get('MS_AUTH_URL', '')
        self.client_id = os.environ.get('MS_CLIENT_ID', '')
        self.client_secret = os.environ.get('MS_CLIENT_SECRET', '')

    def get_token(self):
        token = cache.get("arceus-token")
        if not token:
            request = requests.post(self.url, data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret
            }, timeout=(3, 10))
            response = request.json()
            token = response["access_token"]
            cache.set("arceus-token", token, timeout=1800)
        
        return token

class S3Helper(object):
    def __init__(self):
        self.boto = boto3.client(
            's3',
            aws_access_key_id=os.environ['S3_ACCESS_KEY'],
            aws_secret_access_key=os.environ['S3_SECRET_KEY']
        )
        self.transfer = boto3.s3.transfer.S3Transfer(self.boto)
        self.KNOWN_TYPES = {
            'image/x-ms-bmp':   '.bmp',
            'image/gif':        '.gif',
            'image/ief':        '.ief',
            'image/jpe':        '.jpg',
            'image/jpg':        '.jpg',
            'image/jpeg':       '.jpg',
            'image/png':        '.png',
            'image/tiff':       '.tiff',
            'audio/mpeg':       '.mp3',
            'application/pdf':  '.pdf'
        }

    def upload(self, data, mime, fid = None):
        bucket = os.environ['S3_ASSETS_BUCKET']
        if not fid:
            fid = str(uuid.uuid4()).replace('-', '') + '.' + mime
        self.transfer.upload_file(data, bucket, fid, extra_args={'ACL': 'public-read'})
        return os.environ['S3_BASE_URL'] + fid
    
    def upload_file_with_metadata(self, data, mime, metadata=None, fid=None):
        bucket = os.environ['S3_ASSETS_BUCKET']
        if not fid:
            fid = str(uuid.uuid4()).replace('-', '') + self.KNOWN_TYPES.get(mime, '.jpg')
        extra_args = {
            'ACL': 'public-read',
            'ContentType': mime
        }
        if metadata and isinstance(metadata, dict):
            extra_args['Metadata'] = {str(k): str(v) for k, v in metadata.items()}
        self.transfer.upload_file(data, bucket, fid, extra_args=extra_args)
        return os.environ['S3_BASE_URL'] + fid

    def upload_file(self, data, mime):
        bucket = os.environ['S3_ASSETS_BUCKET']
        fid = (str(uuid.uuid4())).replace('-', '') + self.KNOWN_TYPES.get(mime, '.jpg')
        self.transfer.upload_file(data, bucket, fid,
            extra_args={
                'ACL': 'public-read',
                'ContentType': mime
            }
        )

        return os.environ['S3_BASE_URL'] + fid

class SESHelper(object):
    def __init__(self):
        self.client = boto3.client('ses',
            aws_access_key_id=os.environ['S3_ACCESS_KEY'],
            aws_secret_access_key=os.environ['S3_SECRET_KEY'],
            region_name='us-east-1'
        )

    def export(self, name, to, url, text):
        subject = "Relatório PROXIA"
        recover_html = """<div style="background: #f6f8f8; font-family: sans-serif; font-size: 14px; line-height: 20px;"><center><table class="x_table-content" style="border-top:5px solid #2A627E; background: #fff; width: 580px; padding: 30px;" border="0" cellpadding="0" cellspacing="0"><thead style="text-align: center;"><tr><td><img width="150px" src="https://static.proxia.local/emails/logo_empresarial.png"></td></tr></thead><tbody><tr></tr><tr><td style="padding: 30px 0 0 0;"><h4 style="font-size: 16px;">Olá %s,</h4>Recebemos uma solicitação de exportaçao de %s para o e-mail:<br><strong>%s</strong> <p><strong>Para baixar os leads</strong>, <a style="color: #23526a; text-decoration: none;" href="%s" target="_blank">clique aqui.</a></p><br><p>Caso não tenha solicitado,<br>desconsidere esta mensagem.</p><br><p>PROXIA</p></td></tr></tbody></table><table style="background: #2A627E; color: #fff; width: 580px; padding: 10px; font-size: 12px;" border="0" cellpadding="0" cellspacing="0"> <tbody><tr><td align="center">© 2020 PROXIA Empresarial </td></tr></tbody></table></center></div>""" % (name, text, to, url)
        recover_body = """Olá %s, Recebemos uma solicitação de exportação de leads para o e-mail""" % (name)
        
        self.send(to, subject, recover_body, recover_html)

    def send(self, to, subject, body, html):
        try:
            response = self.client.send_email(
                Source='noreply@proxia.local',
                Destination={
                    'ToAddresses': [
                        to,
                    ],
                },
                Message={
                    'Body': {
                        'Html': {
                            'Charset': 'UTF-8',
                            'Data': html,
                        },
                        'Text': {
                            'Charset': 'UTF-8',
                            'Data': body,
                        },
                    },
                    'Subject': {
                        'Charset': 'UTF-8',
                        'Data': subject,
                    },
                },
            )
            if response['ResponseMetadata']['HTTPStatusCode'] == 200:
                return True
            else:
                return False
        except Exception:
            logger.exception("[SES] Falha ao enviar e-mail para %s (assunto: %s)", to, subject)
            return False

class GenerateApiGatwwayToken(object):
    def __init__(self):
        self.url = os.environ.get('MS_AUTH_URL', '')
        self.client_id = os.environ.get('MS_CLIENT_ID', '')
        self.client_secret = os.environ.get('MS_CLIENT_SECRET', '')
        self.access_token = self.get_token()

    def get_token(self):
        token = cache.get("arceus-token")
        if not token:
            request = requests.post(self.url, data={
                "grant_type": "client_credentials",
                "scope": os.environ.get('MS_AUTH_SCOPE', 'proxia/plataforma'),
                "client_id": self.client_id,
                "client_secret": self.client_secret
            })
            response = request.json()
            token = response["access_token"]
            cache.set("arceus-token", token, timeout=1800)

class NotificationHelper(object):
    def __init__(self):
        self.access_token = AuthProvider().get_token()
        self.ms_url = os.environ.get('API_GTW_URL', '') + "/notifications"
    
    def create_endpoint(self, device, token):
        request = requests.post(f"{self.ms_url}/v1/endpoints/application", 
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }, 
            data=json.dumps({  
                "device": str(device),
                "token": str(token)
            })
        )
        if request.status_code != 200:
            return None
        
        response = request.json()
        return response["endpoint"]
    
    def register_on_topic(self, arn, endpoint):
        request = requests.post(f"{self.ms_url}/v1/topics", 
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }, 
            data=json.dumps({  
                "arn": str(arn),
                "endpoint": str(endpoint)
            })
        )

        return request.status_code
    
    def send_message_to_endpoint(self, title, message, endpoint):
        request = requests.post(f"{self.ms_url}/v1/topics/message", 
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }, 
            data=json.dumps({  
                "title": str(title),
                "message": str(message),
                "endpoint": str(endpoint)
            }),
            timeout=(3, 10),
        )

        return request.status_code

class DynamoHelper(object):
    def __init__(self):
        self.url = os.environ.get('MS_AUTH_URL', '')
        self.client_id = os.environ.get('MS_CLIENT_ID', '')
        self.client_secret = os.environ.get('MS_CLIENT_SECRET', '')
        self.access_token = self.get_token()
        self.ms_url = os.environ.get('MS_URL', '') + "/dynamo"

    def get_token(self):
        token = cache.get("arceus-token")
        if not token:
            request = requests.post(self.url, data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret
            })
            response = request.json()
            token = response["access_token"]
            cache.set("arceus-token", token, timeout=1800)
        
        return token
    
    def create_user_registry(self, name, phone, email, source):
        request = requests.post(f"{self.ms_url}/v1/create/lead", 
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }, 
            data=json.dumps({  
                "name": str(name) if name is not None else "-",
                "phone": int(phone.replace(" ", "")) if phone is not None else "99999999999",
                "email": str(email).lower(),
                "source": str(source),
                "table": "leads_campaigns"
            })
        )

        return request.status_code

class WebhookHeaper(object):
    def __init__(self):
        self.url = os.environ.get('MS_AUTH_URL', '')
        self.client_id = os.environ.get('MS_CLIENT_ID', '')
        self.client_secret = os.environ.get('MS_CLIENT_SECRET', '')
        self.access_token = self.get_token()
        self.ms_url = os.environ.get('API_GTW_URL', '') + "/webhook"

    def get_token(self):
        token = cache.get("arceus-token")
        if not token:
            request = requests.post(self.url, data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret
            })
            response = request.json()
            token = response["access_token"]
            cache.set("arceus-token", token, timeout=1800)
        
        return token
    
    def send_event(self, lead):
        request = requests.post(f"{self.ms_url}/event", 
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }, 
            data=lead
        )

        return request.status_code

class CloudWatchLogs(object):
    def __init__(self):
        self.client = boto3.client('logs',
            aws_access_key_id=os.environ['S3_ACCESS_KEY'],
            aws_secret_access_key=os.environ['S3_SECRET_KEY'],
            region_name='us-east-1'
        )

    def create_log(self, event, log_group, log_stream):

        last_token = self.client.describe_log_streams(logGroupName=log_group)
        print(last_token['logStreams'])

        self.client.put_log_events(
            logGroupName=log_group,
            logStreamName=log_stream,
            logEvents=[
                {
                    'timestamp': int(round(time.time() * 1000)),
                    'message': event
                }
            ],
            sequenceToken=last_token['logStreams'][0]['uploadSequenceToken']
        )

class PDFGeneratorkHelper(object):
    def __init__(self):
        self.url = os.environ.get('MS_AUTH_URL', '')
        self.client_id = os.environ.get('MS_CLIENT_ID', '')
        self.client_secret = os.environ.get('MS_CLIENT_SECRET', '')
        self.access_token = self.get_token()
        self.ms_url = os.environ.get('API_GTW_URL', '') + "/utils-pdf"

    def get_token(self):
        token = cache.get("arceus-token")
        if not token:
            request = requests.post(self.url, data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret
            })
            response = request.json()
            token = response["access_token"]
            cache.set("arceus-token", token, timeout=1800)
        
        return token
    
    def generate_pdf(self, data):
        request = requests.post(f"{self.ms_url}/proposal/generate", 
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }, 
            data=json.dumps(data)
        )
        print (request.status_code)
        print (request.json())
        return request.json()

class WhatsappProviderHelper(object):
    def __init__(self):
        self.access_token = AuthProvider().get_token()
        self.ms_url = os.environ.get('API_GTW_URL', '') + "/atom"
    
    def start_session(self, session_id):
        request = requests.get(f"{self.ms_url}/session/start/{session_id}", 
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }
        )
        print (request.json())
        if request.status_code == 200:
            return request.json()["message"]
        return False
        # return request.status_code == 200 and request.json()["message"]

    def get_session_status(self, session_id):
        request = requests.get(f"{self.ms_url}/session/status/{session_id}",
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }
        )
        print (request.json())
        return request.status_code == 200 and request.json()["message"]

    def get_qrcode_image(self, session_id):
        request = requests.get(f"{self.ms_url}/session/qr/{session_id}/image",
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }
        )
        image_base64 = base64.b64encode(request.content).decode('utf-8')
        return image_base64
        # return request.status_code == 200 and request.json()["message"]
    
    def remove_session(self, session_id):
        request = requests.get(f"{self.ms_url}/session/terminate/{session_id}",
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            }
        )
        print (request.json())
        return request.status_code == 200 and request.json()["success"]
    
    def send_message(self, session_id, to, content):
        request = requests.post(f"{self.ms_url}/client/sendMessage/{session_id}",
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            },
            data=json.dumps({
                "chatId": to,
                "contentType": "string",
                "content": content
            })
        )
        print (request.json())
        return request.status_code == 200 and request.json()["success"]
    
    def send_media_message(self, session_id, to, content):
        request = requests.post(f"{self.ms_url}/client/sendMessage/{session_id}",
            headers={
                "Content-Type": "application/json",
                "Authorization": self.access_token
            },
            data=json.dumps({
                "chatId": to,
                "contentType": "MessageMediaFromURL",
                "content": content
            })
        )
        print (request.json())
        return request.status_code == 200 and request.json()["success"]

class ActiveCampaignClient:
    def __init__(self, api_url: str, api_token: str, form_id: str):
        self.api_url = api_url.rstrip('/')
        self.headers = {
            "Api-Token": api_token,
            "Content-Type": "application/json"
        }
        self.form_id = form_id

    def sync_contact(self, email: str, first_name: str, last_name: str = "", phone: str = "") -> dict:
        """Create or update a contact. Returns the contact JSON."""
        payload = {
            "contact": {
                "email": email,
                "firstName": first_name,
                "lastName": last_name,
                "phone": phone
            }
        }
        r = requests.post(f"{self.api_url}/api/3/contact/sync",
                          json=payload, headers=self.headers)
        r.raise_for_status()
        return r.json()["contact"]

    def get_or_create_tag(self, tag_name: str) -> str:
        """Fetch an existing tag by name or create it. Returns tag ID."""
        r = requests.get(f"{self.api_url}/api/3/tags",
                         params={"search": tag_name}, headers=self.headers)
        r.raise_for_status()
        tags = r.json().get("tags", [])
        for t in tags:
            if t.get("tag") == tag_name:
                return t["id"]

        # 2) Not found → create
        payload = {"tag": {"tag": tag_name, "tagType": "contact", "description": ""}}
        r = requests.post(f"{self.api_url}/api/3/tags",
                          json=payload, headers=self.headers)
        r.raise_for_status()
        return r.json()["tag"]["id"]

    def add_tag_to_contact(self, contact_id: str, tag_name: str):
        """Attach a tag to a contact (will create the tag if needed)."""
        tag_id = self.get_or_create_tag(tag_name)
        payload = {"contactTag": {"contact": contact_id, "tag": tag_id}}
        r = requests.post(f"{self.api_url}/api/3/contactTags",
                          json=payload, headers=self.headers)
        r.raise_for_status()

    def submit_form(self, contact_id: str, automation_id: str):
        """
        Submit the contact to your ActiveCampaign form.
        This triggers any automations tied to the form.
        """
        payload = {
            "contactAutomation": {
                "contact": contact_id,
                "automation": automation_id
            }
        }
        r = requests.post(f"{self.api_url}/api/3/contactAutomations",
                          json=payload, headers=self.headers)
        r.raise_for_status()
        return r.json()["contactAutomation"]["id"]

    def add_contact(self, email: str, first_name: str, phone: str, tag: str, last_name: str = ""):
        """
        Full workflow:
          1) sync contact
          2) add tag
          3) submit form
        """
        contact = self.sync_contact(email, first_name, last_name, phone)
        self.add_tag_to_contact(contact["id"], tag)
        self.submit_form(contact["id"], self.form_id)
        return contact["id"]