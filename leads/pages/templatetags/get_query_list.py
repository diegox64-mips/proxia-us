from django import template

register = template.Library()

@register.filter(name='get_query_list')
def get_query_list(dictionary, key):
    return dictionary.getlist(key)