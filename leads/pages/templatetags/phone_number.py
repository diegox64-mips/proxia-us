from django import template
from django.contrib.auth.models import Group 

register = template.Library()

@register.filter(name='phone_number')
def phone_number(phone): 
    if len(phone) == 11:
        phone = '({}) {}-{}'.format(phone[:2], phone[2:7], phone[7:])
    else:
        phone = '({}) {}-{}'.format(phone[:2], phone[2:6], phone[6:])
    
    return phone
