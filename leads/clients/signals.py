from django.core.cache import cache
from django.db.models.signals import m2m_changed
from django.dispatch import receiver

from django.contrib.auth import get_user_model


@receiver(m2m_changed, sender=get_user_model().groups.through)
def invalidate_user_group_cache(sender, instance, action, **kwargs):
    if action in {'post_add', 'post_remove', 'post_clear'}:
        cache.delete(f"user.{instance.pk}")
        cache.delete(f"user.role.{instance.pk}")
