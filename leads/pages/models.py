import os
from django.db import models
from django.conf import settings



class NetivConfig(models.Model):
    """
    Configuração centralizada do Netiv.
    
    Este model é um "Singleton" — só pode existir 1 registro no banco.
    Ele guarda as URLs que o Django usa para se comunicar com o Netiv.
    
    Por que guardar no banco ao invés de variáveis de ambiente?
    Porque assim você pode mudar os valores pelo painel Admin do Django,
    sem precisar acessar a AWS, sem precisar reiniciar o servidor,
    sem precisar fazer deploy. Só entra no /admin/, muda e salva.
    """

    # ── Campo 1: URL do Backend (API + SSO) ──
    # É o endereço do servidor que processa as requisições do chatbot.
    # Exemplo: https://netiv-webhook-370.onrender.com
    # blank=True → permite salvar o campo vazio (não é obrigatório)
    # help_text → texto de ajuda que aparece abaixo do campo no Admin
    netiv_api_url = models.URLField(
        "URL do Backend Netiv (API/SSO)",
        max_length=500,
        blank=True,
        default="",
        help_text="Ex: https://netiv-webhook-370.onrender.com"
    )

    # ── Campo 2: URL do Frontend principal ──
    # É o endereço da interface visual do chatbot (onde o operador vê as conversas).
    # Usado quando o SSO funciona normalmente.
    netiv_frontend_url = models.URLField(
        "URL do Frontend Netiv (principal)",
        max_length=500,
        blank=True,
        default="",
        help_text="Ex: https://netiv-webhook-370.onrender.com"
    )

    # ── Campo 3: URL do Frontend fallback ──
    # É o "plano B". Se a autenticação falhar, o Django usa esta URL
    # para abrir o frontend alternativo do Netiv.
    netiv_fallback_url = models.URLField(
        "URL do Frontend Netiv (fallback)",
        max_length=500,
        blank=True,
        default="",
        help_text="Ex: https://example.com/inbox - Usada como fallback quando o SSO falha"
    )

    # ── Campo 4: Timeout do SSO em segundos ──
    # Quando o Django tenta fazer login automático (SSO) no Netiv,
    # ele espera no máximo X segundos pela resposta. Se não responder
    # a tempo, desiste e usa o fallback configurado.
    # PositiveIntegerField → só aceita números inteiros positivos (1, 2, 3...)
    sso_timeout_seconds = models.PositiveIntegerField(
        "Timeout do SSO (segundos)",
        default=7,
        help_text="Tempo máximo de espera pela resposta do SSO"
    )

    # ── Campo 5: SSO Shared Secret ──
    # Chave secreta compartilhada entre Django e Netiv para assinar/verificar JWTs.
    # Se preenchido aqui, tem prioridade sobre a variável de ambiente SSO_SHARED_SECRET.
    # Isso permite trocar o secret pelo Admin sem precisar acessar a AWS.
    sso_shared_secret = models.CharField(
        "SSO Shared Secret",
        max_length=200,
        blank=True,
        default="",
        help_text="Chave secreta para JWT (se vazio, usa a variável de ambiente SSO_SHARED_SECRET)"
    )

    # ── Campo: Central receptora dos leads do Netiv ──
    # Aponta QUAL Central do sistema vai receber os leads/empreendimentos do Netiv.
    # Em produção, isso evita a ambiguidade de "qual Central.objects.first() vai pegar".
    # O admin seleciona "Houses PROXIA" aqui uma vez só e todo o sync obedece.
    # Deixamos null=True, blank=True pra não quebrar instalações antigas:
    # o admin preenche depois no /admin/pages/netivconfig/.
    netiv_central = models.ForeignKey(
        'clients.Central',
        null=True,
        blank=True,
        on_delete=models.PROTECT,  # PROTECT = impede deletar a Central se ela está em uso aqui
        related_name='netiv_config',
        verbose_name="Central receptora de leads Netiv",
        help_text="Todos os leads e empreendimentos do Netiv serão atribuídos a esta Central. Em produção, selecione 'Houses PROXIA'."
    )

    # ── Campo automático: data da última atualização ──
    # auto_now=True → Django preenche automaticamente com a data/hora
    # toda vez que o registro é salvo. Útil para saber quando foi a última mudança.
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # Esses nomes aparecem no menu do Django Admin
        verbose_name = "Configuração Netiv"
        verbose_name_plural = "Configuração Netiv"

    def __str__(self):
        # Quando o Django precisa mostrar esse objeto como texto
        # (por exemplo, numa lista), ele mostra isso:
        return "Configuração Netiv"

    def save(self, *args, **kwargs):
        # ── TRUQUE DO SINGLETON ──
        # Forçamos o pk (primary key / chave primária) para ser sempre 1.
        # Isso significa que, não importa quantas vezes você clique "salvar",
        # o Django sempre vai ATUALIZAR o registro 1, nunca criar um registro 2.
        # Resultado: tabela com no máximo 1 linha.
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        """
        Busca a configuração do banco. Se não existir, cria uma vazia.
        
        get_or_create() é um método do Django que faz:
        - "Tente buscar o registro com pk=1"
        - "Se não encontrar, crie um novo com os valores padrão"
        - Retorna uma tupla: (objeto, foi_criado)
        - Pegamos só o objeto com [0] ou usando obj, _
        """
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @staticmethod
    def get_sso_secret():
        """
        Retorna o SSO Shared Secret com prioridade: Admin → env var → vazio.
        Pode ser chamado de qualquer lugar do projeto sem precisar importar os.
        """
        import os
        try:
            config = NetivConfig.get()
            secret = config.sso_shared_secret
        except Exception:
            secret = ""
        return secret or os.environ.get("SSO_SHARED_SECRET", "")


