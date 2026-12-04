from django.db.models.signals import post_save
from django.dispatch import receiver
import logging

from .models import Empreendimento
from .tasks import (
    sync_empreendimento_to_netiv_task,
    update_empreendimento_to_netiv_task,
)

logger = logging.getLogger(__name__)

@receiver(post_save, sender=Empreendimento)
def sync_empreendimento_to_netiv_signal(sender, instance, created, **kwargs):
    """
    post_save do Empreendimento:
      - Se for novo (created=True) e ainda sem netiv_id  → cria no NETIV (POST).
      - Se for update (created=False) e já tem netiv_id  → propaga PATCH ao NETIV.

    Observação importante: a task de criação grava o netiv_id via
    `Empreendimento.objects.filter(pk=...).update(netiv_id=...)`, que NÃO dispara
    signals. Isso evita o loop POST → PATCH redundante imediato após a criação.

    O try/except ao redor do .delay() garante que falha de Celery/Redis NÃO
    quebre o save do Empreendimento no Admin.
    """
    try:
        if created and not instance.netiv_id:
            logger.info(
                f"[Empreendimento Signal] Novo empreendimento: {instance.name} (id={instance.id})"
            )
            sync_empreendimento_to_netiv_task.delay(instance.id)
        elif not created and instance.netiv_id:
            logger.info(
                f"[Empreendimento Signal] Update empreendimento: {instance.name} "
                f"(id={instance.id}, netiv_id={instance.netiv_id})"
            )
            update_empreendimento_to_netiv_task.delay(instance.id)
    except Exception as e:
        logger.error(
            f"[Empreendimento Signal] Falha ao enfileirar task NETIV: {e}",
            exc_info=True,
        )
