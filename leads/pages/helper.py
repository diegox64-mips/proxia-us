import os
import uuid
import requests
import zipfile
import io
import mimetypes

from datetime import datetime, timedelta

from clients.awshelper import S3Helper

from django.utils.text import slugify
from django.utils import timezone

from django.conf import settings as django_config
from django.core.files.storage import FileSystemStorage
from django.core.exceptions import SuspiciousFileOperation

MAX_UPLOAD_SIZE = 20 * 1024 * 1024  # 20MB
ALLOWED_UPLOAD_EXTENSIONS = {'csv', 'pdf', 'doc', 'docx', 'jpg', 'jpeg', 'png'}


def format_phone(phone):
    return phone.replace('(', '').replace(')', '').replace(' ', '').replace('-','')

def generate_uuid():
    return str(uuid.uuid4()).replace('-', '')

def upload_archive_v2(file_content, original_name):
    """
    Upload a file using FileSystemStorage and then to S3 using S3Helper.
    Supports both decoded base64 content and file-like objects.
    
    :param file_content: Decoded base64 content (bytes)
    :param original_name: Original file name (string, e.g., "example.png")
    :return: URL of the uploaded file in S3
    """
    if not original_name:
        raise ValueError("Original file name must be provided.")
    
    # Generate slugified name and extension
    original_name, extension = os.path.splitext(original_name)
    slugified_name = slugify(original_name)
    extension = extension.lower()

    # Generate a unique file name
    unique_name = f"{slugified_name}-{uuid.uuid4()}{extension}"

    # Wrap file_content in a file-like object
    file_like_object = io.BytesIO(file_content)

    # Use FileSystemStorage
    fs = FileSystemStorage()
    file_name = fs.save(unique_name, file_like_object)
    file_url = fs.url(file_name)

    # Get the absolute path of the saved file
    file_path = os.path.join(fs.location, file_name)

    # Detect MIME type
    mime_type, _ = mimetypes.guess_type(file_path)
    if not mime_type:
        raise ValueError(f"Could not determine MIME type for file: {file_name}")

    # Upload to S3
    s3helper = S3Helper()
    s3_url = s3helper.upload(file_path, mime_type, file_name)

    # Optional: Clean up the local file after upload
    if os.path.exists(file_path):
        os.remove(file_path)
    
    return s3_url

def upload_archive(file, name = False):
    if file.size > MAX_UPLOAD_SIZE:
        raise SuspiciousFileOperation(f"Arquivo excede o tamanho máximo permitido ({MAX_UPLOAD_SIZE // (1024 * 1024)}MB)")

    fs = FileSystemStorage()
    # Extensão pelo splitext do nome original: antes eram os 3 últimos
    # caracteres do nome já "slugificado" (sem o ponto), o que recusava .jpeg
    # (lido como "peg") e mostrava ".lsx" para .xlsx.
    base, ext = os.path.splitext(file.name)
    name = slugify(base)
    mime = ext.lstrip('.').lower()

    if mime not in ALLOWED_UPLOAD_EXTENSIONS:
        raise SuspiciousFileOperation(
            f"Tipo de arquivo não permitido: .{mime or '?'} "
            f"(aceitos: {', '.join(sorted('.' + e for e in ALLOWED_UPLOAD_EXTENSIONS))})"
        )

    # name = f"{name}.{mime}"
    # name = name.split('.')
    # uuid_name = str(uuid.uuid1())
    # filename = uuid_name + '.' + name[1]
    filename = f"{name}-{str(uuid.uuid4())}.{mime}"
    filename = fs.save(filename, file)
    uploaded_file_url = fs.url(filename)
    path = django_config.MEDIA_ROOT + uploaded_file_url.replace('/media/','/')

    s3helper = S3Helper()
    url = s3helper.upload(path, mime, filename)

    return url

def upload_file_to_bucket_path(file, user, folder):
    fs = FileSystemStorage()

    file_name, file_extension = os.path.splitext(file.name)
    fullname = slugify(file_name)

    final_name = f"{user.central.pk}-{(user.company.pk if user.company else '')}-{fullname}-{generate_uuid()}{file_extension}"
    
    final_name = fs.save(final_name, file)
    uploaded_file_url = fs.url(final_name)
    path = django_config.MEDIA_ROOT + uploaded_file_url.replace('/media/','/')

    s3helper = S3Helper()
    url = s3helper.upload(path, file_extension, f"{folder}{final_name}")

    return url

def upload_file_to_bucket_path_v2(file, folder):
    fs = FileSystemStorage()

    file_name, file_extension = os.path.splitext(file.name)
    fullname = slugify(file_name)

    final_name = f"{fullname}{file_extension}"
    
    final_name = fs.save(final_name, file)
    uploaded_file_url = fs.url(final_name)
    path = django_config.MEDIA_ROOT + uploaded_file_url.replace('/media/','/')

    s3helper = S3Helper()
    url = s3helper.upload(path, file_extension, f"{folder}{final_name}")

    return url


def upload_archive_path(file):
    fs = FileSystemStorage()
    name = file.name
    fullname = slugify(name)
    if "jpeg" in fullname:
        name = fullname[:-4]
        mime = fullname[-4:]
    else:
        name = fullname[:-3]
        mime = fullname[-3:]  
    name = f"{name}.{mime}"
    name = name.split('.')
    uuid_name = str(uuid.uuid1())
    filename = uuid_name + '.' + name[1]
    filename = fs.save(filename, file)
    uploaded_file_url = fs.url(filename)
    path = django_config.MEDIA_ROOT + uploaded_file_url.replace('/media/','/')

    return str(path)

def format_targeting_values(ttype, is_update, text):
    value = ""
    if not text:
        return []
    
    if ttype == "location":
        if is_update:
            for t in text.replace(";", ",").split(","):
                t = "".join(filter(str.isdigit, t))
                value = value + t + ","
        
            value = str("[" + value[:-1] + "]")
        else:
            value = str("[" + text.replace(";", ",") + "]")
        
        return value.replace(",,", ",")

    else:
        targeting = []
        if is_update:
            for t in text.replace(";", ",").replace(",,", ",").split(","):
                t = "".join(filter(str.isdigit, t))
                if len(t) > 2:
                    targeting.append({ "id": t })
        else:
            for l in text.split(";"):
                if len(l) > 2:
                    targeting.append({ "id": l })
        
        print (targeting)
        return targeting

def get_client_ip(request):
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip

def date_now():
    return timezone.localtime(timezone.now())

def mask_money(value):
    if isinstance(value, str):
        cleaned = value.replace("R$", "").strip()
        # Aceita tanto formato numérico ("30000.00") quanto BR-mascarado ("30.000,00")
        if "," in cleaned:
            cleaned = cleaned.replace(".", "").replace(",", ".")
        value = cleaned or 0
    return "R$ {:0,.2f}".format(float(value)).replace(",", "-").replace(".", ",").replace("-", ".")

def download_file(url, save_path):
    response = requests.get(url)
    with open(save_path, 'wb') as file:
        file.write(response.content)

def create_zip(files, zip_name):
    with zipfile.ZipFile(zip_name, 'w') as zipf:
        for file in files:
            zipf.write(file, os.path.basename(file))