class NetivSyncLog(models.Model):
    """
    Histórico de sincronizações manuais e automáticas com o NETIV.
    Cada execução (empreendimentos ou leads) gera uma entrada aqui.
    """

    SYNC_TYPE_CHOICES = [
        ('enterprises', 'Empreendimentos'),
        ('leads', 'Leads'),
    ]

    TRIGGERED_SOURCE_CHOICES = [
        ('admin', 'Admin (manual)'),
        ('beat', 'Celery Beat (automático)'),
    ]

    STATUS_CHOICES = [
        ('running', 'Em execução'),
        ('success', 'Sucesso'),
        ('partial', 'Concluído com falhas'),
        ('error', 'Erro'),
    ]

    sync_type = models.CharField(
        "Tipo de sincronização",
        max_length=20,
        choices=SYNC_TYPE_CHOICES,
    )

    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Disparado por",
        help_text="Usuário que iniciou a sincronização (null se automático)",
    )

    triggered_source = models.CharField(
        "Origem",
        max_length=10,
        choices=TRIGGERED_SOURCE_CHOICES,
        default='admin',
    )

    status = models.CharField(
        "Status",
        max_length=10,
        choices=STATUS_CHOICES,
        default='running',
    )

    enterprise_filter = models.ForeignKey(
        'clients.NetivEnterprise',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Filtro de empreendimento",
        help_text="Se preenchido, sincronizou apenas leads deste empreendimento",
    )

    date_from = models.DateField(
        "Data inicial",
        null=True,
        blank=True,
    )

    date_to = models.DateField(
        "Data final",
        null=True,
        blank=True,
    )

    created_count = models.PositiveIntegerField(
        "Criados",
        default=0,
    )

    skipped_duplicates = models.PositiveIntegerField(
        "Duplicados ignorados",
        default=0,
    )

    skipped_no_map = models.PositiveIntegerField(
        "Sem mapeamento",
        default=0,
    )

    error_message = models.TextField(
        "Mensagem de erro",
        blank=True,
        default="",
    )

    processed_count = models.PositiveIntegerField("Analisados", default=0)
    failed_count = models.PositiveIntegerField("Falhas individuais", default=0)
    warning_count = models.PositiveIntegerField("Advertências", default=0)
    skipped_invalid_name = models.PositiveIntegerField("Nomes rejeitados", default=0)
    skipped_other_central = models.PositiveIntegerField("Outra Central", default=0)
    last_page = models.PositiveIntegerField("Última página concluída", default=0)
    heartbeat_at = models.DateTimeField("Progresso atualizado em", null=True, blank=True)

    started_at = models.DateTimeField(
        "Iniciado em",
        auto_now_add=True,
    )

    finished_at = models.DateTimeField(
        "Finalizado em",
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "Log de Sincronização Netiv"
        verbose_name_plural = "Logs de Sincronização Netiv"
        ordering = ['-started_at']

    def __str__(self):
        return f"{self.get_sync_type_display()} - {self.get_status_display()} ({self.started_at:%d/%m/%Y %H:%M})"


class NetivSyncIssue(models.Model):
    sync_log = models.ForeignKey(
        NetivSyncLog, on_delete=models.CASCADE, related_name='issues',
    )
    severity = models.CharField(
        max_length=10, choices=[('error', 'Erro'), ('warning', 'Advertência')],
    )
    conversation_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    page = models.PositiveIntegerField(default=1)
    record_index = models.PositiveIntegerField(default=1)
    code = models.CharField(max_length=64)
    message = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Ocorrência de sincronização Netiv'
        verbose_name_plural = 'Ocorrências de sincronização Netiv'
        ordering = ['sync_log_id', 'page', 'record_index', 'pk']


class FeatureFlag(models.Model):
    """
    Flags de funcionalidade controladas pelo Admin do Django.

    Permite ligar/desligar comportamentos do sistema sem precisar
    fazer deploy. Cada flag tem uma `key` única (string) usada no código
    para verificar se está ativa.

    Exemplos de uso no código:
        FeatureFlag.is_enabled("marketing_mock")
    """

    KEY_MARKETING_MOCK = "marketing_mock"

    key = models.CharField(
        "Chave da Flag",
        max_length=100,
        unique=True,
        help_text="Identificador único usado no código. Ex: marketing_mock"
    )
    enabled = models.BooleanField(
        "Ativada",
        default=False,
        help_text="Se marcada, a funcionalidade controlada por esta flag fica ATIVA."
    )
    description = models.TextField(
        "Descrição",
        blank=True,
        default="",
        help_text="Descreva para que serve esta flag."
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Feature Flag"
        verbose_name_plural = "Feature Flags"
        ordering = ["key"]

    def __str__(self):
        return f"{self.key} ({'ON' if self.enabled else 'OFF'})"

    @classmethod
    def is_enabled(cls, key):
        """Retorna True se a flag existir no banco e estiver marcada como ativada."""
        return cls.objects.filter(key=key, enabled=True).exists()


